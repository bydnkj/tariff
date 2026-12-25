#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一次性/可重复迁移：三子站历史「补录」由新增改判为恢复，并重算抓取状态。

背景：移动主站由 build_site.split_added_by_launch 按业务上线日期把早期上线的
存量业务归入 restored（抓取状态显示「恢复 N」、变化历史显示「历史补录」）；
联通/电信/广电三站管线此前只写 added，导致历史补录在四站抓取状态里显示成
「新增 135 / 新增 18」，与移动口径不一致。

处理：
  1) 对 lt / dx / gd 三站 history.json 调用 pipeline_common.classify_restored_history，
     按上架/上线日期把历史补录迁到 restored（同步 dates / details / list 与计数）；
  2) 调用 split_history 重写摘要、详情分片与 history_version.json（幂等）；
  3) 按 .github/workflows/fetch-status.yml 同口径重算 data/fetch_status.json，
     让「四站抓取状态」弹窗立即显示「恢复 N」。

用法：
    python3 scripts/migrate_restored_subsites.py [--dry-run]
"""
import argparse
import datetime
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipelines"))
from pipeline_common import classify_restored_history, split_history  # noqa: E402

SITES = [
    ("mobile", "中国移动", ""),
    ("unicom", "中国联通", "lt/"),
    ("telecom", "中国电信", "dx/"),
    ("gb", "中国广电", "gd/"),
]


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def epoch(text, offset_hours=0):
    text = (text or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ",
                "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            dt = datetime.datetime.strptime(text, fmt)
        except ValueError:
            continue
        return dt.replace(tzinfo=datetime.timezone.utc).timestamp() - offset_hours * 3600
    return None


def normal_epoch(text, now_utc=None):
    t = epoch(text, 0)
    if t is None:
        return None
    if t > (now_utc or time.time()) + 600:
        t -= 8 * 3600
    return t


def bj_of(t):
    return datetime.datetime.fromtimestamp(
        t + 8 * 3600, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def rebuild_status():
    """与 fetch-status.yml 完全同口径重算四站抓取状态。"""
    now_utc = time.time()
    out = []
    for key, name, prefix in SITES:
        d = os.path.join(ROOT, prefix)
        latest = read_json(os.path.join(d, "data/latest.json")) or {}
        hist = read_json(os.path.join(d, "data/history.json")) or []
        prov_name = {s["section"]: s["name"] for s in (latest.get("sections") or [])
                     if isinstance(s, dict) and s.get("section") and s.get("name")}
        fetch = latest.get("updated") or ""
        tz = 8 if key == "mobile" else 0
        entry = hist[-1] if isinstance(hist, list) and hist else None
        today_bj = datetime.datetime.fromtimestamp(
            now_utc + 8 * 3600, datetime.timezone.utc).strftime("%Y-%m-%d")
        add = dele = mod = rst = 0
        samples = []
        seen_samples = set()
        changed = False
        today_rounds = 0
        if entry and entry.get("ts"):
            fetch_ts = normal_epoch(fetch, now_utc)
            change_ts = epoch(entry["ts"], tz)
            changed = (fetch_ts is not None and change_ts is not None
                       and fetch_ts - change_ts <= 3600)
        # __V28_TODAY_TOTAL：与 fetch-status.yml 同口径，当天（北京时间）全部历史记录累加
        for rec in reversed(hist or []):
            if not isinstance(rec, dict) or not rec.get("ts"):
                continue
            ut = epoch(rec["ts"], tz)
            if ut is None:
                continue
            bj_day = datetime.datetime.fromtimestamp(
                ut + 8 * 3600, datetime.timezone.utc).strftime("%Y-%m-%d")
            if bj_day != today_bj:
                continue
            today_rounds += 1
            for prov, val in rec.items():
                if prov == "ts" or not isinstance(val, dict):
                    continue
                add += val.get("added", 0) or 0
                dele += val.get("removed", 0) or 0
                mod += val.get("modified", 0) or 0
                rst += val.get("restored", 0) or 0
                for kind in ("restored_names", "added_names", "removed_names", "modified_names"):
                    for item in (val.get(kind) or [])[:1]:
                        tag = "%s：%s" % (prov_name.get(prov, prov), item)
                        if tag not in seen_samples and len(samples) < 3:
                            seen_samples.add(tag)
                            samples.append(tag)
        ft = normal_epoch(fetch, now_utc)
        show = bj_of(ft) if ft is not None else (fetch or "")
        out.append({
            "key": key, "name": name, "fetch": fetch,
            "utc": int(ft) if ft is not None else None,
            "show": show,
            "done_hms": show[-8:] if len(show) >= 8 else "",
            "today": today_bj,
            "today_rounds": today_rounds,
            "scope": "today",
            "changed": changed,
            "add": add, "del": dele, "mod": mod, "rst": rst,
            "samples": samples[:3],
        })
    return {"sites": out}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    for key, name, prefix in SITES[1:]:
        d = os.path.join(ROOT, prefix)
        hp = os.path.join(d, "data/history.json")
        hist = read_json(hp) or []
        before = {"add": 0, "rst": 0}
        for rec in hist:
            for sec, blk in rec.items():
                if sec in ("ts", "recovered") or not isinstance(blk, dict):
                    continue
                before["add"] += blk.get("added", 0) or 0
                before["rst"] += blk.get("restored", 0) or 0
        st = classify_restored_history(hist)
        after = {"add": 0, "rst": 0}
        for rec in hist:
            for sec, blk in rec.items():
                if sec in ("ts", "recovered") or not isinstance(blk, dict):
                    continue
                after["add"] += blk.get("added", 0) or 0
                after["rst"] += blk.get("restored", 0) or 0
        print("[%s] 改判补录 %d 条（%d 个板块块）| 新增 %d→%d · 恢复 %d→%d"
              % (key, st["moved"], st["blocks"], before["add"], after["add"],
                 before["rst"], after["rst"]))
        if not args.dry_run and st["moved"]:
            # split_history 内部幂等执行改判并重写摘要与详情分片
            split_history(d + "data")
    status = rebuild_status()
    print("[status] " + " | ".join(
        "%s 新增%d 下架%d 修改%d 恢复%d" % (s["key"], s["add"], s["del"], s["mod"], s["rst"])
        for s in status["sites"]))
    if not args.dry_run:
        write_json(os.path.join(ROOT, "data/fetch_status.json"), status)
    return 0


if __name__ == "__main__":
    sys.exit(main())
