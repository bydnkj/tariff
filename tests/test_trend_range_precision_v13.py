# -*- coding: utf-8 -*-
"""__TREND_V13_RANGE 回归：滑动时下方「年月日」标签精准化，UI 风格保持不变。

覆盖：
  1. 四站 + 预览源码均按「列中心二分」取视口内首末日，不再按月份去重/截断；
  2. 区间文本精确到日，同月省略重复前缀、跨月同年保留年份、跨年两侧完整年份；
  3. 跨年蓝底白字醒目、年月分段标签随视口中心点亮且唯一；
  4. 胶囊宽度与字号按字符宽度估算，长文本不溢出；原有 V11/V12 结构不被破坏。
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


print("=== ① 四站：按列中心二分取可见首末日 ===")
for p in PAGES:
    s = rd(p)
    check(p + " V13 精准标注标记", "__TREND_V13_RANGE" in s)
    check(p + " 缓存列中心几何", "sc.__trendGeo = all.map" in s)
    check(p + " 二分判定可见首末列", "while(lo < hi)" in s and "geo[m].c < L" in s and "geo[m].c <= R" in s)
    check(p + " 取日到日粒度", "Number(d.slice(8, 10))" in s)
    check(p + " 同年同月省略重复前缀", 'a.slice(0, 7) === b.slice(0, 7)' in s)
    check(p + " 跨年两侧完整年份", 'cross){ txt = full(a) + " — " + full(b)' in s)
    check(p + " 跨年蓝底白字", '"t-range" + (cross ? " cross" : "")' in s)
    check(p + " 分段标签带列范围", 'data-k0="' in s and 'data-k1="' in s)
    check(p + " 当前分段唯一点亮", 'cls.indexOf(" cur") >= 0' in s and 'want ? cls + " cur"' in s)
    check(p + " 字号按字符宽度估算", "/[\\u4e00-\\u9fa5]/.test(txt.charAt(i))" in s)
    check(p + " 胶囊宽度限幅不溢出", "Math.min(vw - 16," in s)
    # 旧口径已移除
    check(p + " 不再按月去重拼接", "mks.push(mk2)" not in s and "mks.slice(0, 3)" not in s)
    check(p + " 不再遍历热区取月份", 'sc.querySelectorAll(".td-hit")' not in s)
    # V11/V12 结构保留
    check(p + " V12 全量范围保留", "__TREND_V12_FULL" in s)
    check(p + " 阻尼与动画保留", "trendAttachDamped" in s and "function dly(k, base, step)" in s)
    check(p + " 弹框层级修复保留", "#hmMask{z-index:98}" in s)

print("\n=== ② 四站 CSS：风格内的当前分段高亮 ===")
for p in PAGES:
    s = rd(p)
    check(p + " 当前段描边加粗", ".t-monthlab.cur rect{stroke-width:2" in s)
    check(p + " 当前段文字用主色", ".t-monthlab.cur text{fill:var(--tx)}" in s)
    check(p + " 跨年当前段仍蓝底白字", ".t-monthlab.cross.cur text{fill:#fff}" in s)
    check(p + " 粘性跨年样式保留", ".t-range.cross rect{fill:#2f6bff}" in s and ".t-range.cross text{fill:#fff}" in s)

print("\n=== ③ 复刻：区间文本精确到日 ===")
def full(d):
    return "%s年%d月%d日" % (d[:4], int(d[5:7]), int(d[8:10]))


def md(d):
    return "%d月%d日" % (int(d[5:7]), int(d[8:10]))


def rng(a, b):
    """复刻 trendUpdateRange 的区间文本口径。"""
    cross = a[:4] != b[:4]
    if a == b:
        return full(a)
    if cross:
        return full(a) + " — " + full(b)
    if a[:7] == b[:7]:
        return "%s年%d月%d日 — %d日" % (a[:4], int(a[5:7]), int(a[8:10]), int(b[8:10]))
    return "%s年%s — %s" % (a[:4], md(a), md(b))


cases = [
    ("2026-12-22", "2026-12-22", "2026年12月22日", False),
    ("2026-12-17", "2026-12-23", "2026年12月17日 — 23日", False),
    ("2026-11-25", "2026-12-03", "2026年11月25日 — 12月3日", False),
    ("2026-12-21", "2027-01-22", "2026年12月21日 — 2027年1月22日", True),
    ("2026-12-01", "2027-12-01", "2026年12月1日 — 2027年12月1日", True),
    ("2026-12-24", "2027-12-01", "2026年12月24日 — 2027年12月1日", True),
]
for a, b, want, cross in cases:
    got = rng(a, b)
    check("区间 %s → %s = %s" % (a, b, want), got == want, got)
    check("区间含日号", "日" in got)
    check("跨年判定 %s" % (a[:4] != b[:4]), (a[:4] != b[:4]) == cross)
    if cross:
        check("跨年两侧均带年份", got.count("年") == 2, got)
    else:
        check("同年只带一份年份", got.count("年") == 1, got)

print("\n=== ④ 复刻：列中心二分的滑动精准性 ===")
# 全量 29 天历史 + 6 个未来列，槽位 46px，PL=32，GROUP_GAP=30
first = datetime.date(2026, 11, 25)
days = [(first + datetime.timedelta(days=i)).isoformat() for i in range(29)]
fut = ["2026-12-24", "2026-12-25", "2026-12-29", "2026-12-31", "2027-01-22", "2027-12-01"]
all_days = days + fut
slot, PL, GAP, PR = 46, 32, 30, 8
hist_w = len(days) * slot


def x_at(k):
    return PL + (k * slot if k < len(days) else hist_w + GAP + (k - len(days)) * slot)


geo = [{"d": d, "c": x_at(k) + slot / 2} for k, d in enumerate(all_days)]
W = PL + hist_w + (GAP + len(fut) * slot) + PR


def visible(L, vw):
    """复刻 JS 二分：列中心落在 [L, L+vw] 内才计入。"""
    lo, hi = 0, len(geo)
    while lo < hi:
        m = (lo + hi) >> 1
        if geo[m]["c"] < L:
            lo = m + 1
        else:
            hi = m
    i0 = lo
    lo, hi = 0, len(geo)
    while lo < hi:
        m = (lo + hi) >> 1
        if geo[m]["c"] <= L + vw:
            lo = m + 1
        else:
            hi = m
    i1 = lo - 1
    return (i0, i1) if i1 >= i0 else None


check("几何列数 = 全量 35 列", len(geo) == 35, len(geo))
check("SVG 总宽与槽位一致", W == 1680, W)
vw = 326
max_l = W - vw
check("最大滚动距离", max_l == 1354, max_l)
# 视口内可见列与二分结果一致（线性对照）
for L in [0, 46, 200, 600, 900, 1200, 1354]:
    v = visible(L, vw)
    expect = [k for k, o in enumerate(geo) if L <= o["c"] <= L + vw]
    check("L=%d 二分与线性一致" % L, v == (expect[0], expect[-1]) if expect else v is None, (v, expect[:1], expect[-1:]))
    if v:
        check("L=%d 首末日与几何同源" % L,
              (geo[v[0]]["d"], geo[v[1]]["d"]) == (all_days[expect[0]], all_days[expect[-1]]))
# 滑动按列步进：每前进一个槽位，区间文本随之变化
texts = []
for L in range(0, max_l + 1, 46):
    v = visible(L, vw)
    if v:
        texts.append(rng(geo[v[0]]["d"], geo[v[1]]["d"]))
check("滑动样本数", len(texts) >= 29, len(texts))
check("滑动时标注持续变化（精准而非恒定月份）", len(set(texts)) >= len(texts) - 2, len(set(texts)))
check("每个滑动样本都精确到日", all("日" in t for t in texts))
check("跨年样本出现完整双侧年份", any(t.count("年") == 2 for t in texts))
check("最左样本从建站日起", texts[0].startswith("2026年11月25日"), texts[0])
check("最右样本覆盖 2027 年", "2027年12月1日" in texts[-1], texts[-1])

print("\n=== ⑤ 复刻：当前分段标签点亮唯一且与中心列对应 ===")
segs = []
for k, d in enumerate(all_days):
    mk, fu = d[:7], k >= len(days)
    if not segs or segs[-1]["mk"] != mk or segs[-1]["future"] != fu:
        segs.append({"mk": mk, "future": fu, "k0": k, "k1": k})
    else:
        segs[-1]["k1"] = k


def cur_at(L, vw):
    v = visible(L, vw)
    if not v:
        return []
    i0, i1 = v
    mid = L + vw / 2
    ki = i0
    while ki + 1 <= i1 and abs(geo[ki + 1]["c"] - mid) < abs(geo[ki]["c"] - mid):
        ki += 1
    return [g["mk"] + ("(未来)" if g["future"] else "") for g in segs if g["k0"] <= ki <= g["k1"]]


check("分段数 = 5", len(segs) == 5, len(segs))
for L in [0, 46, 200, 600, 900, 1200, 1354]:
    c = cur_at(L, vw)
    check("L=%d 当前分段唯一" % L, len(c) == 1, c)
check("最左点亮 2026年11月", cur_at(0, vw) == ["2026-11"], cur_at(0, vw))
check("中段点亮 2026年12月", cur_at(600, vw) == ["2026-12"], cur_at(600, vw))
check("最右点亮未来 2026年12月", cur_at(1354, vw) == ["2026-12(未来)"], cur_at(1354, vw))

print("\n=== ⑥ 预览源码同步 ===")
js = rd("chart-preview/chart.js")
css = rd("chart-preview/chart.css")
check("预览 V13 标记", "__TREND_V13_RANGE" in js)
check("预览缓存列中心", "sc.__trendGeo = all.map" in js)
check("预览二分判定", "while (lo < hi)" in js and "geo[m].c < L" in js)
check("预览日粒度文本", "Number(d.slice(8,10))" in js)
check("预览同年同月省略", "a.slice(0,7) === b.slice(0,7)" in js)
check("预览跨年完整年份", "full(a) + ' — ' + full(b)" in js)
check("预览分段列范围", 'data-k0="${g.k0}"' in js and 'data-k1="${g.k1}"' in js)
check("预览当前段点亮", "cls.indexOf(' cur') >= 0" in js)
check("预览字号按字符宽度", "for (const ch of txt)" in js)
check("预览不再按月去重", "mks.slice(0,3)" not in js)
check("预览 CSS 当前段高亮", ".t-monthlab.cur rect{stroke-width:2" in css)
check("预览 CSS 跨年段白字", ".t-monthlab.cross.cur text{fill:#fff}" in css)
check("预览数据全量 29 天", len(re.findall(r"\{ day:'\d{4}-\d{2}-\d{2}', add:", js)) == 29)
check("预览无框选说明文字", all("左右滑动查看其他日期的上下架业务" not in rd("chart-preview/" + p)
                                for p in ["desktop.html", "mobile.html"]))

print("\n总计 %d 项，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项：" + "; ".join(FAIL[:20]))
    raise SystemExit(1)
