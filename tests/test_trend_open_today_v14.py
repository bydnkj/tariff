# -*- coding: utf-8 -*-
"""__TREND_V14_OPEN_TODAY 回归：打开站点自动定位到「今天」列。

覆盖：
  1. 四站 + 预览源码按今天列中心定位并居中，clamp 到合法滚动范围；
  2. 无今天列回退最右、重绘时保留用户当前位置、不改变 V12/V13 结构；
  3. 复刻版式几何，多视口宽度下验证今天列可见、能居中时精确居中；
  4. 打开定位后下方年月日标注与视口内可见列一致（延续 V13 精准口径）。
"""
import datetime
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


print("=== ① 四站：打开定位到今天列 ===")
for p in PAGES:
    s = rd(p)
    check(p + " V14 打开定位标记", "__TREND_V14_OPEN_TODAY" in s)
    check(p + " 找今天列（排除未来分组）", "!all[q].future && all[q].day === bjToday" in s)
    check(p + " 按北京时间今天", "var bjToday = trendToday()[0];" in s)
    check(p + " 今天列中心居中公式", "(xAt(ti) + slot / 2 - (sc.clientWidth || window.innerWidth) / 2)" in s)
    check(p + " 合法滚动范围 clamp", "var maxL = Math.max(0, sc.scrollWidth - sc.clientWidth)" in s)
    check(p + " 首次打开才跳转", "if(!old){ sc.scrollLeft = Math.max(0, Math.min(maxL, openGoal)); }" in s)
    check(p + " 重绘保留用户位置", "else { sc.scrollLeft = keep; }" in s)
    check(p + " 无今天列回退最右", ": maxL;" in s and "var openGoal = ti >= 0" in s)
    check(p + " 定位后刷新渐隐与标注", "trendUpdateFade(sc); trendAttachDamped(sc);" in s)
    # V13 / V12 / V11 结构未被破坏
    check(p + " V13 精准标注保留", "__TREND_V13_RANGE" in s and "sc.__trendGeo" in s)
    check(p + " V12 全量范围保留", "__TREND_V12_FULL" in s and "function trendUpdateRange(sc)" in s)
    check(p + " 阻尼与弹框修复保留", "function trendAttachDamped(sc)" in s and "#hmMask{z-index:98}" in s)

print("\n=== ② 预览源码同步 ===")
js = rd("chart-preview/chart.js")
check("预览 V14 标记", "__TREND_V14_OPEN_TODAY" in js)
check("预览按 TODAY 找列", "DATA.findIndex(o => o.day === TODAY)" in js)
check("预览居中公式", "(xAt(ti) + slot/2 - (sc.clientWidth || window.innerWidth)/2)" in js)
check("预览 clamp", "const maxL = Math.max(0, sc.scrollWidth - sc.clientWidth)" in js)
check("预览无该列回退最右", ": maxL;" in js)
check("预览重绘保留位置", "positioned ? keep :" in js)
check("预览 V13 精准标注保留", "__TREND_V13_RANGE" in js and "sc.__trendGeo" in js)

print("\n=== ③ 复刻版式几何：多视口下今天列可见 / 居中 ===")
first = datetime.date(2026, 11, 25)
days = [(first + datetime.timedelta(days=i)).isoformat() for i in range(29)]
fut = ["2026-12-24", "2026-12-25", "2026-12-29", "2026-12-31", "2027-01-22", "2027-12-01"]
all_days = days + fut
TODAY = "2026-12-23"


def geom(narrow):
    slot = 46 if narrow else 48
    PL, GAP, PR = (32, 30, 8) if narrow else (40, 56, 12)
    hist_w = len(days) * slot
    W = PL + hist_w + GAP + len(fut) * slot + PR
    x_at = lambda k: PL + (k * slot if k < len(days)
                           else hist_w + GAP + (k - len(days)) * slot)
    return slot, W, [x_at(k) + slot / 2 for k in range(len(all_days))]


def open_pos(cs, W, vw, today=True):
    """复刻 openGoal 与 clamp，返回最终 scrollLeft。"""
    max_l = max(0, W - vw)
    ti = all_days.index(TODAY) if today else -1
    goal = cs[ti] - vw / 2 if ti >= 0 else max_l
    return max(0, min(max_l, goal)), max_l, goal, (cs[ti] if ti >= 0 else None)


