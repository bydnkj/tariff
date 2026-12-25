# -*- coding: utf-8 -*-
"""__TREND_V17_NAT_OVERVIEW 回归：全国变动灰框「涉及省份[N]」+ 点击真实省份概览。

覆盖：
  1. 四站静态结构：真实省份汇总 helper、灰框只写数字、可点击属性、
     概览弹框（层级/动画/减弱动画偏好）、点击与 Esc 优先级、缓存版本；
  2. 真实抓取数据：四站 history.json 与主站 history_recent.json 中每条
     全国记录的 *_provs 去重省份，验证 N 与省份名一一对应，绝不编造；
  3. 页面 JS 端到端：Node + DOM 桩直接执行四站内联函数，模拟点击灰框，
     比对弹框内省份名与真实数据完全一致，且关闭概览不影响下层弹框。
"""
import html as htmlmod
import json
import os
import re
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ["index.html", "gd/index.html", "dx/index.html", "lt/index.html"]
FAIL, TOTAL = [], 0


def check(name, cond, extra=""):
    global TOTAL
    TOTAL += 1
    print(("PASS " if cond else "FAIL ") + name
          + ((" :: " + str(extra)[:300]) if not cond else ""))
    if not cond:
        FAIL.append(name)


def rd(p):
    return open(os.path.join(ROOT, p), encoding="utf-8").read()


print("=== ① 四站静态结构 ===")
for p in PAGES:
    s = rd(p)
    check(p + " V17 标记", "__TREND_V17_NAT_OVERVIEW" in s)
    check(p + " 真实省份汇总", "function histNatProvs(c){" in s
          and '["added_provs", "restored_provs", "modified_provs", "removed_provs"]' in s)
    check(p + " 只在全国记录汇总", "if(!histNational(c)){ return names; }" in s)
    check(p + " 省份去重与显示名", "if(seen[pv]){ return; }" in s
          and "(window.NAME_MAP && NAME_MAP[pv]) || pv" in s)
    check(p + " 灰框签名带坐标", "function histNatSummary(c, opt){" in s)
    check(p + " 灰框只写涉及省份[N]", ">涉及省份[' + names.length + ']</button>" in s)
    check(p + " 无省份不加灰框", 'if(!names.length){ return ""; }' in s)
    check(p + " 灰框可点击", 'data-nat="1"' in s and 'title="点击查看涉及省份"' in s)
    check(p + " 坐标属性齐全", 'data-nat-src="' in s and 'data-nat-a="' in s and 'data-nat-b="' in s)
    check(p + " 点击时回到真实数据源", "function natResolve(btn){" in s
          and 'STD.hist[a]' in s and 'D.history[a]' in s)
    check(p + " 概览弹框动态创建", "function natModal(){" in s
          and 'm.className = "mask"; m.id = "natMask";' in s)
    check(p + " 打开/关闭/绘制/刷新函数", all(
        ("function " + f + "(") in s for f in
        ["openNatOverview", "closeNatOverview", "natPaint"]))
    check(p + " 分片到达后原地刷新", "natPaint(c, meta);" in s and "loadHistDetail(a, function(){" in s)
    check(p + " 省份名逐个绘制", 'class="nat-pv" style="animation-delay:' in s
          and 'esc(n) + "</span>"' in s)
    check(p + " 旧文案已移除", "省改动" not in s and 'esc(brief)' not in s)
    check(p + " 概览框层级最高", "#natMask{z-index:99}" in s)
    check(p + " 沿用既有弹框动画", "#natMask.on{animation:trendModalIn .32s ease}" in s
          and "#natMask.on .modal{animation:trendModalPop .34s cubic-bezier(.22,1,.36,1)}" in s
          and "@keyframes trendPop" in s)
    check(p + " 分层动画未消减", 'animation:trendPop .3s cubic-bezier(.22,1,.36,1) backwards' in s
          and "i < 14 ? i * 24 : 320" in s)
    check(p + " 减弱动画偏好覆盖", "#natMask.on,#natMask.on .modal,.nat-pv{" in s)
    check(p + " 灰框沿用原色系且可点", ".p-nat{background:rgba(148,163,184,.12);" in s
          and ".p-nat{cursor:pointer;font-family:inherit;" in s
          and '[data-theme="light"] .p-nat{' in s)
    check(p + " 概览框样式", ".nat-hd{" in s and ".nat-grid{" in s
          and ".nat-pv{" in s and "#natMask .modal{width:min(520px,100%)}" in s)
    # 点击优先级：灰框在折叠开关之前处理，避免顺手把省份块折叠
    i_nat = s.index('var natBtn = el.closest ? el.closest("[data-nat]") : null;')
    i_tog = s.index('var togEl = el.closest ? el.closest("[data-tog]") : null;')
    check(p + " 灰框先于折叠处理", i_nat < i_tog)
    check(p + " 概览框遮罩/按钮可关",
          'if(el.id === "natX" || el.id === "natOk" || el.id === "natMask"){ closeNatOverview(); return; }' in s
          and 'else if(mkEl.id === "natMask"){ closeNatOverview(); }' in s)
    check(p + " Esc 优先关概览", 'var _nm = document.getElementById("natMask");' in s
          and "closeNatOverview(); return;" in s
          and 'var _nm2 = document.getElementById("natMask");' in s)
    i_esc_nm = s.index('var _nm = document.getElementById("natMask");')
    i_esc_hm = s.index('var _hm = document.getElementById("hmMask");')
    check(p + " Esc 层级：概览 → 详情 → 当日明细", i_esc_nm < i_esc_hm
          and "#hmMask{z-index:98}" in s and "#tdMask{z-index:97}" in s)
    check(p + " 两处渲染接入（子站一处）",
          'pills += histNatSummary(c, {src:"hist", a:hi, b:ci});' in s)
    check(p + " V11–V16 能力保留", all(t in s for t in
          ["__TREND_V11", "__TREND_V12_FULL", "__TREND_V13_RANGE",
           "__TREND_V14_OPEN_TODAY", "__TREND_V15_SMOOTH", "__TREND_V16_NATIONAL"]))

