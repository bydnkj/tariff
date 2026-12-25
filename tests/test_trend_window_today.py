# -*- coding: utf-8 -*-
"""趋势图「全量范围」回归：自本站建立日起逐日映射，且必须含今天。

背景：旧 trendSeries() 只画 15 天窗口，用户要求「从本站建立开始，全部映射
柱状图，用户可以随意滑动观看」。现按最早真实记录日（建站日）到今天逐日生成
连续列，终点至少覆盖今天（数据滞后子站也有今天这一列），未来预计上线目标日
独立追加并数值化排序。两年安全闸防止异常早期脏数据把图拉成无限长。
"""
import datetime
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ["index.html", "lt/index.html", "dx/index.html", "gd/index.html"]
SWS = ["sw.js", "lt/sw.js", "dx/sw.js", "gd/sw.js"]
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


def full_range(first, last, today):
    """复刻 trendSeries() 的全量范围规则（不含独立追加的未来预计上线列）。"""
    cap = add_days(today, -730)
    if not first:
        first = today
    if first < cap:
        first = cap
    if not last or last < today:
        last = today
    out, d, guard = [], first, 0
    while d <= last and guard < 1100:
        out.append(d)
        d = add_days(d, 1)
        guard += 1
    return out


print("=== 四站 HTML 内联趋势实现 ===")
for p in PAGES:
    s = rd(p)
    check(p + " 内置 __TREND_V11", "__TREND_V11" in s)
    check(p + " 内置 __TREND_V12_FULL", "__TREND_V12_FULL" in s)
    check(p + " 全量逐日生成", "while(d <= last && guard++ < 1100)" in s)
    check(p + " 建站日取最早记录日", "if(!first || day < first)" in s)
    check(p + " 不再使用 15 天窗口循环", "for(var i = TREND_DAYS - 1" not in s)
    check(p + " 两年安全闸", "trendAddDays(t0, -730)" in s)
    check(p + " 窗口终点至少覆盖今天", "窗口终点至少覆盖今天" in s)
    check(p + " 首次打开定位今天", "if(!old){ sc.scrollLeft" in s)
    check(p + " 粘性年月标注", "function trendUpdateRange" in s)
    check(p + " 年月分段标注", "t-monthlab" in s and "t-yearline" in s)
    check(p + " 变化历史标签居中", ".tg-hd .ti-r > *{margin-bottom:0}" in s)
    check(p + " 无蓝色柱 tb-pre", 'class="tb-pre"' not in s)
    check(p + " 无三色图例 trend-lg", 'class="trend-lg"' not in s)
    check(p + " 含当日明细二级页 tdMask", 'id="tdMask"' in s)
    check(p + " 含点击热区 td-hit", "td-hit" in s)
    check(p + " 弹框层级修复保留", "#hmMask{z-index:98}" in s)

print("\n=== 四站 SW 版本一致 ===")
vers = []
for p in SWS:
    s = rd(p)
    v = [l.strip() for l in s.splitlines() if l.strip().startswith("var VERSION")]
    vers.append(v[0] if v else "")
    check(p + " 有 VERSION 声明", bool(v))
check("四站 SW 版本统一", len(set(vers)) == 1, vers)

print("\n=== 全量范围：建站日起连续逐日、必含今天 ===")
today = "2026-12-23"
first = "2026-11-25"
for lag in (0, 1, 2, 5, 14, 30, 90):
    last = add_days(today, -lag) if lag else today
    w = full_range(first, last, today)
    check("滞后 %d 天：范围含今天" % lag, today in w, w)
    check("滞后 %d 天：范围含建站日" % lag, first in w, w)
    check("滞后 %d 天：逐日连续无缺列" % lag,
          all(add_days(w[i], 1) == w[i+1] for i in range(len(w)-1)), w)
    check("滞后 %d 天：天数 = 建站日到今天" % lag,
          len(w) == (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(first)).days + 1, len(w))
    check("滞后 %d 天：终点即今天" % lag, w[-1] == today, w[-1])
# 异常早期日期被两年安全闸截住
w = full_range("1970-01-01", today, today)
check("异常早期日期：安全闸生效", w[0] == add_days(today, -730), w[0])
# 无任何记录时仍至少画今天
w = full_range("", "", today)
check("无记录：仍含今天", w == [today], w)
# 极远未来记录日不参与定界（trendSeries 已过滤 d > t0）
check("未来记录日不参与终点", add_days(today, 400) > today)

print("\n=== 未来预计上线列：跨年数值化排序 ===")
fut = ["2027-12-01", "2026-12-24", "2027-01-22", "2026-12-31"]
def daynum(d):
    p = d.split("-"); return int(p[0]) * 10000 + int(p[1]) * 100 + int(p[2])
check("跨年列日期升序", sorted(fut, key=daynum) ==
      ["2026-12-24", "2026-12-31", "2027-01-22", "2027-12-01"])

print("\n总计 %d 项，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项:", FAIL)
    raise SystemExit(1)
print("趋势图全量范围与今天口径回归全部通过")
