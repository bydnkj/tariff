#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate ONE gzip update pack per day from the current data directory.

2026-12-20 改造（一天一份更新包）：
  * 旧版每轮抓取生成一份时间戳包（一天十几份、每份 6~10MB），客户端要
    逐份下载；现改为按「北京时间自然日」一天仅一份
    data/updates/day-YYYYMMDD.json.gz。
  * 当天再有变动时，不新建包，而是把变动文件（最终值）**合并进当天包**，
    重新压缩覆盖同名文件；manifest 里该天条目的 rev 为包内容 sha256 前 12 位，
    内容不变则 rev 不变、文件不重写，CI 与用户都不产生额外损耗。
  * 客户端以 .pack-state/<id>__<rev>.json 为本地真值，只流式载入本地没有
    （或内容已变化）的当天包；历史天包 rev 恒定，永不重复请求。
  * 首次切换会丢弃所有旧的按时间戳命名包与清单条目，并删除对应 .gz 文件。
  * 每轮都刷新 manifest（generated_at / cutoff / version），避免清单停更。

Usage:
    python3 scripts/build_update_pack.py --site mobile --dir data
    python3 scripts/build_update_pack.py --site gb --dir gd/data
"""
import argparse
import gzip
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipelines"))
from site_compact import unpack_obj  # noqa: E402


def git_show(path):
    try:
        return subprocess.check_output(
            ["git", "show", "HEAD:" + path], cwd=str(ROOT), stderr=subprocess.DEVNULL
        )
    except Exception:
        return None


def changed_paths(directory, force=False):
    rel = str(directory).replace(os.sep, "/").strip("/")
    if force:
        return sorted(
            str(p.relative_to(ROOT)).replace(os.sep, "/")
            for p in (ROOT / rel).rglob("*.json")
            if "updates" not in p.parts and not p.name.endswith(".bak")
        )
    out = set()
    for args in (
        ["git", "diff", "--name-only", "HEAD", "--", rel],
        ["git", "ls-files", "--others", "--exclude-standard", "--", rel],
    ):
        try:
            out.update(subprocess.check_output(args, cwd=str(ROOT), text=True).splitlines())
        except Exception:
            pass
    return sorted(p for p in out if p.endswith(".json"))


def semantic(value, path):
    """Remove build-time metadata only; keep all real content."""
    if not isinstance(value, dict):
        return value
    out = dict(value)
    for key in ("timestamp", "updated", "generated_at"):
        out.pop(key, None)
    return out


def readable(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None


def version_num(value):
    return re.sub(r"[^0-9]", "", str(value or ""))[:14]


def bump_version(value):
    """Keep package versions monotonic when a data rebuild changes content
    but the upstream updated timestamp was not advanced."""
    try:
        ts = time.mktime(time.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S")) + 1
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
    except Exception:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() + 1))


def atomic_write(path, data, binary=False):
    tmp = Path(str(path) + ".tmp")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    if binary:
        tmp.write_bytes(data)
    else:
        tmp.write_text(data, encoding="utf-8")
    tmp.replace(path)


def gzip_safe(payload):
    """确定性 gzip + 解压回环校验；失败自动降级一次。"""
    last = None
    for level in (6, 1):
        try:
            packed = gzip.compress(payload, compresslevel=level, mtime=0)
            if gzip.decompress(packed) != payload:
                raise ValueError("gzip 解压回环不一致")
            return packed, level
        except Exception as exc:
            last = exc
            print("[update-pack] gzip level=%d 失败: %s" % (level, exc))
    raise RuntimeError("gzip 压缩不可用: %s" % last)


def day_key():
    """按北京时间（UTC+8）取自然日，保证与站点数据的日期口径一致。"""
    return time.strftime("%Y%m%d", time.gmtime(time.time() + 8 * 3600))


def pack_id(day):
    return "day-" + day


def read_pack(path):
    try:
        b = json.loads(gzip.decompress(Path(path).read_bytes()).decode("utf-8"))
        if isinstance(b, dict) and isinstance(b.get("files"), dict):
            return b["files"]
    except Exception as exc:
        print("[update-pack] 当天包不可读，重建:", exc)
    return {}


def prune_packages(packages, data_dir, out_dir, cutoff):
    """按滚动窗口保留有效天包，并清理清单未引用 / 旧格式 .gz 文件。"""
    keep = []
    for p in packages:
        if not str(p.get("id") or "").startswith("day-"):
            continue
        try:
            ts = time.mktime(time.strptime(str(p.get("to") or "")[:19], "%Y-%m-%d %H:%M:%S"))
        except Exception:
            ts = cutoff + 1  # 日期包缺少 to 时保留，交由自检暴露
        if ts >= cutoff:
            keep.append(p)
    valid = []
    for p in keep:
        rel = str(p.get("file") or "")
        if not rel.startswith("data/"):
            continue
        if (data_dir / rel[5:]).is_file():
            valid.append(p)
    if not valid and keep:
        print("[update-pack] 清单引用的包文件全部缺失，保留旧清单")
        return None
    referenced = {p.get("file") for p in valid}
    for old in out_dir.glob("*.json.gz"):
        if ("data/" + old.relative_to(data_dir).as_posix()) not in referenced:
            try:
                old.unlink()
            except Exception:
                pass
    return valid


def write_manifest(out_dir, site, version, packages, cutoff):
    manifest = {
        "site": site,
        "version": version,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "cutoff": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(cutoff)),
        "packages": packages,
    }
    atomic_write(out_dir / "manifest.json",
                 json.dumps(manifest, ensure_ascii=False, separators=(",", ":")))
    return manifest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True, help="mobile / unicom / telecom / gb")
    ap.add_argument("--dir", required=True, help="site data directory")
    ap.add_argument("--out", default="", help="pack directory; default <dir>/updates")
    ap.add_argument("--keep-days", type=int, default=3)
    ap.add_argument("--force", action="store_true", help="从当前数据全量并入当天包")
    args = ap.parse_args()

    data_dir = (ROOT / args.dir).resolve()
    out_dir = (ROOT / args.out).resolve() if args.out else data_dir / "updates"
    if not data_dir.is_dir():
        print("[update-pack] data directory missing:", data_dir)
        return 0

    latest_new = readable(data_dir / "latest.json") or {}
    manifest_path = out_dir / "manifest.json"
    old_manifest = readable(manifest_path) or {}
    version = str(latest_new.get("updated") or latest_new.get("timestamp") or "")
    if not version:
        version = time.strftime("%Y-%m-%d %H:%M:%S")
    old_versions = [str(old_manifest.get("version") or "")]
    old_versions += [str(p.get("to") or "") for p in (old_manifest.get("packages") or []) if isinstance(p, dict)]
    old_latest = max(old_versions, key=version_num) if old_versions else ""
    need_bump = bool(old_latest) and version_num(version) <= version_num(old_latest)

    cutoff = time.time() - max(1, args.keep_days) * 86400
    # 迁移：只保留新格式的天包条目；旧时间戳包由 prune_packages 删除
    packages = [p for p in (old_manifest.get("packages") or [])
                if isinstance(p, dict) and str(p.get("id") or "").startswith("day-")]

    changed = []
    for path in changed_paths(args.dir, force=args.force):
        p = ROOT / path
        if not p.is_file():
            continue
        rel = p.relative_to(data_dir).as_posix()
        if rel.startswith("updates/") or rel.endswith(".bak") or rel == "fetch_status.json":
            continue
        if rel in ("latest.json", "history_recent.json"):
            continue
        new_raw = readable(p)
        if new_raw is None:
            continue
        if args.force:
            changed.append((rel, new_raw))
            continue
        old_raw = git_show(path)
        if old_raw is not None:
            try:
                old_raw = json.loads(old_raw.decode("utf-8"))
            except Exception:
                old_raw = None
        try:
            old_sem = semantic(unpack_obj(old_raw), rel) if old_raw is not None else None
            new_sem = semantic(unpack_obj(new_raw), rel)
        except Exception:
            old_sem, new_sem = old_raw, new_raw
        if old_sem is not None and old_sem == new_sem:
            continue
        changed.append((rel, new_raw))

    if changed and need_bump:
        version = bump_version(old_latest)
        print("[update-pack]", args.site, "内容变化但时间戳未前进，版本推进为", version)

    # latest.json 是客户端版本标记，必须随当天包一起下发；
    # history_recent 只在有真实语义变化时并入，避免无变化轮次反复抖动 rev。
    add_rels = ("latest.json", "history_recent.json") if (changed or args.force) else ("latest.json",)
    # 当天首包顺带并入历史摘要（主站约 300KB），保证全新用户引导包有可读数据
    if not (out_dir / (pack_id(day_key()) + ".json.gz")).is_file():
        add_rels = ("latest.json", "history_recent.json")
    for rel in add_rels:
        p = data_dir / rel
        if p.is_file():
            raw = readable(p)
            if raw is not None:
                changed = [x for x in changed if x[0] != rel] + [(rel, raw)]

    out_dir.mkdir(parents=True, exist_ok=True)
    day = day_key()
    pid = pack_id(day)
    target = out_dir / (pid + ".json.gz")

    # 当天已有包 → 读出累积内容，再合并本轮变动（覆盖同名文件的最终值）
    files = read_pack(target) if target.is_file() else {}
    files = dict(files)
    pending = {"data/" + rel: raw for rel, raw in changed}
    content_changed = False
    for k, v in pending.items():
        if files.get(k) != v:
            files[k] = v
            content_changed = True
    if not files:
        # 连 latest.json 都没有：不生成空包，仅刷新清单
        valid = prune_packages(packages, data_dir, out_dir, cutoff)
        if valid is not None:
            write_manifest(out_dir, args.site, version, valid, cutoff)
        print("[update-pack]", args.site, "无可用数据，仅刷新清单")
        return 0

    bundle = {"site": args.site, "day": day, "files": files}
    payload = json.dumps(bundle, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    packed, level = gzip_safe(payload)
    rev = hashlib.sha256(packed).hexdigest()[:12]

    if content_changed or not target.is_file():
        atomic_write(target, packed, binary=True)
        print("[update-pack]", args.site, "当天包已写入", target.name,
              "files", len(files), "bytes", len(packed), "gzip_level", level, "rev", rev)
    else:
        print("[update-pack]", args.site, "当天变动 0，包内容不变 rev", rev,
              "files", len(files))

    pack_rel = target.relative_to(data_dir).as_posix()
    entry = {
        "id": pid,
        "day": day,
        "rev": rev,
        "from": str(old_manifest.get("version") or ""),
        "to": version,
        "file": "data/" + pack_rel,
        "bytes": len(packed),
        "files": sorted(files.keys()),
    }
    packages = [p for p in packages if p.get("id") != pid]
    packages.append(entry)
    packages.sort(key=lambda p: str(p.get("to") or ""), reverse=True)

    valid = prune_packages(packages, data_dir, out_dir, cutoff)
    if valid is None:
        return 1
    write_manifest(out_dir, args.site, version, valid, cutoff)
    print("[update-pack]", args.site, "version", version,
          "packages", len(valid), "天包", [p.get("id") for p in valid])
    return 0


if __name__ == "__main__":
    sys.exit(main())
