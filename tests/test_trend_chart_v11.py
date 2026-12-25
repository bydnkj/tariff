# -*- coding: utf-8 -*-
"""__TREND_V11 柱状图优化与弹框层级修复回归。

覆盖用户提出的 5 条优化思路、滑动阻尼感、精细动画、
主站与三子站各自柱状图，以及「关闭业务详情弹框后当日明细页消失」的 bug 修复。
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ["index.html", "lt/index.html", "dx/index.html", "gd/index.html"]
FAIL, TOTAL = [], 0


def check(name, cond, extra=""):
    global TOTAL
    TOTAL += 1
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(extra)) if not cond else ""))
    if not cond:
        FAIL.append(name)


def rd(p):
    return open(os.path.join(ROOT, p), encoding="utf-8").read()


print("=== 四站各自拥有柱状图（数据各自独立） ===")
for p in PAGES:
    s = rd(p)
    check(p + " 有 drawHistTrend 且为 V11",
          "function drawHistTrend(){" in s and "__TREND_V11" in s)
    check(p + " DATA_BASE 指向本站 ./data/", 'var DATA_BASE = "./data/"' in s)
    check(p + " 有趋势图容器", 'id="histTrend"' in s)

print("\n=== 优化 ① 固定槽位最小宽度与恒定留白 ===")
for p in PAGES:
    s = rd(p)
    check(p + " 桌面 48 / 手机 46 最小槽位", "MIN_SLOT = narrow ? 46 : 48" in s)
    check(p + " 柱宽 = slot×0.28", "bw = slot * 0.28" in s)
    check(p + " 双柱间距 = slot×0.11", "gap = slot * 0.11" in s)
    check(p + " 天数增加只增加总宽", "Math.max(MIN_SLOT, (avail - PL - PR)" in s)
    check(p + " 已移除旧的按天数均分", "pw / data.length" not in s)
    check(p + " 已移除柱宽最低 2px 兜底", "Math.max(2," not in s)

print("\n=== 优化 ② 横向滚动 + 右侧渐隐 + 阻尼感 ===")
for p in PAGES:
    s = rd(p)
    check(p + " 容器 overflow-x:auto", "overflow-x:auto" in s)
    check(p + " 触屏惯性/边界阻尼", "overscroll-behavior-x:contain" in s)
    check(p + " 有渐隐提示", "trend-fade" in s and ".hidden" in s)
    check(p + " 有阻尼滚动实现", "function trendAttachDamped" in s)
    check(p + " 有惯性衰减系数", "FRICTION = 0.93" in s)
    check(p + " 有边缘橡皮筋", "EDGE = 0.32" in s)
    check(p + " 有滚轮低通跟随", "passive:false" in s)

print("\n=== 优化 ③ 隔日斑马底纹 + 每周一虚线分隔 ===")
for p in PAGES:
    s = rd(p)
    check(p + " 斑马底纹隔列绘制", "k % 2 === 0" in s and 'class="t-zebra"' in s)
    check(p + " 周一判定", "dow === 1" in s)
    check(p + " 虚线分隔", 'stroke-dasharray="3 5"' in s)

print("\n=== 优化 ④ 柱顶数值 / 单行日号 / 区间标注 / 今天高亮 ===")
for p in PAGES:
    s = rd(p)
    check(p + " 数值标在柱顶", 'class="t-val"' in s and "y(v) - 7" in s)
    check(p + " 日期只有日号一行", "String(dd)" in s and 'class="ax"' not in s)
    check(p + " 月份年份改区间标注", 'id="rangeLabel"' in s and "年" in s)
    check(p + " 今天列高亮", "t-todaybg" in s)
    check(p + " 今天小标签", "t-todaylab" in s)
    check(p + " 已移除数字带", "NW" not in s and "yAdd" not in s)

print("\n=== 优化 ⑤ 预计上线列单独分组 ===")
for p in PAGES:
    s = rd(p)
    check(p + " 历史列与未来列拆分", "(o.future ? fut : hist).push(o)" in s)
    check(p + " 分组虚线 + 小标题", 'class="t-group-title t-group"' in s and "预计上架 · " in s)
    check(p + " 分组间隙", "GROUP_GAP" in s)

print("\n=== 精细动画 ===")
css = rd("index.html")
for k in ("@keyframes trendGrow", "@keyframes trendVal", "@keyframes trendFade",
          "@keyframes trendPulse", "@keyframes trendPop", "@keyframes trendNudge",
          "@keyframes trendModalPop", "prefers-reduced-motion"):
    check("样式含 " + k, k in css)

print("\n=== 弹框 bug 修复：关闭详情弹框保留当日明细二级页 ===")
for p in PAGES:
    s = rd(p)
    check(p + " 详情弹框层级高于二级页", "#hmMask{z-index:98}" in s)
    check(p + " 打开详情不再 closeTrendDay", "/* 不再 closeTrendDay()" in s
          and "trendDimDay(true); openHistDetail" in s)
    check(p + " 详情打开时二级页压暗", "trendDimDay(true)" in s)
    check(p + " 详情状态自动同步", "MutationObserver" in s)
    check(p + " Escape 优先关最上层", 'if(e.key === "Escape"){' in s and "closeHist(); return;" in s)

print("\n=== 预览源码交付 ===")
for p in ("chart-preview/desktop.html", "chart-preview/mobile.html",
          "chart-preview/chart.js", "chart-preview/chart.css"):
    check("存在 " + p, os.path.isfile(os.path.join(ROOT, p)))
js = rd("chart-preview/chart.js")
check("预览数据为 15 天真实条数", "del:345" in js and "del:172" in js and "del:284" in js)
check("预览含预计上线分组", "FUTURE" in js)

print("\n总计 %d 项，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项:", FAIL)
    raise SystemExit(1)
print("V11 柱状图优化与弹框修复回归全部通过")
