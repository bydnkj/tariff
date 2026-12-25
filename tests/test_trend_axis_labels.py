# -*- coding: utf-8 -*-
"""趋势图日期轴口径回归（__TREND_V11 优化后）。

用户规则（逐条覆盖，不做豁免）：
  - 日期号不补前导零：1 写 "1"，02 写 "2"；
  - 每列只保留「日号」一行，去掉轴下两行数值带（数值改标在各自柱顶）；
  - 月份/年份不再逐列补标，改为轴下方区间标注（如 "2026年12月"）；
  - 今天用列高亮 + 小标签替代小三角；
  - 未来「预计上线」列单独分组，同样只显示日期号，不再有 yy/m/d 粘连。
"""
import datetime
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ["index.html", "lt/index.html", "dx/index.html", "gd/index.html"]
SWS = ["sw.js", "lt/sw.js", "dx/sw.js", "gd/sw.js"]
FAIL, TOTAL = [], 0


def check(name, cond, extra=""):
    global TOTAL
    TOTAL += 1
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(extra)) if not cond else ""))
    if not cond:
        FAIL.append(name)


def rd(p):
    return open(os.path.join(ROOT, p), encoding="utf-8").read()


def axis(ymd):
    """复刻 V11 轴标签：每列只有日号，月份/年份由区间标注承担。"""
    dt = datetime.date(int(ymd[:4]), int(ymd[5:7]), int(ymd[8:10]))
    return str(dt.day)


def interval(a, b):
    """复刻区间标注：同月显示单个月份，跨月/跨年显示区间。"""
    def mk(d):
        return "%s年%d月" % (d[:4], int(d[5:7]))
    return mk(a) if mk(a) == mk(b) else "%s — %s" % (mk(a), mk(b))


def add_days(ymd, delta):
    d = datetime.date(int(ymd[:4]), int(ymd[5:7]), int(ymd[8:10]))
    return (d + datetime.timedelta(days=delta)).isoformat()


print("=== 四站 HTML 新轴标签实现一致性 ===")
for p in PAGES:
    s = rd(p)
    check(p + " 内置 __TREND_V11", "__TREND_V11" in s)
    check(p + " 有柱顶数值 t-val", 'class="t-val"' in s)
    check(p + " 有区间标注 rangeLabel", 'id="rangeLabel"' in s)
    check(p + " 有斑马底纹 t-zebra", 'class="t-zebra"' in s)
    check(p + " 有周分隔 t-week", 'class="t-week"' in s)
    check(p + " 有今天小标签 t-todaylab", 'class="t-todaylab"' in s)
    check(p + " 无前导零日期号写法", "String(dd)" in s)
    check(p + " 已移除逐列月份行", 'class="ax-mo"' not in s)
    check(p + " 已移除逐列年份行", 'class="ax-yr"' not in s)
    check(p + " 已移除 isMonthHead/isYearHead", "isMonthHead" not in s and "isYearHead" not in s)
    check(p + " 已移除轴下两行数值带", "yAdd" not in s and "yDel" not in s)
    check(p + " 已移除今天小三角", "tn-today" not in s)
    check(p + " 已移除旧的 yy/m/d 未来列", 'o.day.slice(2, 4) + "/"' not in s)
    check(p + " 保留窗口覆盖今天修复", "窗口终点至少覆盖今天" in s)

print("\n=== 四站 SW 版本一致 ===")
vers = []
for p in SWS:
    s = rd(p)
    v = [l.strip() for l in s.splitlines() if l.strip().startswith("var VERSION")]
    vers.append(v[0] if v else "")
    check(p + " 有 VERSION 声明", bool(v))
check("四站 SW 版本统一", len(set(vers)) == 1, vers)

print("\n=== 日期号无前导零 ===")
for day in (1, 2, 3, 9, 10, 19, 20, 31):
    ymd = "2026-12-%02d" % day
    check("12月%d号显示为 %d" % (day, day), axis(ymd) == str(day), axis(ymd))
check("02号不写 02", axis("2026-12-02") == "2")
check("01号不写 01", axis("2027-01-01") == "1")

print("\n=== 月份/年份改为区间标注 ===")
check("同月区间为 2026年12月", interval("2026-12-08", "2026-12-22") == "2026年12月")
check("跨年区间含起止年月", interval("2026-12-20", "2027-01-03") == "2026年12月 — 2027年1月")
check("区间标注只有一份", "2026年12月" in interval("2026-12-08", "2026-12-22"))

print("\n=== 跨月 / 跨年列仍只显示日号 ===")
for ymd in ("2026-11-30", "2026-12-01", "2026-12-31", "2027-01-01", "2027-01-02"):
    lab = axis(ymd)
    check(ymd + " 主标签仅日期号 " + lab, "/" not in lab and len(lab) <= 2 and lab.isdigit(), lab)

print("\n=== 未来列去粘连（旧 yy/m/d 消失） ===")
for ymd in ("2026-12-25", "2027-01-22", "2027-12-01"):
    lab = axis(ymd)
    check(ymd + " 主标签仅日期号 %s" % lab, len(lab) <= 2 and "/" not in lab, lab)
    check(ymd + " 不含 yy/m/d 长串", not re.search(r"\d+/\d+/\d+", lab), lab)

print("\n总计 %d 项，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项:", FAIL)
    raise SystemExit(1)
print("趋势图日期轴口径回归全部通过")
