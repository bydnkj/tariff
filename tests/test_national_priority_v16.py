# -*- coding: utf-8 -*-
"""__TREND_V16_NATIONAL / V17 兼容回归：全国置顶、无黑字、标签右侧「涉及省份[N]」。

覆盖：
  1. 四站共用的全国识别 / 稳定置顶 / 摘要胶囊 helper，及其在 histCs、stdRender、
     trendGroupHTML 三处渲染路径上的接入；
  2. secHtml 不再生成下方 pvline 黑字，省份信息只保留在 chip 的 title 与 N省 角标；
  3. provBlock / stdProv 把可点击灰框追加到标签右侧，沿用原胶囊色系与居中样式；
  4. 复刻稳定分区与摘要文本逻辑，用真实历史数据校验顺序与文本；
  5. V11–V15 能力、弹框修复、阻尼与动画、缓存版本均未被破坏。
"""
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


print("=== ① 四站：V16 结构与 helper ===")
for p in PAGES:
    s = rd(p)
    check(p + " V16 标记", "__TREND_V16_NATIONAL" in s)
    check(p + " 全国识别 histNatKey", "function histNatKey(k, nm){" in s)
    check(p + " quanguo 判定", 'p === "quanguo"' in s and 'p === "全网(全国)"' in s
          and 'n === "全网(全国)"' in s)
    check(p + " 全国判定 histNational", "function histNational(c){ return !!histNatKey" in s)
    check(p + " 稳定分区 histNatFirst", "function histNatFirst(cs){" in s
          and "histNational(x.c) ? a : b" in s and "return a.concat(b);" in s)
    check(p + " 摘要胶囊 histNatSummary", "function histNatSummary(c, opt){" in s)
    check(p + " 四类 provs 汇总", '["added_provs", "restored_provs", "modified_provs", "removed_provs"]' in s)
    check(p + " 省份去重", "if(seen[pv]){ return; }" in s and "seen[pv] = 1;" in s)
    check(p + " 省份名走 NAME_MAP", "(window.NAME_MAP && NAME_MAP[pv]) || pv" in s)
    check(p + " 真实省份汇总 histNatProvs", "function histNatProvs(c){" in s)
    check(p + " 涉及省份[N] 文本", ">涉及省份[' + names.length + ']</button>" in s)
    check(p + " 灰框可点击", 'data-nat="1"' in s and 'title="点击查看涉及省份"' in s)
    check(p + " 摘要只在全国分组", "if(!histNational(c)){ return names; }" in s)
    check(p + " 无 provs 不加胶囊", 'if(!names.length){ return ""; }' in s)
    check(p + " p-nat 胶囊样式", ".p-nat{" in s and "border:1px dashed var(--bd2)" in s)
    check(p + " 亮色主题适配", '[data-theme="light"] .p-nat{' in s)

print("\n=== ② 四站：不再有下方黑字 ===")
for p in PAGES:
    s = rd(p)
    check(p + " 无 pvline 生成", '<div class="pvline">' not in s)
    check(p + " 无 pvline CSS", ".pvline{" not in s and ".pvline b{" not in s)
    check(p + " 无同步黑字文案", "同步 ' + pvs.length + ' 省" not in s)
    check(p + " 无 pvLines 变量", "var pvLines" not in s and "pvLines +" not in s)
    check(p + " secHtml 输出不含 pvLines", 'more + "</div>"' in s)
    check(p + " chip title 保留同步省份", "title=\"同步省份：" in s)
    check(p + " chip 右侧保留 N省 角标", 'pvs.length + "省"' in s)
    check(p + " chip 差异化标注保留", 'nd + "项"' in s)

print("\n=== ③ 四站：全国置顶与标签右侧摘要 ===")
for p in PAGES:
    s = rd(p)
    check(p + " histCs 返回稳定分区", "return histNatFirst(cs);" in s)
    check(p + " provBlock 追加摘要", 'pills += histNatSummary(c, {src:"hist", a:hi, b:ci});' in s
          and "标签右侧" in s)
    check(p + " 摘要在 ti-r 标签行内", "'<div class=\"ti-r\">' + pills + \"</div></div>\"" in s)
    check(p + " 分类标签居中样式保留", ".tg-hd{align-items:center}" in s
          and ".tg-hd .ti-r > *{margin-bottom:0}" in s)
    check(p + " 当日明细分组全国优先", "histNatKey(b, y) - histNatKey(a, x)" in s)
    check(p + " 其余省份仍按名称排序", "x < y ? -1 : (x > y ? 1 : 0)" in s)

s = rd("index.html")
check("主站 std 视图全国置顶", "cs = histNatFirst(cs);   /* __TREND_V16_NATIONAL：全国置顶 */" in s)
check("主站 stdProv 追加摘要", 'pills += histNatSummary(c, {src:"std", a:ri, b:ci});' in s)
for p in PAGES[1:]:
    check(p + " 无 std 视图（不应误注入）", "function stdProv(" not in rd(p))

print("\n=== ④ 复刻稳定分区：真实数据顺序 ===")
hist = json.load(open(os.path.join(ROOT, "data/history.json"), encoding="utf-8"))
rec = hist[-1]
prov_order = [k for k in rec if k != "ts"]


def nat_key(k, name=""):
    return 1 if (k in ("quanguo", "全国", "全网(全国)")
                 or name in ("全国", "全网(全国)")
                 or name.startswith("全网(") or name.startswith("全国")) else 0


def nat_first(cs):
    a, b = [], []
    for x in cs:
        (a if nat_key(x["prov"], x.get("name", "")) else b).append(x)
    return a + b


