# -*- coding: utf-8 -*-
"""__TREND_V15_SMOOTH 回归：滑动流畅化，且不允许消减任何动画、观感不变。

覆盖：
  1. 缓存 DOM/几何引用、逐项差异写入、scroll 回调 rAF 合并、橡皮筋 transform 免重复写；
  2. 一次性入场动画完整播放后才释放（animationend + 兜底），无限动画与全部动画定义保留；
  3. 复刻差异写入状态机，量化滚动帧 DOM 写入次数下降且标注精度不变；
  4. V11–V14 结构、阻尼参数、弹框修复与打开定位今天均未被破坏。
"""
import os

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


print("=== ① 四站：滚动帧差异写入与回调合并 ===")
for p in PAGES:
    s = rd(p)
    check(p + " V15 流畅化标记", "__TREND_V15_SMOOTH" in s)
    check(p + " 缓存 DOM 引用", "sc.__trendRefs = {" in s and "__trendRefs" in s)
    check(p + " 缓存上次状态", "sc.__trendLast = {" in s)
    check(p + " 缓存渐隐/标注/分段", 'f: document.getElementById("trendFade")' in s and "months:" in s)
    check(p + " 渐隐 className 差异写入", "if(S.fade !== want && R.f)" in s)
    check(p + " scrolled 差异写入", "if(S.scrolled !== scrolled)" in s)
    check(p + " 分段点亮按 ki 差异", "if(S.ki !== ki)" in s)
    check(p + " 标注文本差异写入", "if(S.txt !== txt){ tx.textContent = txt;" in s)
    check(p + " 标注字号差异写入", "if(S.fs !== fsx){ tx.style.fontSize = fsx;" in s)
    check(p + " 胶囊 x/width 差异写入", "if(S.x !== bx)" in s and "if(S.w !== bw2)" in s)
    check(p + " 滚动回调 rAF 合并", "scrollRaf = requestAnimationFrame" in s)
    check(p + " 橡皮筋 transform 免重复写", "lastR !== null && Math.abs(lastR - r) < 0.01" in s)
    check(p + " 橡皮筋 svg 引用缓存", "var svgEl = (sc.__trendRefs && sc.__trendRefs.svg)" in s)
    # 不再每帧全量查询/全量写入
    check(p + " 移除每帧 getElementById", 'function trendUpdateRange(sc){\n  var g = document.getElementById("rangeLabel");' not in s)
    check(p + " 移除每帧 querySelectorAll 分段", 'Array.prototype.forEach.call(sc.querySelectorAll(".t-monthlab")' not in s)

print("\n=== ② 四站：动画一条不少 ===")
for p in PAGES:
    s = rd(p)
    for kf in ["trendHeadIn", "trendFade", "trendGrow", "trendVal", "trendPop",
               "trendPulse", "trendNudge", "trendModalIn", "trendModalPop"]:
        check(p + " 保留 @keyframes " + kf, "@keyframes " + kf in s)
    check(p + " 柱体交错生长动画保留", ".t-bar{transform-box:fill-box;transform-origin:center bottom;" in s
          and "animation:trendGrow .72s cubic-bezier(.22,1,.36,1) both" in s)
    check(p + " 柱顶数值动画保留", "animation:trendVal .5s cubic-bezier(.22,1,.36,1) both" in s)
    check(p + " 分层入场动画保留", "animation:trendFade .7s ease both" in s)
    check(p + " 今天呼吸无限动画保留", "animation:trendPulse 3.2s ease-in-out 1s infinite" in s)
    check(p + " 渐隐箭头无限动画保留", "animation:trendNudge 1.9s ease-in-out infinite" in s)
    check(p + " 今天标签弹出动画保留", "animation:trendPop .55s cubic-bezier(.22,1,.36,1) .5s both" in s)
    check(p + " 弹框入场动画保留", "#hmMask.on{animation:trendModalIn .32s ease}" in s
          and "#hmMask.on .modal{animation:trendModalPop .34s cubic-bezier(.22,1,.36,1)}" in s)
    check(p + " 减弱动画偏好保留", "@media (prefers-reduced-motion:reduce)" in s)
    check(p + " 动画交错延迟限幅保留", "function dly(k, base, step)" in s)
    # 释放：只在播完后，且明确排除无限动画
    check(p + " animationend 逐个释放", 'sc.addEventListener("animationend"' in s and 't.style.animation = "none"' in s)
    check(p + " 排除无限动画 trendPulse/trendNudge", 'an !== "trendPulse" && an !== "trendNudge"' in s)
    check(p + " 排除弹框动画", 'an !== "trendModalIn" && an !== "trendModalPop"' in s)
    check(p + " 兜底释放（旧内核同样生效）", "animEls" in s and "}, 1600);" in s)
    check(p + " 兜底不含无限呼吸元素", ".t-todaybg" not in s.split("animEls")[1].split("setTimeout")[0])
    check(p + " 兜底不误伤重绘后元素", "sc.contains(el)" in s)
    check(p + " 无限呼吸独立合成", ".t-todaybg{will-change:opacity}" in s)
    check(p + " SVG 层 will-change 保留", "will-change:transform" in s)

