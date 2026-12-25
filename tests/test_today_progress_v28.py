#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回归：抓取状态当日累计口径 + 四站进度条（正在抓取百分比 / 完成时刻）。"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ok = fail = 0


def check(cond, label):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL:", label)


def main():
    wf = (ROOT / ".github/workflows/fetch-status.yml").read_text("utf-8")
    mig = (ROOT / "scripts/migrate_restored_subsites.py").read_text("utf-8")
    html = (ROOT / "index.html").read_text("utf-8")
    sw = (ROOT / "sw.js").read_text("utf-8")
    prog = (ROOT / "scripts/build_fetch_progress.py").read_text("utf-8")
    hb = (ROOT / ".github/workflows/ops-heartbeat.yml").read_text("utf-8")
    status = json.loads((ROOT / "data/fetch_status.json").read_text("utf-8"))
    snapshot = json.loads((ROOT / "data/fetch_progress.json").read_text("utf-8"))

    # 当日累计口径
    check("__V28_TODAY_TOTAL" in wf, "fetch-status.yml 当日累计标记")
    check("__V28_TODAY_TOTAL" in mig, "迁移脚本同口径")
    check("for rec in reversed(hist or []):" in wf, "遍历当天全部历史轮次")
    check("for rec in reversed(hist or []):" in mig, "迁移脚本遍历全部轮次")
    check('"today": today_bj' in wf and '"scope": "today"' in wf, "输出当日日期与口径")
    check('"done_hms":' in wf and '"done_hms":' in mig, "各站单独完成时刻")
    for s in status["sites"]:
        check(s.get("scope") == "today" and bool(s.get("today")), "%s 当日累计口径" % s["key"])
        check(bool(s.get("done_hms")) and len(s["done_hms"]) == 8, "%s 完成时刻 HH:MM:SS" % s["key"])
        check(s["today_rounds"] >= 1, "%s 当日有抓取轮次" % s["key"])

    # 进度条与文案
    check("__V28_STATUS_PROGRESS" in html, "前端进度条标记")
    check(".st-pg{" in html and ".st-pgf" in html and "@keyframes stpg" in html, "进度条样式与动画")
    check("正在抓取 · " in html and "完成抓取" in html, "正在抓取与完成抓取提示")
    check("stLoadProgress()" in html and "fetch_progress.json" in html, "进度数据加载")
    check("今日累计 · " in html, "弹窗显示今日累计")
    render_js = html.split("function stRender")[1].split("function stLoadProgress")[0]
    check('bits.push("恢复 <b>" + s.rst + "</b>")' in render_js and "上次变化" not in render_js,
          "累计统计中补录仍显示为恢复")
    check("fetch_progress" in sw and "networkFirst" in sw, "SW 进度文件 networkFirst")

    # 进度生成脚本与心跳接入
    check("data/fetch_progress.json" in prog and "--local" in prog, "进度脚本产物与本地模式")
    check("state" in prog and "pct" in prog and "done_hms" in prog, "进度字段完整")
    check("build_fetch_progress.py" in hb and "contents: write" in hb, "心跳循环调度进度脚本")
    for key in ("mobile", "unicom", "telecom", "gb"):
        p = snapshot["sites"][key]
        check(p["state"] in ("running", "done") and 0 <= p["pct"] <= 100,
              "%s 进度状态与百分比合法" % key)
        check(len(p["done_hms"]) == 8, "%s 进度快照含完成时刻" % key)

    print("RESULT %d/%d" % (ok, ok + fail))
    return 0 if not fail else 1


if __name__ == "__main__":
    sys.exit(main())
