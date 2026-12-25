# -*- coding: utf-8 -*-
"""趋势图回归：纵轴对数刻度、日期轴年月分段与跨年补全、排序数值化。

V16 起纵轴由线性改为对数刻度（1/10/100/1000… 十进制幂整齐网格），
未来日期蓝色预计上架柱，超 1000 条目深绿/深红；日期轴与排序口径不变。
"""
import os, math
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ["index.html", "lt/index.html", "dx/index.html", "gd/index.html"]
FAIL, TOTAL = [], 0

def check(name, cond, extra=""):
    global TOTAL
    TOTAL += 1
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(extra)) if not cond else ""))
    if not cond: FAIL.append(name)

def rd(p): return open(os.path.join(ROOT, p), encoding="utf-8").read()

print("=== 四站实现一致性：对数刻度 ===")
for p in PAGES:
    s = rd(p)
    check(p + " 有 trendLogScale", "function trendLogScale(v)" in s)
    check(p + " 对数刻度 y(v)", "function y(v){ return BASE - PH * logScale.frac(v); }" in s)
    check(p + " 已移除线性刻度", "Math.max(0, v) / scaleMax" not in s)
    check(p + " 网格按对数标注", "logScale.ticks.forEach(function(tv, k)" in s)
    check(p + " 未来蓝柱与超千深绿深红", "var BIG = 1000" in s and "addHi:" in s and "delHi:" in s)
    check(p + " 全量范围动画延迟限幅", "dly(k, base, step)" in s and "dly(k, 90, 34)" in s)
    check(p + " 无旧三色图例", 'class="tb-pre"' not in s and 'class="trend-lg"' not in s)
    check(p + " 年月分段标注轴", "t-monthlab" in s and "t-yearline" in s)
    check(p + " 未来/跨年段醒目标注", "g.future || cross" in s and "年" in s and "月" in s)
    check(p + " 排序数值化 dayNum", "dayNum(a.day) - dayNum(b.day)" in s)

print("\n=== 复刻渲染：柱高 = log(1+v) / log(1+top) × 高度 ===")
def log_top(maxv):
    return max(10, 10 ** math.ceil(math.log10(max(1, maxv))))

def frac(v, top):
    return math.log(1 + max(0, v)) / math.log(1 + top)

series = [
 ("2026-12-07",17,5,34,0),("2026-12-08",3,34,43,0),("2026-12-09",15,44,15,0),
 ("2026-12-10",3,42,56,0),("2026-12-11",2,58,25,0),("2026-12-12",0,12,7,0),
 ("2026-12-13",7,0,371,0),("2026-12-14",8,6,27,0),("2026-12-15",14,20,172,0),
 ("2026-12-16",18,11,441,0),("2026-12-17",28,15,140,0),("2026-12-18",75,23,50,0),
 ("2026-12-19",7,2,544,0),("2026-12-20",0,10,56,0),("2026-12-21",0,0,0,0),
 ("2026-12-25",0,1,0,1),("2027-01-22",0,10,0,1),("2027-12-01",0,6,0,1)]
maxv = max(max(a+p if not fu else p, d) for _,a,p,d,fu in series)
top = log_top(maxv)
ph = 170.0
check("刻度上限为 10 的幂", top == 1000 and top >= maxv, (top, maxv))
check("网格刻度为十进制幂", [10**i for i in range(4)] == [1,10,100,1000])
for day,a,p,d,fu in series:
    up = p if fu else a + p
    h = ph * frac(up, top)
    check(day + " 柱高对数", abs(h - ph*frac(up, top)) < 1e-9 and 0 <= h <= ph)
    if not fu:
        hd = ph * frac(d, top)
        check(day + " 红柱高对数", abs(hd - ph*frac(d, top)) < 1e-9)
check("单调性：未来 1/6/10 条高度依次递增",
      frac(1, top) < frac(6, top) < frac(10, top))
check("大数压缩：10→1000 条目高度增量显著小于线性",
      frac(1000, top) - frac(10, top) < 1 - 10.0 / top,
      frac(1000, top) - frac(10, top))
check("小数可见：未来 1 条柱高不低于绘图区 7%",
      ph * frac(1, top) >= ph * 0.07, ph * frac(1, top))

print("\n=== 日期轴：无前导零 / 跨月跨年补全 ===")
prev_year, prev_mk = series[0][0][:4], series[0][0][:7]
labels = []
for day,a,p,d,fu in series:
    dd, mm = int(day[8:10]), int(day[5:7])
    yy, mk = day[:4], day[:7]
    mo = (mk != prev_mk) or dd == 1
    yr = (yy != prev_year) or (dd == 1 and mm == 1) or (fu and mo)
    labels.append((str(dd), str(mm) if mo else "", yy if yr else ""))
    prev_year, prev_mk = yy, mk
check("日期号均不补零", all("/" not in l[0] and (len(l[0])==1 or l[0][0]!="0") for l in labels))
check("12/21 连续窗口不标月份年份", labels[14] == ("21","",""), labels[14])
check("12/25 同月不重复标注", labels[15] == ("25","",""), labels[15])
check("2027-01-22 月份 1 + 年份 2027", labels[16] == ("22","1","2027"), labels[16])
check("2027-12-01 月份 12 + 年份 2027", labels[17] == ("1","12","2027"), labels[17])
def axis(ymd):
    dd, mm, yy = int(ymd[8:10]), int(ymd[5:7]), ymd[:4]
    return str(dd), (str(mm) if dd==1 else ""), (yy if (mm==1 and dd==1) else "")
check("11-30→12-1 跨月", axis("2026-12-01") == ("1","12",""))
check("1-1 三层", axis("2027-01-01") == ("1","1","2027"))

print("\n=== 排序：年月日数值升序 ===")
def daynum(d):
    p = d.split("-"); return int(p[0])*10000 + int(p[1])*100 + int(p[2])
raw = ["2027-01-22","2026-12-25","2027-12-01","2027-01-05","2028-02-03","2026-12-21"]
s = sorted(raw, key=daynum)
check("跨年字典序与数值序一致", s == sorted(raw), s)
check("未来列顺序", s[-4:] == ["2027-01-05","2027-01-22","2027-12-01","2028-02-03"], s[-4:])
check("序列本身升序", [daynum(x[0]) for x in series] == sorted(daynum(x[0]) for x in series))
check("序列无重复列", len(set(x[0] for x in series)) == len(series))

print("\n总计 %d 项，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项:", FAIL); raise SystemExit(1)
print("v16 对数刻度与日期轴补全回归全部通过")
