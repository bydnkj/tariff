#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""四站「字段修改」判定健康度自检（离线，只读仓库数据）。

背景：2026-12-20 之前出现过一次静默失效 —— 主站每轮都把「字段修改」
判定绕过、联通把 modified 硬编码为 0，变化历史连续两周没有任何黄色
「字段修改」条目，用户打开页面才发现。这里对已发布产物做一致性体检，
让同类回归在 CI 日志里直接暴露。

检查项：
  1) 摘要里 modified>0 的记录，必须存在对应 hist 分片且分片含
     modified_details / modified_before / modified_after（否则点开空白）；
  2) 分片里有字段修改明细、摘要里 modified 却为 0 → 判定被吞掉；
  3) modified_names 非空但 modified=0 → 计数被误归零；
  4) 统计最近若干轮的字段修改轮次，供日志观察活跃度（不强制有值，
     源站确实没有调价时全 0 属正常）。

用法: python3 scripts/check_field_mod_health.py [--window 60] [--strict]
"""
import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipelines"))
from site_compact import unpack_obj, unpack_shard  # noqa: E402

SITES = [("移动", ""), ("联通", "lt/"), ("电信", "dx/"), ("广电", "gd/")]


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def shard_path(hist_dir, ts, sub):
    # 主站分片按北京时间 ts 命名；子站 history 的 ts 是 UTC，分片名 +8h
    s = str(ts)
    if sub:
        try:
            import datetime
            dt = datetime.datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S")
            s = (dt + datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            pass
    fn = re.sub(r"[^0-9A-Za-z]", "-", s) + ".json"
    return os.path.join(hist_dir, fn)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", type=int, default=60)
    ap.add_argument("--strict", action="store_true", help="发现问题即以非零码退出")
    ap.add_argument("--strict-recent", type=int, default=1,
                    help="仅最近 N 轮的明细缺失判为当前链路异常（默认最新 1 轮）；"
                         "更早的降级为历史遗留告警，避免已发布过渡期分片持续红灯")
    ap.add_argument("--root", default=ROOT,
                    help="数据根目录（默认仓库根；测试用临时目录构造场景）")
    args = ap.parse_args()
    root = args.root

    errors, warnings, summary = [], [], []

    def report(ts, msg):
        """最新若干轮的明细缺失 = 当前链路故障；更早的属已发布历史，不编造。"""
        (errors if ts in strict_ts else warnings).append(
            msg if ts in strict_ts else "历史遗留（%s），%s" % (ts, msg.lower()))

    for name, sub in SITES:
        base = os.path.join(root, sub, "data")
        hp = os.path.join(base, "history.json")
        hist_dir = os.path.join(base, "hist")
        hist = unpack_obj(load(hp) or [])
        if not isinstance(hist, list):
            errors.append("%s: history.json 无法解析" % name)
            continue
        strict_ts = {str(r.get("ts")) for r in hist[-args.strict_recent:]
                     if isinstance(r, dict) and r.get("ts")}
        recent = hist[-args.window:]
        mod_rounds, mod_items, checked_shards = 0, 0, 0
        for rec in recent:
            if not isinstance(rec, dict) or not rec.get("ts"):
                continue
            for sec, blk in rec.items():
                if sec in ("ts", "recovered") or not isinstance(blk, dict):
                    continue
                mod = int(blk.get("modified") or 0)
                names = blk.get("modified_names") or []
                if mod:
                    mod_items += mod
                if names and not mod:
                    errors.append("%s %s %s: modified_names 有 %d 条但 modified=0"
                                  % (name, rec["ts"], sec, len(names)))
                if mod or names:
                    mod_rounds += 1
                    p = shard_path(hist_dir, rec["ts"], sub)
                    raw = load(p)
                    d = unpack_shard(raw) if raw is not None else None
                    sb = (d or {}).get(sec) if isinstance(d, dict) else None
                    if not isinstance(sb, dict):
                        report(rec["ts"], "%s %s %s: 缺字段修改分片 %s"
                               % (name, rec["ts"], sec, os.path.basename(p)))
                        continue
                    checked_shards += 1
                    # 分片里连一份字段修改数据都没有：历史生成时明细就丢了，
                    # 前端仍展示黄色标签与业务名，但点开无对照。不可凭空编造，
                    # 记为历史遗留告警，不判当前链路异常。
                    if not any(sb.get(k) for k in
                               ("modified_details", "modified_before",
                                "modified_after", "modified_list")):
                        warnings.append("%s %s %s: 历史遗留，字段修改明细已不可恢复"
                                        % (name, rec["ts"], sec))
                        continue
                    for key in ("modified_details", "modified_before", "modified_after"):
                        if not sb.get(key):
                            report(rec["ts"], "%s %s %s: 分片缺 %s（前端点开无对照）"
                                   % (name, rec["ts"], sec, key))
            # 分片有明细但摘要没计数：判定被吞掉的典型症状
            p = shard_path(hist_dir, rec["ts"], sub)
            raw = load(p)
            if raw is None:
                continue
            d = unpack_shard(raw)
            if not isinstance(d, dict):
                continue
            for sec, sb in d.items():
                if not isinstance(sb, dict) or not sb.get("modified_details"):
                    continue
                blk = rec.get(sec)
                if isinstance(blk, dict) and not (blk.get("modified") or 0):
                    errors.append("%s %s %s: 分片有字段修改明细但摘要 modified=0"
                                  % (name, rec["ts"], sec))
        summary.append("  %s站: 最近 %d 轮中 %d 轮含字段修改，共 %d 条，校验分片 %d 个"
                       % (name, len(recent), mod_rounds, mod_items, checked_shards))
    print("[字段修改健康度]")
    for line in summary:
        print(line)
    if warnings:
        print("历史遗留告警 %d 处（黄色标签与业务名仍展示，逐字段对照不可恢复）：" % len(warnings))
        for w in warnings[:10]:
            print("  - " + w)
    if errors:
        print("发现 %d 处异常：" % len(errors))
        for e in errors[:30]:
            print("  - " + e)
        if len(errors) > 30:
            print("  … 另有 %d 处" % (len(errors) - 30))
        return 1 if args.strict else 0
    print("四站字段修改摘要 / 分片一致，判定链路健康")
    return 0


if __name__ == "__main__":
    sys.exit(main())