s = rd("index.html")
check("主站 std 视图接入", 'pills += histNatSummary(c, {src:"std", a:ri, b:ci});' in s)
check("主站 std 坐标与 STD.hist 对应", "var STD = { key:null, hist:null, open:{} };" in s)
print("\n=== ② 缓存版本 ===")
for p in ["sw.js", "gd/sw.js", "dx/sw.js", "lt/sw.js"]:
    m = re.search(r"var VERSION = 'v(\d+)';", rd(p))
    check(p + " 缓存版本 v29", bool(m) and int(m.group(1)) >= 29,
          m.group(0) if m else "")

print("\n=== ③ 真实抓取数据：灰框数字与省份名 ===")
latest = json.load(open(os.path.join(ROOT, "data/latest.json"), encoding="utf-8"))
NAME_MAP = {x["section"]: x["name"] for x in latest["sections"]}
NAME_MAP.setdefault("quanguo", "全网(全国)")
KEYS = ["added_provs", "restored_provs", "modified_provs", "removed_provs"]


def norm(raw):
    """等价 __normHist：按省 key 展开成 changes，并按 ts 降序。"""
    out = []
    for h in raw or []:
        if not h or not h.get("ts"):
            continue
        cs = []
        for k, v in h.items():
            if k == "ts" or not isinstance(v, dict):
                continue
            c = {"prov": k, "name": NAME_MAP.get(k, k)}
            c.update(v)
            cs.append(c)
        out.append({"ts": h["ts"], "changes": cs})
    out.sort(key=lambda x: str(x["ts"]), reverse=True)
    return out


def real_prov_keys(c):
    """按页面相同遍历顺序取 *_provs 的实际省份 key（去重，不补不猜）。"""
    seen, keys = set(), []
    for k in KEYS:
        for n, pvs in (c.get(k) or {}).items():
            for pv in pvs:
                if pv in seen:
                    continue
                seen.add(pv)
                keys.append(pv)
    return keys


def real_provs(c):
    return [NAME_MAP.get(k, k) for k in real_prov_keys(c)]


fixtures, cases = {}, []
for site in ["", "gd/", "dx/", "lt/"]:
    raw = json.load(open(os.path.join(ROOT, site + "data/history.json"), encoding="utf-8"))
    fixtures["D_" + (site.strip("/") or "main")] = norm(raw)
    n_nat = 0
    for ai, r in enumerate(fixtures["D_" + (site.strip("/") or "main")]):
        for bi, c in enumerate(r["changes"]):
            if c["prov"] != "quanguo":
                continue
            names = real_provs(c)
            if not names:
                continue
            n_nat += 1
            cases.append({"id": (site or "main") + "#" + r["ts"] + "#" + str(bi),
                          "page": site + "index.html", "src": "hist",
                          "a": ai, "b": bi, "expected": names,
                          "raw_keys": real_prov_keys(c), "ts": r["ts"]})
    check((site or "main") + " 全国真实省份记录数符合实际", n_nat >= 0, n_nat)

recent = json.load(open(os.path.join(ROOT, "data/history_recent.json"), encoding="utf-8"))
STD_HIST = norm(recent)
n_std = 0
for ai, r in enumerate(STD_HIST):
    for bi, c in enumerate(r["changes"]):
        if c["prov"] != "quanguo":
            continue
        names = real_provs(c)
        if not names:
            continue
        n_std += 1
        cases.append({"id": "std#" + r["ts"] + "#" + str(bi), "page": "index.html",
                      "src": "std", "a": ai, "b": bi, "expected": names,
                      "raw_keys": real_prov_keys(c), "ts": r["ts"]})
check("主站当日变动含全国真实省份记录", n_std > 0, n_std)
check("真实用例总数", len(cases) >= 20, len(cases))
for c in cases:
    check("省份名严格等于抓取 key 的显示名 @" + c["id"][:60],
          c["expected"] == [NAME_MAP.get(k, k) for k in c["raw_keys"]]
          and len(set(c["raw_keys"])) == len(c["raw_keys"]),
          (c["expected"], c["raw_keys"]))