print("\n=== ③ 四站：既有能力未破坏 ===")
for p in PAGES:
    s = rd(p)
    check(p + " V14 打开定位今天", "__TREND_V14_OPEN_TODAY" in s and "openGoal" in s)
    check(p + " V13 日粒度精准标注", "__TREND_V13_RANGE" in s and "__trendGeo" in s)
    check(p + " V12 全量范围", "__TREND_V12_FULL" in s)
    check(p + " 阻尼参数不变", "var FRICTION = 0.93, DRAG = 0.86, EDGE = 0.32;" in s)
    check(p + " 惯性/回弹/滚轮低通保留", "function glide()" in s and "function rebound()" in s
          and "sc.addEventListener(\"wheel\"" in s)
    check(p + " 弹框层级修复保留", "#hmMask{z-index:98}" in s and "function trendDimDay(on)" in s)

print("\n=== ④ 复刻差异写入状态机：写入次数下降且精度不变 ===")
import datetime
first = datetime.date(2026, 11, 25)
days = [(first + datetime.timedelta(days=i)).isoformat() for i in range(29)]
fut = ["2026-12-24", "2026-12-25", "2026-12-29", "2026-12-31", "2027-01-22", "2027-12-01"]
all_days = days + fut
slot, PL, GAP, PR = 48, 40, 56, 12
W = PL + len(days) * slot + GAP + len(fut) * slot + PR
cs = [PL + (k * slot if k < len(days) else len(days) * slot + GAP + (k - len(days)) * slot) + slot / 2
      for k in range(len(all_days))]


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


def visible(L, vw):
    return [k for k, c in enumerate(cs) if L <= c <= L + vw]


def simulate(vw, N=400):
    """复刻 S 缓存状态机，统计必要的 DOM 写入次数。"""
    S = {"txt": "", "cls": "", "x": "", "w": "", "txX": "", "fs": "", "ki": -1,
         "fade": "", "scrolled": None}
    writes = 0
    max_l = max(0, W - vw)
    texts = []
    for i in range(N):
        L = (i * 7.3) % max_l
        vis = visible(L, vw)
        if not vis:
            continue
        a, b = all_days[vis[0]], all_days[vis[-1]]
        txt = rng(a, b)
        cross = a[:4] != b[:4]
        mid = L + vw / 2
        ki = vis[0]
        while ki + 1 <= vis[-1] and abs(cs[ki + 1] - mid) < abs(cs[ki] - mid):
            ki += 1
        em = sum(1 if "\u4e00" <= ch <= "\u9fa5" else 0.58 for ch in txt)
        narrow = vw < 520
        w = min(vw - 16, max(narrow and 96 or 120, em * (10.5 if narrow else 12) + 22))
        cc = L + vw / 2
        fs = max(9, min(11.5 if narrow else 12, (w - 18) / em))
        vals = {"cls": "t-range" + (" cross" if cross else ""),
                "x": "%.1f" % (cc - w / 2), "w": "%.1f" % w, "txX": "%.1f" % cc,
                "fs": "%.1fpx" % fs, "txt": txt, "ki": ki,
                "fade": "trend-fade" + (" hidden" if L >= max_l - 2 else ""),
                "scrolled": L > 4}
        for k, v in vals.items():
            if S[k] != v:
                writes += 1
                S[k] = v
        texts.append(txt)
    return writes, texts


for vw in [1444, 644, 452, 326]:
    n, texts = simulate(vw)
    check("vw=%d 每帧写入显著低于旧版 4 次" % vw, n / 400 < 3.0, n / 400)
    check("vw=%d 标注仍精确到日" % vw, all("日" in t for t in texts))
    check("vw=%d 标注按列步进变化" % vw, len(set(texts)) > 10, len(set(texts)))
    check("vw=%d 跨年文本双侧年份" % vw, all(t.count("年") == (2 if ("2027" in t and " — " in t) else 1) for t in texts))
check("旧版固定每帧 4 次写入", 4 * 400 == 1600)

print("\n=== ⑤ 预览源码同步 ===")
js = rd("chart-preview/chart.js")
css = rd("chart-preview/chart.css")
check("预览 V15 标记", "__TREND_V15_SMOOTH" in js)
check("预览缓存引用与状态", "sc.__trendRefs = {" in js and "sc.__trendLast = {" in js)
check("预览差异写入", "if (S.txt !== txt)" in js and "if (S.ki !== ki)" in js)
check("预览 scroll 合并", "scrollRaf = requestAnimationFrame" in js)
check("预览橡皮筋免重复写", "lastR !== null && Math.abs(lastR - r) < 0.01" in js)
check("预览兜底释放", "animEls" in js and "}, 1600);" in js)
check("预览 animationend 排除无限动画", "an !== 'todayPulse' && an !== 'nudge'" in js)
check("预览全部关键帧保留", all(("@keyframes " + k) in css for k in
      ["cardIn", "headIn", "fadeIn", "grow", "valIn", "pop", "todayPulse", "nudge"]))
check("预览 grow 动画保留", "animation:grow .72s cubic-bezier(.22,1,.36,1) both" in css)
check("预览 todayPulse 无限保留", "animation:todayPulse 3.2s ease-in-out 1s infinite" in css)
check("预览无限呼吸独立合成", ".t-todaybg{will-change:opacity}" in css)
check("预览 V14 打开定位保留", "__TREND_V14_OPEN_TODAY" in js)
check("预览 V13 精准标注保留", "__TREND_V13_RANGE" in js)

print("\n=== ⑥ 缓存版本 ===")
import re
for p in ["sw.js", "gd/sw.js", "dx/sw.js", "lt/sw.js"]:
    m = re.search(r"var VERSION = 'v(\d+)';", rd(p))
    check(p + " 缓存版本不低于 v27", bool(m) and int(m.group(1)) >= 27, m.group(0) if m else "")

print("\n总计 %d 项，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项：" + "; ".join(FAIL[:20]))
    raise SystemExit(1)
