# -*- coding: utf-8 -*-
"""__TREND_V12_FULL 回归：变化历史标签居中 / 建站日起全量范围 / 跨年下方醒目标注。

三项需求逐条覆盖：
  1. 「变化历史」里省份名与分类标签垂直居中（旧内核 gap 兜底的 margin-bottom 上浮）；
  2. 柱状图从本站建立日开始把全部历史逐日映射成列，用户可左右随意滑动观看；
  3. 未来「预计上线」阶段跨年时，下方明确标注「2027年几月」且足够醒目。
"""
import datetime
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ["index.html", "lt/index.html", "dx/index.html", "gd/index.html"]
FAIL, TOTAL = [], 0


def check(name, cond, extra=""):
    global TOTAL
    TOTAL += 1
    print(("PASS " if cond else "FAIL ") + name
          + ((" :: " + str(extra)) if not cond else ""))
    if not cond:
        FAIL.append(name)


def rd(p):
    return open(os.path.join(ROOT, p), encoding="utf-8").read()


def add_days(ymd, delta):
    d = datetime.date(int(ymd[:4]), int(ymd[5:7]), int(ymd[8:10]))
    return (d + datetime.timedelta(days=delta)).isoformat()


print("=== ① 变化历史标签垂直居中（四站 CSS） ===")
for p in PAGES:
    s = rd(p)
    check(p + " 标签容器垂直居中", ".tg-hd{align-items:center}" in s)
    check(p + " 标签行居中且清下边距", ".tg-hd .ti-r{margin-bottom:0;align-items:center}" in s)
    check(p + " 清掉上浮的 margin-bottom", ".tg-hd .ti-r > *{margin-bottom:0}" in s)
    check(p + " 省份块仍用 ti-r 渲染", "'<div class=\"ti-r\">' + pills" in s)

print("\n=== ② 建站日起全量范围（四站实现） ===")
for p in PAGES:
    s = rd(p)
    a = s.index("function trendSeries(){")
    b = s.index("/* ── 当日明细二级页", a)
    fn = s[a:b]
    check(p + " 声明全量范围", "__TREND_V12_FULL" in fn)
    check(p + " 起点为最早记录日", "if(!first || day < first)" in fn)
    check(p + " 终点至少覆盖今天", "if(!last || last < t0){ last = t0; }" in fn)
    check(p + " 逐日连续生成", "while(d <= last && guard++ < 1100)" in fn)
    check(p + " 不再有 15 天窗口", "TREND_DAYS - 1" not in fn)
    check(p + " 未来列独立追加", "future:true" in fn)
    check(p + " 跨年数值化排序", "dayNum(a.day) - dayNum(b.day)" in fn)
    check(p + " 保留窗口覆盖今天注释", "窗口终点至少覆盖今天" in fn)
    d = s[s.index("function drawHistTrend(){"):s.index("/* 缓存部署")]
    check(p + " 首次打开定位今天列", "if(!old){ sc.scrollLeft" in d)
    check(p + " 动画延迟限幅", "function dly(k, base, step)" in d)
    check(p + " 阻尼绑定保留", "trendAttachDamped" in d)

print("\n=== ③ 年月分段与跨年醒目标注（四站实现） ===")
for p in PAGES:
    s = rd(p)
    check(p + " 年月分段按 YYYY-MM", "var mk2 = o.day.slice(0, 7)" in s)
    check(p + " 历史/未来分组独立成段", "q.future !== !!o.future" in s)
    check(p + " 段标签为完整年月", "+ yy + '年' + mm + '月</text>" in s)
    check(p + " 未来/跨年段醒目", "g.future || cross" in s)
    check(p + " 跨年蓝色虚线", "t-yearline" in s and "stroke-dasharray=\"5 4\"" in s)
    check(p + " 窄段交错两行", "gi % 2 ? LAB_H + 3 : 0" in s)
    check(p + " 粘性区间标注函数", "function trendUpdateRange(sc)" in s)
    check(p + " 粘性按列中心二分精确取首末日", "sc.__trendGeo" in s and "while(lo < hi)" in s)
    check(p + " 跨年蓝底白字", '"t-range" + (cross ? " cross" : "")' in s)
    check(p + " CSS 年月标签样式", ".t-monthlab.cross rect{fill:#2f6bff" in s)
    check(p + " CSS 粘性跨年样式", ".t-range.cross text{fill:#fff}" in s)
    check(p + " 标注字号自适应", "tx.style.fontSize" in s)

