#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回填四站历史分片里丢失的「字段修改」逐字段明细 / 前后快照。

背景（2026-12-20 修复）：
  site_compact.pack_shard 旧版把整个板块块从分片里删掉，只留 maps 编码的
  modified_before/after，值不是字段字典的 modified_details（{业务名:
  [{field,from,to}]}）被凭空丢弃；另有部分轮次 modified_snapshots 找不到
  旧条目，只有 modified_list（修改后精简快照）而缺 before/after。
  结果：用户点开黄色「字段修改」条目时，要么只剩修改前后全文没有逐字段对照，
  要么整段空白。

本脚本只做「从已有数据推导」，不编造任何值：
  · 有 before/after、缺 details → 逐字段归一化对比重建 details；
  · 有 details、缺 before/after → after 取 modified_list 全字段快照，
    before 取 details 里每条的 from（仅改动字段）；
  · 三者皆无 → 跳过。
写回未编码结构后由 compact_hist_dir 用修复后的 pack_shard 重新编码，幂等。

用法: python3 scripts/backfill_modified_details.py [--apply]
"""
import argparse
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipelines"))
from site_compact import unpack_shard, compact_hist_dir  # noqa: E402
from pipeline_common import _norm_txt  # noqa: E402

SITES = [("移动", ""), ("联通", "lt/"), ("电信", "dx/"), ("广电", "gd/")]


def diff_fields(before, after):
    keys = list(before.keys())
    for k in after:
        if k not in keys:
            keys.append(k)
    out = []
    for k in keys:
        a, b = _norm_txt(before.get(k)), _norm_txt(after.get(k))
        if a != b:
            out.append({"field": k, "from": a, "to": b})
    return out


def brief_map(lst):
    """modified_list（精简对象数组）→ {业务名: 字段快照}。"""
    out = {}
    for x in lst or []:
        if not isinstance(x, dict):
            continue
        key = x.get("title") or x.get("name") or ""
        if key:
            out[key] = x
    return out


def rebuild_before(details, after):
    """只有修改后快照时，用明细里的 from 构造「修改前」最小快照。"""
    out = {}
    for name, rows in (details or {}).items():
        snap = dict(after.get(name) or {})
        for r in rows or []:
            if isinstance(r, dict) and r.get("field"):
                snap[r["field"]] = r.get("from", "")
        out[name] = snap
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    total_files, total_blocks, n_det, n_snap = 0, 0, 0, 0
    for name, sub in SITES:
        hist_dir = os.path.join(ROOT, sub, "data", "hist")
        files = sorted(glob.glob(os.path.join(hist_dir, "*.json")))
        changed_files = 0
        for p in files:
            try:
                with open(p, encoding="utf-8") as f:
                    raw = json.load(f)
            except Exception:
                continue
            d = unpack_shard(raw)
            if not isinstance(d, dict):
                continue
            touched = False
            for sec, blk in d.items():
                if not isinstance(blk, dict):
                    continue
                det = blk.get("modified_details") or {}
                before = blk.get("modified_before") or {}
                after = blk.get("modified_after") or {}
                if not (det or before or after or blk.get("modified_list")):
                    continue
                total_blocks += 1
                # 1) 重建逐字段明细
                if not det and before and after:
                    nd = {}
                    for biz in set(before) | set(after):
                        rows = diff_fields(before.get(biz) or {}, after.get(biz) or {})
                        if rows:
                            nd[biz] = rows
                    if nd:
                        blk["modified_details"] = nd
                        det = nd
                        n_det += 1
                        touched = True
                # 2) 补修改前/后完整快照
                _snap_fixed = False
                if not after and det:
                    after = brief_map(blk.get("modified_list"))
                    if after:
                        blk["modified_after"] = after
                        touched = True
                        _snap_fixed = True
                if not before and det and after:
                    before = rebuild_before(det, after)
                    if before:
                        blk["modified_before"] = before
                        touched = True
                        _snap_fixed = True
                if _snap_fixed and blk.get("modified_before") and blk.get("modified_after"):
                    n_snap += 1
            if touched:
                changed_files += 1
                if args.apply:
                    tmp = p + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
                    os.replace(tmp, p)
        if changed_files and args.apply:
            compact_hist_dir(hist_dir)
        total_files += changed_files
        print("  %s站: %d 个分片需回填（%s）" % (
            name, changed_files, "已写入" if args.apply else "仅预览"))
    print("合计：%d 个分片、%d 个字段修改块，重建逐字段明细 %d 块，补齐前后快照 %d 块"
          % (total_files, total_blocks, n_det, n_snap))
    return 0


if __name__ == "__main__":
    sys.exit(main())
