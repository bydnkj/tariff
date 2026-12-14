#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate gzip update packs from the current data directory.

A pack contains the full JSON value of every file whose semantic content
changed relative to HEAD.  Timestamp-only changes are ignored.  The client
applies packs newest-first and keeps the first value, so it can show the
latest state before older packs have arrived while still filling in files
that did not change in the newest pack.

2026-12-13 修复（自动压缩/更新包停更）：
  * 旧版在「无语义变化」时直接 skip，manifest.version / generated_at / cutoff
    长期停在几天前（广电实测停在 2026-12-11 10:59，而 latest 已是 12-12 15:27），
    客户端版本比较与滚动窗口都会失准。现在每轮都会刷新清单；版本前进时
    额外生成一个只含 latest.json 的极小「版本标记包」，保证 manifest.version
    永远有对应的可下载包。
  * gzip 改为确定性压缩（mtime=0）并做解压回环校验；压缩失败自动降级
    compresslevel=1 再试，避免异常被工作流 `|| echo` 静默吞掉。
  * 支持 --force：从当前数据全量生成一份基线包（补历史/测试用）。

Usage:
    python3 scripts/build_update_pack.py --site mobile --dir data
    python3 scripts/build_update_pack.py --site gb --dir gd/data
"""
import argparse
import gzip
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


def prune_packages(packages, data_dir, out_dir, cutoff):
    """按滚动窗口保留有效包，并清理清单未引用的 .gz 文件。"""
    keep = []
    for p in packages:
        try:
            ts = time.mktime(time.strptime(str(p.get("to") or "")[:19], "%Y-%m-%d %H:%M:%S"))
        except Exception:
            ts = cutoff - 1
        if ts >= cutoff:
            keep.append(p)
    keep = keep[:48]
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
    ap.add_argument("--force", action="store_true", help="从当前数据全量生成基线包")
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
    # 只有「确有语义变化但上游时间戳没前进」才人为 +1 秒，避免覆盖同名包。
    # 无语义变化时保持 latest.updated 原值，不能每跑一次就把版本往前推一秒。
    version_advanced = version_num(version) > version_num(str(old_manifest.get("version") or ""))
    need_bump = bool(old_latest) and version_num(version) <= version_num(old_latest)

    cutoff = time.time() - max(1, args.keep_days) * 86400
    packages = [p for p in (old_manifest.get("packages") or []) if isinstance(p, dict)]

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

    marker_only = False
    if not changed:
        # 关键修复：即使没有语义变化也要刷新清单（generated_at / cutoff / version），
        # 并在版本前进时生成一个只含 latest.json 的极小标记包，
        # 让「每一轮抓取」在清单里都有对应的可下载更新包。
        if not version_advanced and not args.force:
            valid = prune_packages(packages, data_dir, out_dir, cutoff)
            if valid is not None:
                write_manifest(out_dir, args.site, version, valid, cutoff)
                print("[update-pack]", args.site, "语义变化 0，清单已刷新 version", version,
                      "packages", len(valid))
            return 0
        raw = readable(data_dir / "latest.json")
        if raw is None:
            print("[update-pack]", args.site, "latest.json 不可读，跳过")
            return 1
        changed = [("latest.json", raw)]
        marker_only = True
        print("[update-pack]", args.site, "仅版本推进 → 生成极小标记包（只含 latest.json）")
    elif need_bump:
        version = bump_version(old_latest)
        print("[update-pack]", args.site, "内容变化但时间戳未前进，版本推进为", version)

    # latest.json 是客户端版本标记，必须随包一起下发；history_recent 只在
    # 有真实语义变化时随包下发，避免标记包把 8MB 历史摘要也打包进去。
    add_rels = ("latest.json",) if marker_only else ("latest.json", "history_recent.json")
    for rel in add_rels:
        p = data_dir / rel
        if p.is_file():
            raw = readable(p)
            if raw is not None:
                changed = [x for x in changed if x[0] != rel] + [(rel, raw)]

    changed.sort(key=lambda x: x[0])
    bundle = {
        "site": args.site,
        "version": version,
        "files": {("data/" + rel): raw for rel, raw in changed},
    }
    payload = json.dumps(bundle, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    packed, level = gzip_safe(payload)

    out_dir.mkdir(parents=True, exist_ok=True)
    safe_ver = re.sub(r"[^0-9A-Za-z]", "", version)[:15] or str(int(time.time()))
    name = safe_ver + ".json.gz"
    target = out_dir / name
    atomic_write(target, packed, binary=True)

    pack_rel = target.relative_to(data_dir).as_posix()
    entry = {
        "id": safe_ver,
        "from": str(old_manifest.get("version") or ""),
        "to": version,
        "file": "data/" + pack_rel,
        "bytes": len(packed),
        "files": [("data/" + rel) for rel, _ in changed],
    }
    packages = [p for p in packages if p.get("to") != version]
    packages.append(entry)
    packages.sort(key=lambda p: str(p.get("to") or ""), reverse=True)

    valid = prune_packages(packages, data_dir, out_dir, cutoff)
    if valid is None:
        return 1
    write_manifest(out_dir, args.site, version, valid, cutoff)
    print("[update-pack]", args.site, "version", version, "files", len(changed),
          "bytes", len(packed), "gzip_level", level, "packages", len(valid))
    return 0


if __name__ == "__main__":
    sys.exit(main())
