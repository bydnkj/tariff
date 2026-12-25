#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""三子站「历史补录 → 恢复」机制与存量回归测试（V26）"""
import datetime
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipelines"))
from pipeline_common import classify_restored_block, classify_restored_history, _hist_day  # noqa: E402

ok = 0
bad = []


def check(cond, label):
    global ok
    if cond:
        ok += 1
        print("PASS", label)
    else:
        bad.append(label)
        print("FAIL", label)


# 1. 纯函数：按上架日期拆分新增 / 历史补录
blk = {
    "added": 4,
    "added_names": ["2019年老套餐", "昨天上线包", "明天预计包", "无日期业务"],
    "added_dates": {"2019年老套餐": "2019-05-01", "昨天上线包": "2026-12-24",
                    "明天预计包": "2026-12-26"},
    "added_details": {"2019年老套餐": {"onDate": "2019-05-01"},
                      "昨天上线包": {"onDate": "2026-12-24"}},
}
moved = classify_restored_block(blk, "2026-12-25 10:00:00", grace_days=3)
check(moved == 1, "仅把超过宽限期的往期业务改判为补录")
check(blk["added"] == 3 and blk["added_names"] == ["昨天上线包", "明天预计包", "无日期业务"],
      "真实新增与预计上架保留在 added")
check(blk["restored"] == 1 and blk["restored_names"] == ["2019年老套餐"],
      "补录写入 restored 与 restored_names")
check(blk.get("restored_dates", {}).get("2019年老套餐") == "2019-05-01"
      and "2019年老套餐" in (blk.get("restored_details") or {}),
      "补录日期与详情同步迁移")
check("2019年老套餐" not in (blk.get("added_dates") or {})
      and "2019年老套餐" not in (blk.get("added_details") or {}),
      "added 侧日期与详情同步移除")
check(classify_restored_block(blk, "2026-12-25 10:00:00", grace_days=3) == 0,
      "重复分类幂等")

# 2. 三站存量历史口径核验
for prefix, name in (("lt/", "联通"), ("dx/", "电信"), ("gd/", "广电")):
    hist = json.loads((ROOT / prefix / "data/history.json").read_text("utf-8"))
    bad_added = 0
    count_ok = True
    total_rst = 0
    for rec in hist:
        rd = str(rec.get("ts") or "")[:10]
        try:
            rdt = datetime.date.fromisoformat(rd)
        except Exception:
            continue
        for sec, blk in rec.items():
            if sec in ("ts", "recovered") or not isinstance(blk, dict):
                continue
            if int(blk.get("added") or 0) != len(blk.get("added_names") or []) or \
               int(blk.get("restored") or 0) != len(blk.get("restored_names") or []):
                count_ok = False
            total_rst += len(blk.get("restored_names") or [])
            ad = blk.get("added_dates") or {}
            det = blk.get("added_details") or {}
            for n in (blk.get("added_names") or []):
                ld = _hist_day(ad.get(n)) or ""
                if not ld and isinstance(det.get(n), dict):
                    for f in ("上架日期", "上线日期", "onDate", "on_date", "startDate"):
                        ld = _hist_day(det[n].get(f))
                        if ld:
                            break
                if ld:
                    try:
                        lag = (rdt - datetime.date.fromisoformat(ld)).days
                    except Exception:
                        lag = 0
                    if lag > 3:
                        bad_added += 1
    check(count_ok, "%s 所有板块 added/restored 计数与名称一致" % name)
    check(bad_added == 0, "%s added 中无超过宽限期的历史补录" % name)
    check(total_rst > 0, "%s 存量补录已迁移为恢复（%d 条）" % (name, total_rst))

# 3. 抓取状态汇总（V28 当日累计）与当天全部历史口径一致
import datetime, time
status = json.loads((ROOT / "data/fetch_status.json").read_text("utf-8"))
by_key = {s["key"]: s for s in status["sites"]}
today = datetime.datetime.fromtimestamp(
    time.time() + 8 * 3600, datetime.timezone.utc).strftime("%Y-%m-%d")
for key, prefix, name in (("unicom", "lt/", "联通"), ("telecom", "dx/", "电信"), ("gb", "gd/", "广电")):
    hist = json.loads((ROOT / prefix / "data/history.json").read_text("utf-8"))
    rst = add = 0
    for rec in hist:
        try:
            dt = datetime.datetime.strptime(str(rec.get("ts") or "")[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        if (dt + datetime.timedelta(hours=8)).strftime("%Y-%m-%d") != today:
            continue
        rst += sum(v.get("restored", 0) or 0 for v in rec.values() if isinstance(v, dict))
        add += sum(v.get("added", 0) or 0 for v in rec.values() if isinstance(v, dict))
    check(by_key[key]["rst"] == rst and by_key[key]["add"] == add,
          "%s 抓取状态与当日累计一致（新增%d / 恢复%d）" % (name, add, rst))

wf = (ROOT / ".github/workflows/fetch-status.yml").read_text("utf-8")
check('"restored_names"' in wf, "抓取状态工作流示例包含补录业务")
check("恢复 <b>" in (ROOT / "index.html").read_text("utf-8"),
      "主站抓取状态弹窗展示「恢复」计数")
for f in ("index.html", "lt/index.html", "dx/index.html", "gd/index.html"):
    check("历史补录" in (ROOT / f).read_text("utf-8"), "%s 含历史补录标签" % f)

print("\nTOTAL %d PASS / %d FAIL" % (ok, len(bad)))
if bad:
    print("FAILED:", ", ".join(bad))
