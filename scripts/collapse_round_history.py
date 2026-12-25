#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""历史遗留回改：把「同一抓取轮次」的多条变化历史收敛成一条（幂等）。

旧链路下每个分省任务各自构建站点、各写一条 history，汇聚器再逐产物提交，
于是同一轮 2 小时节拍出现十几条变化历史。本脚本按 UTC 2 小时轮次桶合并
四站已有历史，同时把被合并记录的详情分片迁到保留 ts 的分片里，并刷新
history_version.json / history_recent.json。

用法:
  python3 scripts/collapse_round_history.py --dry-run          # 只统计
  python3 scripts/collapse_round_history.py --apply            # 全站回改
  python3 scripts/collapse_round_history.py --apply --site mobile --verbose
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipelines"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from site_compact import pack_shard, unpack_shard  # noqa: E402
from round_history import (SITES, collapse_history, history_recent,  # noqa: E402
                           history_version, load_json, dump_json,
                           shard_name, merge_shards)


def process_site(site, apply=True, verbose=False):
    rel_dir, shift = SITES[site]
    data_dir = os.path.join(ROOT, rel_dir)
    hp = os.path.join(data_dir, "history.json")
    history = load_json(hp, [])
    if not isinstance(history, list):
        return {"site": site, "records": 0, "rounds": 0, "merged": 0,
                "shards": 0, "deleted": 0, "note": "history.json 不可读"}
    new_hist, ts_map = collapse_history(history)
    stat = {"site": site, "records": len(history), "rounds": len(new_hist),
            "merged": len(history) - len(new_hist), "shards": 0,
            "deleted": 0, "note": ""}
    if not ts_map:
        return stat
    if verbose:
        for old, keep in sorted(ts_map.items())[:12]:
            print("  [%s] %s -> %s" % (site, old, keep))

    # 详情分片：把所有被合并 ts 的分片内容迁到保留 ts 的分片
    hist_dir = os.path.join(data_dir, "hist")
    by_keep = {}
    for old, keep in ts_map.items():
        by_keep.setdefault(keep, []).append(old)
    for keep, olds in by_keep.items():
        keep_path = os.path.join(hist_dir, shard_name(keep, shift))
        base = unpack_shard(load_json(keep_path, {}) or {}) or {}
        shards = [base]
        for old in olds:
            p = os.path.join(hist_dir, shard_name(old, shift))
            if os.path.isfile(p):
                shards.append(unpack_shard(load_json(p, {}) or {}) or {})
        merged = merge_shards(shards)
        if not merged:
            continue
        packed = pack_shard(merged)
        same = False
        raw = load_json(keep_path, None)
        if raw == packed:
            same = True
        if apply and not same:
            dump_json(keep_path, packed)
            stat["shards"] += 1
        if apply:
            for old in olds:
                p = os.path.join(hist_dir, shard_name(old, shift))
                if p != keep_path and os.path.isfile(p):
                    os.remove(p)
                    stat["deleted"] += 1
    if apply:
        dump_json(hp, new_hist)
        dump_json(os.path.join(data_dir, "history_version.json"),
                  history_version(new_hist))
        rp = os.path.join(data_dir, "history_recent.json")
        if os.path.isfile(rp):
            dump_json(rp, history_recent(new_hist))
    return stat


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--site", choices=list(SITES))
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    apply = args.apply and not args.dry_run
    sites = [args.site] if args.site else list(SITES)
    total = 0
    for s in sites:
        st = process_site(s, apply, args.verbose)
        total += st["merged"]
        print("[%s] 记录 %d -> %d 轮，合并 %d 条，分片写入 %d，删除 %d"
              % (st["site"] + ("(dry)" if not apply else ""),
                 st["records"], st["rounds"], st["merged"],
                 st["shards"], st["deleted"]))
    print("合计合并 %d 条历史记录（%s）" % (total, "已写回" if apply else "仅预览"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
