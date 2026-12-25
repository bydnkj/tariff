#!/usr/bin/env python3
"""柱状图打开/刷新后今日居中（__TREND_V17_TODAY_CENTER）静态回归测试"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = ["index.html", "lt/index.html", "dx/index.html", "gd/index.html"]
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

for rel in FILES:
    s = (ROOT / rel).read_text("utf-8")
    tag = rel
    check(s.count("__TREND_V17_TODAY_CENTER") >= 2, tag + " 版本标记存在")
    check("function trendCenterToday(force){" in s, tag + " 居中函数已定义")
    check("window.__trendCenterPending" in s, tag + " 异步待办标记存在")
    check("sc.__trendNeedCenter" in s and "sc.__trendTodayGoal" in s, tag + " 视口几何与需求标记存在")
    check('attributeFilter:["class"]' in s and 'hv.classList.contains("on")' in s,
          tag + " 视图可见性监听存在")
    check("if(!old || sc.__trendNeedCenter || window.__trendCenterPending)" in s,
          tag + " 隐藏态/刷新恢复均触发居中")
    check("else { sc.scrollLeft = keep; }" in s, tag + " 主动滑动位置仍被保留")
    check("var vw = sc.clientWidth || box.clientWidth || window.innerWidth;" in s,
          tag + " 视口宽度按实际容器获取")
    check("__TREND_V14_OPEN_TODAY" not in s, tag + " 旧隐藏态缺陷逻辑已移除")

# 抽取居中函数，校验核心语义
src = (ROOT / "index.html").read_text("utf-8")
m = re.search(r"function trendCenterToday\(force\)\{.*?\n\}\n", src, re.S)
check(bool(m), "可抽取 trendCenterToday 函数")
if m:
    fn = m.group(0)
    check('hv.classList.contains("on")' in fn, "函数校验视图可见")
    check("sc.scrollLeft = Math.max(0, Math.min(maxNow, goal));" in fn, "函数写入钳制后的居中值")
    check("sc.__trendCentered = true;" in fn and "window.__trendCenterPending = false;" in fn,
          "函数清除待办并标记已居中")
    check("trendUpdateFade(sc);" in fn, "函数同步渐隐与区间标注")

print("\nTOTAL %d PASS / %d FAIL" % (ok, len(bad)))
raise SystemExit(1 if bad else 0)
