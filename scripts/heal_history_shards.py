#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""历史详情分片「自愈」脚本：从 Git 历史找回被覆写为空的 data/hist 分片。

背景（并行抓取留下的伤）：
  129 个分省任务并行抓取时，早期版本会把不含历史详情分片的产物整目录
  覆盖回仓库，导致 <site>/data/hist/<ts>.json 被写成 {}（2 字节）。
  protect_history_assets.py 能在「远端还有内容」时兜住，但一旦远端
  本身已经被写成空对象，就无从恢复 —— 只能回到 Git 历史里找旧版本。

本脚本只做一件事：
  对「有字段修改（modified>0）但分片为空占位」的轮次，沿 git 历史找到
  最近的非空版本恢复回去（优先内容最大的版本），随后可按 --rebuild-packs
  重建变化历史小包（data/hpacks）。

特点：
  · 只读探测 + 幂等写入：已非空的分片一律跳过，重复运行结果一致；
  · 默认 --only-modified：只处理 history.json 里 modified>0 的轮次（真正
    需要详情的记录），其余空占位可能本来就无明细，不做无谓回填；
  · 只用标准库，离线可测试（--offline 用本地 git 历史而非 GitHub API）；
  · --dry-run 只打印计划，不写任何文件。

用法:
  python3 scripts/heal_history_shards.py --dry-run
  python3 scripts/heal_history_shards.py --apply --limit 20
  python3 scripts/heal_history_shards.py --apply --rebuild-packs
  python3 scripts/heal_history_shards.py --site mobile --dry-run --verbose