cs = [{"prov": k, "name": k} for k in prov_order]
out = nat_first(cs)
check("最新记录含 quanguo", "quanguo" in prov_order)
check("全国排第一", out[0]["prov"] == "quanguo", out[0])
check("其余省份原序不变",
      [x["prov"] for x in out[1:]] == [k for k in prov_order if k != "quanguo"])
check("分区不丢省份", len(out) == len(cs))
check("无全国时原样", nat_first([{"prov": "guangdong"}, {"prov": "hebei"}]) ==
      [{"prov": "guangdong"}, {"prov": "hebei"}])
check("多个全国仍稳定", [x["prov"] for x in nat_first(
    [{"prov": "gd"}, {"prov": "quanguo"}, {"prov": "hb"}, {"prov": "全国"}])] ==
    ["quanguo", "全国", "gd", "hb"])
check("名称口径也能识别", nat_key("x", "全网(全国)") == 1 and nat_key("x", "全国") == 1
      and nat_key("全国", "") == 1 and nat_key("guangdong", "广东") == 0)

print("\n=== ⑤ 复刻摘要文本：真实 provs 数据 ===")
latest = json.load(open(os.path.join(ROOT, "data/latest.json"), encoding="utf-8"))
NAME_MAP = {x["section"]: x["name"] for x in latest["sections"]}
NAME_MAP.setdefault("quanguo", "全网(全国)")


def summary(c):
    if not nat_key(c.get("prov", ""), c.get("name", "")):
        return "", ""
    seen, names = set(), []
    for k in ["added_provs", "restored_provs", "modified_provs", "removed_provs"]:
        for n, pvs in (c.get(k) or {}).items():
            for pv in pvs:
                if pv in seen:
                    continue
                seen.add(pv)
                names.append(NAME_MAP.get(pv, pv))
    if not names:
        return "", ""
    full = "、".join(names)
    return "涉及省份[" + str(len(names)) + "]", names


pvs_by_day = {}
for h in hist:
    q = h.get("quanguo")
    if not isinstance(q, dict):
        continue
    maps = {k: q[k] for k in q if k.endswith("_provs")}
    if maps:
        pvs_by_day[h["ts"]] = dict(q, prov="quanguo", name="全网(全国)")
check("真实数据存在全国同步省份记录", len(pvs_by_day) > 0)
for ts, q in list(pvs_by_day.items())[:12]:
    txt, title = summary(q)
    check("灰框为涉及省份[N] @" + ts[:10], re.fullmatch(r"涉及省份\[\d+\]", txt) is not None, txt)
    check("数字与真实省份列表一致 @" + ts[:10], int(re.search(r"\d+", txt).group()) == len(title), (txt, title))
_t, _n = summary(pvs_by_day.get(rec["ts"], {}))
check("最新记录灰框与真实省份数一致",
      _t == "" or (re.fullmatch(r"涉及省份\[\d+\]", _t) is not None
                   and int(re.search(r"\d+", _t).group()) == len(_n)), (_t, _n))
check("无 provs 的全国组不加胶囊", summary({"prov": "quanguo", "name": "全网(全国)",
                                         "removed_names": ["X"]})[0] == "")
check("非全国组不加胶囊", summary({"prov": "guangdong", "name": "广东",
                               "removed_provs": {"X": ["beijing"]}})[0] == "")
check("多省份去重后计数", summary({"prov": "quanguo", "name": "全网(全国)",
                              "added_provs": {"A": ["beijing", "hebei"],
                                              "B": ["beijing", "hainan"]}})[0] ==
      "涉及省份[3]")
check("超过 3 省仍如实计数且列出全部", summary({"prov": "quanguo", "name": "全网(全国)",
                                "added_provs": {"A": ["beijing", "hebei", "hainan", "jilin"]}}) ==
      ("涉及省份[4]", ["北京", "河北", "海南", "吉林"]))

print("\n=== ⑥ 四站片段一致性与既有能力 ===")
def seg(p, a, b):
    s = rd(p)
    i = s.index(a)
    return s[i:s.index(b, i)]


for a, b in [("function histNatKey", "function histCs"),
             ("function secHtml", "var HIST_OPEN"),
             ("function provBlock", "function provBody"),
             ("function histCs", "function histBody")]:
    base = seg("index.html", a, b)
    for p in PAGES[1:]:
        check(p + " 片段一致 " + a[:24], base == seg(p, a, b))
for p in PAGES:
    s = rd(p)
    for tag in ["__TREND_V11", "__TREND_V12_FULL", "__TREND_V13_RANGE",
                "__TREND_V14_OPEN_TODAY", "__TREND_V15_SMOOTH", "__TREND_V17_NAT_OVERVIEW"]:
        check(p + " 保留 " + tag, tag in s)
    check(p + " 弹框层级修复保留", "#hmMask{z-index:98}" in s)
    check(p + " 阻尼绑定保留", "function trendAttachDamped" in s)
    check(p + " 分层动画保留", "@keyframes trendGrow" in s)

print("\n=== ⑦ 缓存版本 ===")
for p in ["sw.js", "gd/sw.js", "dx/sw.js", "lt/sw.js"]:
    m = re.search(r"var VERSION = 'v(\d+)';", rd(p))
    check(p + " 缓存版本不低于 v29", bool(m) and int(m.group(1)) >= 29,
          m.group(0) if m else "")

print("\n总计 %d 项，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项：" + "; ".join(FAIL[:20]))
    raise SystemExit(1)
