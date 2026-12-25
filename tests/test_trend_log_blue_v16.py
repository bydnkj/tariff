# -*- coding: utf-8 -*-
"""__TREND_V16_LOG 回归：未来日期蓝色预计上架柱 + 纵轴对数刻度 + 超1000 深绿/深红。"""
import math, os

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


print("=== 1) 四站柱状图：未来蓝色 / 对数刻度 / 超千深绿深红 ===")
for p in PAGES:
    s = rd(p)
    check(p + " __TREND_V16_LOG 标记", "__TREND_V16_LOG" in s)
    check(p + " 对数刻度函数与映射", "function trendLogScale(v)" in s
          and "function y(v){ return BASE - PH * logScale.frac(v); }" in s)
    check(p + " 对数刻度十进制幂网格", "logScale.ticks.forEach(function(tv, k)" in s
          and "trendShort(tv)" in s)
    check(p + " 标题提示对数刻度", "对数刻度 · 点击日期查看当日业务明细" in s)
    check(p + " 未来日期以北京时间今天为界且只含预计上架",
          "if(seen[d] || d <= t0 || !(trendPreCount(d, prov) > 0)){ return; }" in s
          and "out.push({ day:d, add:0, pre:trendPreCount(d, prov), del:0, future:true });" in s)
    check(p + " 预计上架蓝色标签取 .p-pre 同色系",
          'document.querySelector(".p-pre")' in s and "preTxt:" in s and "pre: dark ?" in s)
    check(p + " 未来只画蓝色预计上架单柱",
          "var pairs = o.future" in s and '[up, cc - bw * 0.62, bw * 1.24, c.pre, c.preTxt, "预计上架", ".94"]' in s)
    check(p + " 未来分组浅蓝底 + 蓝色标题",
          'class="t-futbg"' in s and '" style="fill:' in s
          and "c.preTxt" in s and "预计上架 · " in s)
    check(p + " 超1000条目按数据改深绿/深红",
          "var BIG = 1000" in s and "up > BIG ? c.addHi : c.add" in s
          and "o.del > BIG ? c.delHi : c.del" in s
          and "addHi: dark ?" in s and "delHi: dark ?" in s)
    check(p + " 数值颜色与柱色同源", "tcol = p[4]" in s and 'fill="' + "' + tcol" in s)
    check(p + " aria-label 说明新口径", "对数刻度" in s and "未来日期蓝色预计上架" in s)

print("\n=== 2) 预览源码同步 ===")
js = rd("chart-preview/chart.js")
check("预览对数刻度", "function logScale(v)" in js)
check("预览未来蓝柱", "C.pre, C.preTxt, '预计上架'" in js)
check("预览超千深绿深红", "const BIG = 1000" in js and "C.addHi" in js and "C.delHi" in js)
check("预览分组标题预计上架", "预计上架 · ${FUTURE.length} 天" in js)

print("\n=== 3) 对数刻度几何复刻 ===")
def log_scale(v):
    m = max(1, float(v))
    top = max(10, 10 ** math.ceil(math.log10(m)))
    ticks, t = [], 1
    while t <= top:
        ticks.append(t)
        t *= 10
    return top, ticks, lambda n: math.log(1 + max(0, n)) / math.log(1 + top)

for mx, want_top, want_ticks in [(8, 10, [1, 10]), (600, 1000, [1, 10, 100, 1000]),
                                 (1782, 10000, [1, 10, 100, 1000, 10000])]:
    top, ticks, frac = log_scale(mx)
    check("max=%s 上限=%s" % (mx, want_top), top == want_top)
    check("max=%s 网格=%s" % (mx, want_ticks), ticks == want_ticks)
    check("max=%s 最高柱不超顶" % mx, 0 < frac(mx) <= 1)
check("对数刻度压缩大数同时抬起小数", log_scale(1782)[2](8) / log_scale(1782)[2](1782) > 8 / 1782 * 4)
check("单调性", all(log_scale(1782)[2](a) < log_scale(1782)[2](b) for a, b in ((0, 1), (1, 8), (8, 77), (77, 1782))))

print("\n总计 %d 项，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项:", FAIL)
    raise SystemExit(1)
print("v16 未来蓝柱 / 对数刻度 / 超千深绿深红回归全部通过")