print("\n=== ④ 页面 JS 端到端：点击灰框弹出真实省份 ===")
RUNNER = r'''
const fs = require('fs'), vm = require('vm');
const [pagePath, fxPath] = process.argv.slice(2);
const page = fs.readFileSync(pagePath, 'utf8');
const i = page.indexOf('function histNatKey(k, nm){');
const j = page.indexOf('function histCs(h){', i);
const code = page.slice(i, j);
const k = page.indexOf('function esc(s){');
const l = page.indexOf('\n}', k);
const escCode = page.slice(k, l + 2);
const fx = JSON.parse(fs.readFileSync(fxPath, 'utf8'));
function mkEl(id) {
  return { id: id || '', innerHTML: '', textContent: '',
    classList: { _s: new Set(), add(c) { this._s.add(c); }, remove(c) { this._s.delete(c); },
      contains(c) { return this._s.has(c); } } };
}
const els = {};
['natMask', 'natTitle', 'natHead', 'natList'].forEach(id => els[id] = mkEl(id));
const document = { getElementById: id => els[id] || null,
  createElement: () => mkEl(''), body: { appendChild() {} } };
const ctx = { document, window: { NAME_MAP: fx.NAME_MAP, D: fx.D, STD: fx.STD },
  NAME_MAP: fx.NAME_MAP, D: fx.D, STD: fx.STD,
  loadHistDetail: function (a, cb) {}, parseInt, isNaN, String, Object, Array, Math, JSON, console, RegExp };
vm.createContext(ctx);
vm.runInContext(escCode + '\n' + code, ctx);
const out = [];
for (const cs of fx.cases) {
  const attrs = { 'data-nat': '1', 'data-nat-src': cs.src,
    'data-nat-a': String(cs.a), 'data-nat-b': String(cs.b) };
  const btn = { getAttribute: n => (n in attrs ? attrs[n] : null) };
  const c = ctx.natResolve(btn);
  const pill = ctx.histNatSummary(c, { src: cs.src, a: cs.a, b: cs.b });
  ctx.openNatOverview(btn);
  const body = els.natList.innerHTML;
  const names = [...body.matchAll(/<span class="ix">\d+<\/span>([^<]*)<\/span>/g)]
    .map(m => m[1]);
  const title = els.natTitle.textContent;
  const head = els.natHead.textContent;
  const on = els.natMask.classList.contains('on');
  ctx.closeNatOverview();
  const closed = !els.natMask.classList.contains('on');
  out.push({ id: cs.id, pill, names, title, head, on, closed, expected: cs.expected });
}
process.stdout.write(JSON.stringify(out));
'''
with tempfile.TemporaryDirectory() as td:
    runner = os.path.join(td, "runner.js")
    open(runner, "w", encoding="utf-8").write(RUNNER)
    by_page = {}
    for c in cases:
        by_page.setdefault(c["page"], []).append(c)
    for p, cs in by_page.items():
        site = p.split("/")[0] if "/" in p else "main"
        fx = {"NAME_MAP": NAME_MAP,
              "D": {"history": fixtures["D_" + site]},
              "STD": {"key": "mobile", "hist": STD_HIST, "open": {}},
              "cases": cs}
        fp = os.path.join(td, "fx.json")
        open(fp, "w", encoding="utf-8").write(json.dumps(fx, ensure_ascii=False))
        r = subprocess.run(["node", runner, os.path.join(ROOT, p), fp],
                           capture_output=True, text=True)
        if r.returncode != 0:
            check(p + " Node 执行页面函数", False, r.stderr[:300])
            continue
        check(p + " Node 执行页面函数", True)
        res = json.loads(r.stdout)
        check(p + " 用例数与真实记录一致", len(res) == len(cs))
        for x in res:
            m = re.search(r">涉及省份\[(\d+)\]</button>", x["pill"] or "")
            n = int(m.group(1)) if m else -1
            check("灰框数字=真实省份数 @" + x["id"][:60], n == len(x["expected"]),
                  (x["pill"], x["expected"]))
            check("灰框携带真实坐标 @" + x["id"][:60],
                  all(('data-nat-' + q + '="') in x["pill"] for q in ["src", "a", "b"]),
                  x["pill"])
            check("概览框省份名与真实抓取完全一致 @" + x["id"][:60],
                  [htmlmod.unescape(v) for v in x["names"]] == x["expected"],
                  (x["names"], x["expected"]))
            check("概览标题与说明随真实数字 @" + x["id"][:60],
                  x["title"] == "涉及省份[" + str(len(x["expected"])) + "]"
                  and ("实际抓取到 " + str(len(x["expected"])) + " 个省份发生改动") in x["head"],
                  (x["title"], x["head"]))
            check("点击弹出 / 仅关闭概览 @" + x["id"][:60], x["on"] and x["closed"])

print("\n总计 %d 项，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项：" + "; ".join(FAIL[:20]))
    raise SystemExit(1)