"""
import argparse
import base64
import datetime
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = "https://api.github.com"
REPO_DEFAULT = "rdtscx/tariff"

SITES = [("mobile", "", 0), ("unicom", "lt/", 8), ("telecom", "dx/", 8), ("gb", "gd/", 8)]
# 子站 history ts 是 UTC，文件名按北京时间（+8h）；主站按原样
SITE_SHIFT = {k: sh for k, _, sh in SITES}
SITE_DIR = {k: d for k, d, _ in SITES}


def hist_name(ts, shift_hours=0):
    """ts -> 分片文件名（与 pipeline_common._hist_ts_file / build_site._hist_ts_file 一致）。"""
    s = str(ts or "")[:19]
    try:
        dt = datetime.datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
        if shift_hours:
            dt = dt + datetime.timedelta(hours=shift_hours)
        s = dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        pass
    return re.sub(r"[^0-9A-Za-z]", "-", s) + ".json"


def is_placeholder_bytes(raw):
    """空占位判断：空文件 / 仅空白 / 解析为 {}、[]、null、空串。"""
    if not raw:
        return True
    s = raw.strip()
    if not s:
        return True
    try:
        v = json.loads(s.decode("utf-8"))
        return v in ({}, [], None, "")
    except Exception:
        return len(s) <= 2


def is_placeholder_file(path):
    try:
        with open(path, "rb") as f:
            return is_placeholder_bytes(f.read())
    except Exception:
        return False


def modified_ts_set(history):
    """history.json 中「有字段修改（modified>0）」的轮次 ts 集合。"""
    out = set()
    for rec in (history or []):
        if not isinstance(rec, dict) or not rec.get("ts"):
            continue
        for k, v in rec.items():
            if k in ("ts", "recovered") or not isinstance(v, dict):
                continue
            if int(v.get("modified") or 0) > 0:
                out.add(str(rec["ts"]))
                break
    return out


def parse_shard_sections(raw_bytes):
    """解析分片覆盖的板块名集合（兼容 site_compact 紧凑编码）。"""
    try:
        d = json.loads(raw_bytes.decode("utf-8"))
    except Exception:
        return set()
    if not isinstance(d, dict):
        return set()
    if d.get("v") == 3:
        try:
            sys.path.insert(0, os.path.join(ROOT, "pipelines"))
            from site_compact import unpack_shard
            d = unpack_shard(d)
        except Exception:
            pass
        if not isinstance(d, dict):
            return set()
    return {k for k in d.keys() if k not in ("v", "sf", "sd", "maps")}


def modified_sections(history):
    """{ts: set(有 modified 的板块)}"""
    out = {}
    for rec in (history or []):
        if not isinstance(rec, dict) or not rec.get("ts"):
            continue
        secs = {k for k, v in rec.items()
                if k not in ("ts", "recovered") and isinstance(v, dict) and int(v.get("modified") or 0) > 0}
        if secs:
            out[str(rec["ts"])] = secs
    return out


def find_targets(site, root=ROOT, only_modified=True):
    """返回需要自愈的分片 [(relpath, need_sections)]。

    need_sections 为该轮 history 里 modified 的板块集合（only_modified=False 时为 None）。
    判定不只看「空占位」，也看「板块覆盖不完整」——并行覆盖可能只留下其中一两个板块。
    """
    sub = SITE_DIR.get(site, "")
    data_dir = os.path.join(root, sub, "data")
    hist_dir = os.path.join(data_dir, "hist")
    if not os.path.isdir(hist_dir):
        return []
    need_map = {}
    if only_modified:
        try:
            with open(os.path.join(data_dir, "history.json"), encoding="utf-8") as f:
                h = json.load(f)
            for ts, secs in modified_sections(h).items():
                need_map[hist_name(ts, SITE_SHIFT.get(site, 0))] = secs
        except Exception:
            need_map = {}
    out = []
    for fn in sorted(os.listdir(hist_dir)):
        if not fn.endswith(".json"):
            continue
        if only_modified and fn not in need_map:
            continue
        p = os.path.join(hist_dir, fn)
        need = need_map.get(fn)
        if is_placeholder_file(p):
            out.append((os.path.relpath(p, root), need))
            continue
        if need:
            try:
                with open(p, "rb") as f:
                    got = parse_shard_sections(f.read())
            except Exception:
                got = set()
            if not need.issubset(got):
                out.append((os.path.relpath(p, root), need))
    return out


def pick_best_version(versions):
    """versions: [(sha, size)] 新→旧；返回内容最大的非空版本 sha（无则 None）。

    同一分片在不同提交里被反复重写：空占位(2B) 与真实内容并存，
    取内容最大的版本可以拿到信息最完整的一份。
    """
    best, best_size = None, 2   # <=2 字节为空占位 {}，不算可用版本
    for sha, size in (versions or []):
        try:
            n = int(size or 0)
        except Exception:
            n = 0
        if n > best_size:
            best, best_size = sha, n
    return best


class Api:
    def __init__(self, repo=None, token=None):
        self.repo = repo or os.environ.get("GITHUB_REPOSITORY", REPO_DEFAULT)
        self.token = token or os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""

    def get(self, path):
        url = API + "/repos/" + self.repo + path
        req = urllib.request.Request(url)
        req.add_header("Authorization", "Bearer " + self.token)
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("User-Agent", "tariff-heal-history")
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))

    def versions_of(self, path, per_page=30):
        """文件历史版本 [(sha, size)]，新→旧。"""
        q = "/commits?path=" + urllib.parse.quote(path) + "&per_page=%d" % per_page
        cs = self.get(q)
        out = []
        for c in cs or []:
            sha = c.get("sha")
            if not sha:
                continue
            try:
                meta = self.get("/contents/" + urllib.parse.quote(path) + "?ref=" + sha)
                out.append((sha, meta.get("size") or 0))
            except Exception:
                continue
        return out

    def read_content(self, path, ref):
        meta = self.get("/contents/" + urllib.parse.quote(path) + "?ref=" + ref)
        if meta.get("encoding") == "base64" and meta.get("content"):
            return base64.b64decode(meta["content"].replace("\n", ""))
        if meta.get("download_url"):
            with urllib.request.urlopen(meta["download_url"], timeout=60) as r:
                return r.read()
        return b""


def local_git_versions(root, relpath):
    """离线回退：用本地 git 历史列出 (sha, size)。浅克隆取不到历史返回空。"""
    try:
        out = subprocess.check_output(
            ["git", "-C", root, "log", "--format=%H", "--", relpath],
            stderr=subprocess.DEVNULL)
    except Exception:
        return []
    shas = [x.strip() for x in out.decode().splitlines() if x.strip()][:30]
    res = []
    for sha in shas:
        try:
            b = subprocess.check_output(
                ["git", "-C", root, "show", "%s:%s" % (sha, relpath)],
                stderr=subprocess.DEVNULL)
            res.append((sha, len(b)))
        except Exception:
            continue
    return res


def local_git_content(root, ref, relpath):
    try:
        return subprocess.check_output(
            ["git", "-C", root, "show", "%s:%s" % (ref, relpath)],
            stderr=subprocess.DEVNULL)
    except Exception:
        return b""


def heal_one(relpath, api=None, root=ROOT, offline=False, dry_run=True, verbose=False,
             need_sections=None):
    """恢复单个分片；返回状态字符串: healed / skip-no-history / skip-empty / skip-partial / fail。"""
    abs_path = os.path.join(root, relpath)
    cur_cov = set()
    if os.path.isfile(abs_path):
        try:
            with open(abs_path, "rb") as f:
                cur_cov = parse_shard_sections(f.read())
        except Exception:
            cur_cov = set()
    if not is_placeholder_file(abs_path):
        if not need_sections or need_sections.issubset(cur_cov):
            return "skip-not-empty"
    if offline:
        versions = local_git_versions(root, relpath)
    elif api is not None:
        try:
            versions = api.versions_of(relpath)
        except Exception as e:
            if verbose:
                print("   [warn] 取历史失败 %s: %s" % (relpath, str(e)[:120]))
            return "fail"
    else:
        return "fail"
    best = pick_best_version(versions)
    if not best:
        return "skip-no-history"
    # 取内容并校验
    if offline:
        raw = local_git_content(root, best, relpath)
    else:
        try:
            raw = api.read_content(relpath, best)
        except Exception:
            return "fail"
    if is_placeholder_bytes(raw):
        return "skip-empty"
    if need_sections:
        new_cov = parse_shard_sections(raw)
        # 只接受比现状更完整的版本，避免把好分片换成残缺版
        if len(new_cov & need_sections) <= len(cur_cov & need_sections):
            return "skip-partial"
    if dry_run:
        return "would-heal"
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    with open(abs_path, "wb") as f:
        f.write(raw)
    if verbose:
        print("   healed %s <- %s (%d bytes)" % (relpath, best[:8], len(raw)))
    return "healed"


def rebuild_packs(root=ROOT):
    """恢复分片后重建变化历史小包（hpacks），让前端从包里读到详情。"""
    r = subprocess.run([sys.executable, os.path.join(root, "scripts", "build_history_packs.py")],
                       capture_output=True, text=True, cwd=root)
    if r.returncode:
        print("[warn] build_history_packs 失败: %s" % (r.stderr or r.stdout)[-300:])
    return r.returncode == 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="从 git 历史恢复被覆写为空的历史详情分片")
    ap.add_argument("--site", default="all", help="mobile/unicom/telecom/gb/all（默认 all）")
    ap.add_argument("--apply", action="store_true", help="真正写入（默认只探测）")
    ap.add_argument("--dry-run", action="store_true", help="只打印计划（默认行为）")
    ap.add_argument("--limit", type=int, default=0, help="最多处理 N 个分片（0=不限）")
    ap.add_argument("--all-shards", action="store_true",
                    help="连没有 modified 记录的空占位也尝试恢复（默认只处理 modified 轮次）")
    ap.add_argument("--offline", action="store_true", help="用本地 git 历史（浅克隆可能拿不到）")
    ap.add_argument("--rebuild-packs", action="store_true", help="恢复后重建 hpacks 小包")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args(argv)

    dry = (not args.apply) or args.dry_run
    sites = [s for s, _, _ in SITES] if args.site == "all" else [args.site]
    api = None if args.offline else Api()
    stats = {"would-heal": 0, "healed": 0, "skip-no-history": 0, "skip-empty": 0,
             "skip-partial": 0, "fail": 0, "skip-not-empty": 0}
    processed = 0
    for site in sites:
        targets = find_targets(site, only_modified=not args.all_shards)
        if not targets:
            print("[%s] 无需要自愈的分片" % site)
            continue
        print("[%s] 待检查分片 %d 个" % (site, len(targets)))
        for rel, need in targets:
            if args.limit and processed >= args.limit:
                break
            processed += 1
            st = heal_one(rel, api=api, offline=args.offline, dry_run=dry, verbose=args.verbose,
                          need_sections=need)
            stats[st] = stats.get(st, 0) + 1
            if args.verbose and st != "healed":
                print("   %s %s" % (st, rel))
        if args.limit and processed >= args.limit:
            print("达到 --limit %d，停止" % args.limit)
            break
    print("[heal-history-shards] %s 结果: %s" % ("dry-run" if dry else "apply",
                                             json.dumps(stats, ensure_ascii=False)))
    if not dry and args.rebuild_packs and stats.get("healed"):
        ok = rebuild_packs()
        print("[heal-history-shards] 重建 hpacks 小包: %s" % ("ok" if ok else "failed"))
    return 0 if stats.get("fail", 0) == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