check("今天列存在且索引 = 28", all_days.index(TODAY) == 28)
for narrow, vws in [(False, [1444, 1000, 644, 520]), (True, [452, 390, 326, 280])]:
    slot, W, cs = geom(narrow)
    check("%s 版式总宽" % ("窄屏" if narrow else "桌面"), W == (1680 if narrow else 1788), W)
    for vw in vws:
        L, max_l, goal, today_c = open_pos(cs, W, vw)
        tag = "%s/vw=%d" % ("窄屏" if narrow else "桌面", vw)
        check(tag + " 滚动值合法", 0 <= L <= max_l, (L, max_l))
        check(tag + " 今天列可见", L <= today_c <= L + vw, (L, today_c, vw))
        if 0 <= goal <= max_l:
            check(tag + " 今天列精确居中", abs(today_c - L - vw / 2) < 0.01, (today_c - L, vw / 2))
        else:
            check(tag + " 宽屏/边界 clamp 生效", L == max_l or L == 0, (L, max_l))
        # 无今天列回退
        fb, _, _, _ = open_pos(cs, W, vw, today=False)
        check(tag + " 无今天列回退最右", fb == max_l, (fb, max_l))
# 具体数值锚点（与隔离实测一致）
slot, W, cs = geom(False)
check("桌面 vw=1444 打开定位最右", open_pos(cs, W, 1444)[0] == 344)
check("桌面 vw=644 打开定位居中", open_pos(cs, W, 644)[0] == 1086, open_pos(cs, W, 644)[0])
slot, W, cs = geom(True)
check("窄屏 vw=452 打开定位居中", open_pos(cs, W, 452)[0] == 1117, open_pos(cs, W, 452)[0])
check("窄屏 vw=326 打开定位居中", open_pos(cs, W, 326)[0] == 1180, open_pos(cs, W, 326)[0])

print("\n=== ④ 打开定位后，粘性年月日标注与可见列一致 ===")
def full(d):
    return "%s年%d月%d日" % (d[:4], int(d[5:7]), int(d[8:10]))


def md(d):
    return "%d月%d日" % (int(d[5:7]), int(d[8:10]))


def rng(a, b):
    if a == b:
        return full(a)
    if a[:4] != b[:4]:
        return full(a) + " — " + full(b)
    if a[:7] == b[:7]:
        return "%s年%d月%d日 — %d日" % (a[:4], int(a[5:7]), int(a[8:10]), int(b[8:10]))
    return "%s年%s — %s" % (a[:4], md(a), md(b))


def visible(cs, L, vw):
    return [k for k, c in enumerate(cs) if L <= c <= L + vw]


for narrow, vw in [(False, 1444), (False, 644), (True, 452), (True, 326)]:
    _, W, cs = geom(narrow)
    L = open_pos(cs, W, vw)[0]
    vis = visible(cs, L, vw)
    txt = rng(all_days[vis[0]], all_days[vis[-1]])
    tag = "%s/vw=%d" % ("窄屏" if narrow else "桌面", vw)
    check(tag + " 视口内有可见列", len(vis) > 0)
    check(tag + " 标注精确到日", "日" in txt, txt)
    check(tag + " 标注首日 = 首个可见列", txt.startswith(full(all_days[vis[0]])), (txt, all_days[vis[0]]))
    check(tag + " 今天列在标注区间内", all_days.index(TODAY) >= vis[0] and all_days.index(TODAY) <= vis[-1])
    check(tag + " 跨年时标注双侧年份", (all_days[vis[-1]][:4] == "2027") == (txt.count("年") == 2), txt)

print("\n=== ⑤ 版本与交付 ===")
for p in ["sw.js", "gd/sw.js", "dx/sw.js", "lt/sw.js"]:
    m = re.search(r"var VERSION = 'v(\d+)';", rd(p))
    check(p + " 缓存版本不低于 v26", bool(m) and int(m.group(1)) >= 26, m.group(0) if m else "")
for p in ["chart-preview/desktop.html", "chart-preview/mobile.html"]:
    s = rd(p)
    check(p + " 仍引用共用预览源码", "chart.js" in s and "chart.css" in s)

print("\n总计 %d 项，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项：" + "; ".join(FAIL[:20]))
    raise SystemExit(1)