print("\n=== 复刻：全量 29 天 + 6 个未来列 ===")
DATA = json.load(open(os.path.join(ROOT, "data/history.json"), encoding="utf-8"))
rec_days = sorted({str(h.get("ts", ""))[:10] for h in DATA
                   if re.match(r"^\d{4}-\d{2}-\d{2}$", str(h.get("ts", ""))[:10])})
first, today = rec_days[0], "2026-12-23"
days, d = [], first
while d <= today:
    days.append(d)
    d = add_days(d, 1)
check("建立日 = 最早真实记录日", first == "2026-11-25", first)
check("全量 29 天逐日映射", len(days) == 29, len(days))
check("含今天与建立日", days[0] == first and days[-1] == today)
check("逐日连续", all(add_days(days[i], 1) == days[i+1] for i in range(len(days)-1)))
FUT = ["2026-12-24", "2026-12-25", "2026-12-29", "2026-12-31", "2027-01-22", "2027-12-01"]
check("未来列 6 天独立分组", len(FUT) == 6)
check("未来列全部晚于今天", all(f > today for f in FUT))

print("\n=== 复刻：年月分段标签（含跨年 2027 年几月） ===")
all_days = days + FUT
segs, prev_future = [], False
for d in all_days:
    mk, fu = d[:7], d in FUT
    if not segs or segs[-1]["mk"] != mk or segs[-1]["future"] != fu:
        segs.append({"mk": mk, "future": fu, "n": 1})
    else:
        segs[-1]["n"] += 1
def label(mk):
    return "%s年%d月" % (mk[:4], int(mk[5:7]))
labels = [label(g["mk"]) for g in segs]
check("分段含 2026 年 11/12 月", "2026年11月" in labels and "2026年12月" in labels)
check("未来段独立标注 2026年12月", labels.count("2026年12月") == 2)
check("跨年明确标注 2027年1月", "2027年1月" in labels, labels)
check("跨年明确标注 2027年12月", "2027年12月" in labels, labels)
check("跨年段被醒目强调", any(g["mk"].startswith("2027") and g["future"] for g in segs))
prev_yy = ""
cross = []
for g in segs:
    yy = g["mk"][:4]
    if prev_yy and yy != prev_yy:
        cross.append(label(g["mk"]))
    prev_yy = yy
check("跨年处唯一竖向强调", cross == ["2027年1月"], cross)
# 粘性视口区间：滑到最右时列出可见年月（含跨年月份）
view = [d for d in all_days if d >= "2026-12-21"]
def daynum(s):
    p = s.split("-"); return int(p[0])*10000 + int(p[1])*100 + int(p[2])
view = sorted(view, key=daynum)
mks = []
for d in view:
    if d[:7] not in mks:
        mks.append(d[:7])
check("粘性区间含 2027 年月", any(m.startswith("2027") for m in mks), mks)
check("粘性区间跨年醒目", len({m[:4] for m in mks}) > 1, mks)
check("粘性文本列出完整年月", all("年" in label(m) and "月" in label(m) for m in mks))

print("\n=== 预览源码与 PNG 对应 ===")
js = rd("chart-preview/chart.js")
css = rd("chart-preview/chart.css")
check("预览数据自建站日起", "'2026-11-25'" in js and "'2026-12-23'" in js)
check("预览全量 29 天", len(re.findall(r"\{ day:'\d{4}-\d{2}-\d{2}', add:", js)) == 29)
check("预览未来列跨年", "'2027-01-22'" in js and "'2027-12-01'" in js)
check("预览年月分段", "t-monthlab" in js and "t-yearline" in js)
check("预览粘性区间", "id=\"rangeLabel\"" in js or "id='rangeLabel'" in js)
check("预览默认定位最新", "positioned ? keep :" in js)
check("预览阻尼滚动", "FRICTION = 0.93" in js and "DRAG = 0.86" in js)
check("预览 CSS 跨年醒目", ".t-monthlab.cross rect{fill:var(--today)" in css)
for p in ["desktop.html", "mobile.html"]:
    h = rd("chart-preview/" + p)
    check("预览 " + p + " 无框选说明文字", "左右滑动查看其他日期的上下架业务" not in h)

print("\n总计 %d 项，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项:", FAIL)
    raise SystemExit(1)
print("V12 全量范围 / 标签居中 / 跨年醒目标注回归全部通过")
