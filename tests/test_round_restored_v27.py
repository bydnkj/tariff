#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回归：分省汇总入口兜底把补录从新增改判为恢复（含详情分片同步）。"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "pipelines"))

import merge_round_commit as M  # noqa: E402
from site_compact import pack_shard, unpack_shard  # noqa: E402

ok = fail = 0


def check(cond, label):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL:", label)


TS = "2026-12-25 12:20:45"
SHARD = "2026-12-25-20-20-45.json"
OLD, NEW = "2019-10-15", "2026-12-25"


def main():
    with tempfile.TemporaryDirectory() as td:
        part = os.path.join(td, "prov-telecom-beijing")
        os.makedirs(os.path.join(part, "hist"))
        blk = {
            "added": 2,
            "added_names": [OLD, NEW],
            "added_dates": {OLD: OLD, NEW: NEW},
            "added_details": {OLD: {"上架日期": OLD}, NEW: {"上架日期": NEW}},
        }
        rec = {"ts": TS, "beijing": blk}
        with open(os.path.join(part, "history.json"), "w", encoding="utf-8") as f:
            json.dump([rec], f, ensure_ascii=False)
        with open(os.path.join(part, "hist", SHARD), "w", encoding="utf-8") as f:
            json.dump(pack_shard({"beijing": {
                "added_dates": dict(blk["added_dates"]),
                "added_details": dict(blk["added_details"]),
            }}), f, ensure_ascii=False)
        base_dir = os.path.join(td, "dx_data")
        os.makedirs(base_dir)
        old_site = M.SITES["telecom"]
        try:
            M.SITES["telecom"] = (base_dir, 8)
            added, paths, nfresh, nnew = M.merge_histories(
                "telecom", base_dir, [{"dir": part}], [], [], None)
        finally:
            M.SITES["telecom"] = old_site
        check(added == 1, "汇总生成 1 条历史")
        hist = json.load(open(os.path.join(base_dir, "history.json"), encoding="utf-8"))
        b = hist[-1]["beijing"]
        check(b.get("added") == 1 and b.get("added_names") == [NEW], "仅当日上架算新增")
        check(b.get("restored") == 1 and b.get("restored_names") == [OLD], "旧上架日期改判为恢复")
        check(b.get("restored_dates", {}).get(OLD) == OLD, "恢复日期迁移")
        check(OLD not in b.get("added_dates", {}), "新增日期清理")
        sh = json.load(open(os.path.join(base_dir, "hist", SHARD), encoding="utf-8"))
        d = unpack_shard(sh)["beijing"]
        check(OLD in d.get("restored_details", {}), "分片详情同步迁移为恢复")
        check(OLD not in d.get("added_details", {}), "分片新增详情清理")
        # 幂等复跑
        with open(os.path.join(part, "history.json"), "w", encoding="utf-8") as f:
            json.dump([rec], f, ensure_ascii=False)
        try:
            M.SITES["telecom"] = (base_dir, 8)
            added2, _, _, _ = M.merge_histories(
                "telecom", base_dir, [{"dir": part}], [], hist, None)
        finally:
            M.SITES["telecom"] = old_site
        check(added2 == 0, "已汇总轮次幂等不重复追加")
    print("RESULT %d/%d" % (ok, ok + fail))
    return 0 if not fail else 1


if __name__ == "__main__":
    sys.exit(main())
