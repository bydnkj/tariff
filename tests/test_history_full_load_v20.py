# -*- coding: utf-8 -*-
"""__V20_FULL_LOAD 回归：变化历史业务全量加载 + 修改字段补全完整信息。

覆盖：
  1. 全量详情包产物：四站 hist_full.json 的 det / cur 与真实抓取数据一致；
  2. 前端静态：四站取消分片按需、省份快照按需、加载态文案，mod 分支补全完整内容；
  3. 主站跨站全量加载：cuDetBlock / openDetail / 启动即加载；
  4. Node 端到端：真实全量包并入内存后零网络请求、mod 详情展示完整字段；
  5. 生成端与 CI 接入、缓存版本、既有能力不回退。
"""
import glob
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "pipelines"))
from build_history_full import SITES, hist_names, collect_det, collect_cur  # noqa: E402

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


def jd(p):
    return json.load(open(os.path.join(ROOT, p), encoding="utf-8"))


def fn(s, start):
    i = s.index(start)
    j = s.index("\n}\n", i) + 3
    return s[i:j]


print("\n=== ① 全量详情包产物 ===")
for d, (site, tz) in SITES.items():
    p = d + "data/hist_full.json"
    check(site + " hist_full.json 存在", os.path.isfile(os.path.join(ROOT, p)))
    if not os.path.isfile(os.path.join(ROOT, p)):
        continue
    full = jd(p)
    check(site + " 版本号 v20", full.get("v") == 20, full.get("v"))
    check(site + " 站点标识正确", full.get("site") == site, full.get("site"))
    det, cur = full.get("det") or {}, full.get("cur") or {}
    hist = jd(d + "data/history.json")
    ts = {str(r.get("ts")) for r in hist}
    names = hist_names(hist)
    check(site + " det 键均为真实 ts", set(det) <= ts, list(set(det) - ts)[:3])
    check(site + " cur 键均为历史业务名", set(cur) <= names, list(set(cur) - names)[:3])
    check(site + " cur 值均为非空完整字段",
          all(isinstance(v, dict) and v for v in cur.values()),
          [k for k, v in cur.items() if not isinstance(v, dict) or not v][:3])
    # 与生成端纯函数复算一致（保证数据来自真实抓取产物，未编造）
    data_dir = os.path.join(ROOT, d, "data")
    exp_det = collect_det(data_dir, hist, tz)
    check(site + " det 与全部分片一致", det == exp_det,
          (len(det), len(exp_det)))
    exp_cur = collect_cur(data_dir, names, det)
    check(site + " cur 与真实在架/快照一致", cur == exp_cur,
          (len(cur), len(exp_cur)))
    cov = 100.0 * len(cur) / max(1, len(names))
    check(site + " 当前完整信息覆盖率 >= 70%", cov >= 70, round(cov, 2))
    # det 里必须带字段快照/修改前后等全量载荷
    keys = set()
    for blk in det.values():
        for b in (blk or {}).values():
            if isinstance(b, dict):
                keys.update(k for k in b if k.endswith(("_details", "_before", "_after")))
    check(site + " det 含字段快照与修改前后载荷", bool(keys), sorted(keys)[:6])

print("\n=== ② 四站前端静态断言 ===")
for p in PAGES:
    s = rd(p)
    check(p + " V20 标记", "__V20_FULL_LOAD" in s)
    check(p + " 全量包入口", "function loadHistFull(){" in s and "function applyHistFull(){" in s)
    check(p + " 当前完整信息函数", "function histCurrentFull(name, c, af){" in s)
    check(p + " 摘要与全量包一并加载", "Promise.all([" in s and "loadHistFull()" in s
          and "applyHistFull();          /* 全量详情并入内存" in s)
    check(p + " 部分更新后重新并入全量",
          "applyHistFull();          /* __V20_FULL_LOAD：部分更新后全量详情仍在内存 */" in s)
    check(p + " 启动即发起全量加载（不等待交互）",
          "/* 启动即发起全量加载，不等待任何交互 / 标签页切换 */" in s
          and "try{ loadHistFull(); }catch(e){}" in s)
    ld = fn(s, "function loadHistDetail(hi, cb){")
    check(p + " loadHistDetail 无分片请求",
          "histDetUrl(" not in ld and "__j(" not in ld and "fetch(" not in ld, ld[:200])
    check(p + " loadHistDetail 只等全量包",
          "HIST_FULL_P.then(done)" in ld and "loadHistFull().then(done)" in ld)
    ps = fn(s, "function provSnap(prov, cb){")
    check(p + " provSnap 无网络请求",
          "__j(" not in ps and "fetch(" not in ps and "cb(HIST_CUR || {})" in ps, ps[:200])
    oh = fn(s, "function openHistDetail(hi, ci, type, bi){")
    check(p + " 详情弹窗无加载态文案",
          "正在加载该轮变更详情" not in oh and "加载详情…" not in oh
          and "正在读取 " not in oh, oh[:200])
    check(p + " mod 分支展示当前全量",
          "var full = histCurrentFull(name, c, af);" in oh
          and "histSnapRows(full)" in oh and "完整内容（当前全量）" in oh)
    check(p + " 差异空态引导到完整内容",
          "histEmptyBox(\"本次未检测出字段级差异，完整内容见下方\")" in s)
    check(p + " V11–V19 能力保留", all(t in s for t in
          ["__TREND_V11", "__TREND_V12_FULL", "__TREND_V13_RANGE",
           "__TREND_V14_OPEN_TODAY", "__TREND_V15_SMOOTH",
           "__TREND_V16_NATIONAL", "__TREND_V17_NAT_OVERVIEW",
           "__V19_HIST_DEDUP", "涉及省份"]))

print("\n=== ③ 主站跨站全量加载 ===")
s = rd("index.html")
check("主站跨站块存在", "var CU_FULL = {}, CU_FULL_P = null;" in s
      and "function loadCrossFull(){" in s and "function cuFullBlock(op, ts, prov){" in s)
check("启动即发起跨站全量加载",
      "try{ loadCrossFull(); }catch(e){}   /* __V20_FULL_LOAD：四站全量详情启动即加载 */" in s)
cd = fn(s, "function cuDetBlock(op, ts, prov, cb){")
check("cuDetBlock 无网络请求", "__j(" not in cd and "fetch(" not in cd
      and "cuFullBlock(op, ts, prov)" in cd, cd[:200])
od = fn(s, "function openDetail(idx, scope){")
check("全国资费详情无按需 qd 拉片",
      "正在加载详情…</div>" not in od and "__j(DATA_BASE + \"qd/" not in od
      and "HIST_CUR[it.name]" in od, od[:250])
check("抓取状态与最新检测卡片无加载态",
      s.count("正在加载该轮变更详情…") == 0 and s.count('textContent = "加载详情…"') == 0)

print("\n=== ④ Node 端到端（真实全量包并入内存） ===")
RUNNER = r'''
const fs = require('fs'), vm = require('vm');
const [page, histPath, fullPath] = process.argv.slice(2);
const s = fs.readFileSync(page, 'utf8');
const a = s.indexOf('/* ══════════ __V20_FULL_LOAD：变化历史全量加载');
const b = s.indexOf('function histDetUrl(h){', a);
if (a < 0 || b < 0) throw new Error('未找到 __V20_FULL_LOAD 块');
let code = s.slice(a, b).replace('try{ loadHistFull(); }catch(e){}', '');
// runner 直接注入全量包，剥离启动自动发起的那一次请求以专注验证「零按需加载」
// 追加全量改造后的两个取数函数（定义在 histDetUrl 之后）
function grab(tag){ const i = s.indexOf(tag); const j = s.indexOf('\n}\n', i) + 3; return s.slice(i, j); }
code += grab('function loadHistDetail(hi, cb){') + grab('function provSnap(prov, cb){');
const hist = JSON.parse(fs.readFileSync(histPath, 'utf8'));
const full = JSON.parse(fs.readFileSync(fullPath, 'utf8'));
let net = 0;
const ctx = {
  console, String, Object, Array, Math, JSON, Date, Promise,
  D: { history: [], items: [] },
  DATA_BASE: './data/',
  HIST_DET: {},
  __j: function(u){ net++; return Promise.resolve(null); }
};
vm.createContext(ctx);
vm.runInContext(code, ctx);
// 模拟 __normHist 的降序结构（本测试只验证全量合并与详情取用）
ctx.D.history = hist.map(function(r){
  const rec = { ts: r.ts, changes: [] };
  Object.keys(r).forEach(function(k){
    if (k === 'ts' || k === 'recovered' || typeof r[k] !== 'object' || !r[k]) return;
    const c = { prov: k, name: k };
    Object.keys(r[k]).forEach(function(x){ c[x] = r[k][x]; });
    rec.changes.push(c);
  });
  return rec;
});
ctx.HIST_FULL = full.det; ctx.HIST_CUR = full.cur;
ctx.applyHistFull();
const res = {
  net: net,
  records: ctx.D.history.length,
  detAll: ctx.D.history.every(function(h){ return ctx.HIST_DET[h.ts] === true; }),
  detKeys: Object.keys(full.det).length,
  curKeys: Object.keys(full.cur).length
};
// 所有字段修改类业务都能取到完整信息（cur 覆盖的那部分必须全部命中）
let modTotal = 0, modFull = 0;
ctx.D.history.forEach(function(h){ (h.changes||[]).forEach(function(c){
  (c.modified_names||[]).forEach(function(n){
    modTotal++;
    const f = ctx.histCurrentFull(n, c, (c.modified_after||{})[n] || null);
    if (Object.keys(f).length) modFull++;
  });
}); });
res.modTotal = modTotal; res.modFull = modFull;
// 载荷确实并入 changes
let payload = 0;
ctx.D.history.forEach(function(h){ (h.changes||[]).forEach(function(c){
  ['added_details','removed_details','modified_details','restored_details',
   'modified_before','modified_after'].forEach(function(k){ if(c[k]) payload++; });
}); });
res.payload = payload;
// loadHistDetail / provSnap 不再发网络请求
let cb = 0;
ctx.loadHistDetail(0, function(){ cb++; });
ctx.provSnap('beijing', function(){});
res.cb = cb; res.netAfter = net;
process.stdout.write(JSON.stringify(res));
'''
with tempfile.TemporaryDirectory() as td:
    runner = os.path.join(td, "r.js")
    open(runner, "w", encoding="utf-8").write(RUNNER)
    for d, (site, tz) in SITES.items():
        r = subprocess.run(["node", runner, os.path.join(ROOT, "index.html"),
                            os.path.join(ROOT, d + "data/history.json"),
                            os.path.join(ROOT, d + "data/hist_full.json")],
                           capture_output=True, text=True, timeout=180)
        check(site + " Node 执行全量加载函数", r.returncode == 0, r.stderr[:300])
        if r.returncode != 0:
            continue
        o = json.loads(r.stdout)
        check(site + " 启动零网络请求", o["net"] == 0 and o["netAfter"] == 0, o)
        check(site + " HIST_DET 全量置位", o["detAll"] is True, o)
        check(site + " 载荷并入 changes", o["payload"] > 0, o)
        check(site + " loadHistDetail 同步回调", o["cb"] == 1, o)
        check(site + " 修改类业务完整信息覆盖",
              o["modTotal"] == 0 or o["modFull"] >= o["modTotal"] * 0.7, o)

print("\n=== ⑤ 生成端 / CI / 缓存版本 ===")
bs = rd("scripts/build_history_full.py")
check("生成脚本含 det/cur 两条链路",
      "def collect_det(" in bs and "def collect_cur(" in bs and "--check" in bs)
check("生成脚本复用真实解包", "from site_compact import unpack_obj, unpack_shard" in bs)
wf = rd(".github/workflows/history-pack-sync.yml")
check("CI 生成全量包（主流程 + 重试）", wf.count("python3 scripts/build_history_full.py\n") == 2)
check("CI 自检全量包", "python3 scripts/build_history_full.py --check" in wf)
check("CI 提交含四站 hist_full.json", wf.count("data/hist_full.json") >= 2
      and all(x in wf for x in ["lt/data/hist_full.json", "dx/data/hist_full.json",
                                "gd/data/hist_full.json"]))
check("CI 白名单放行 hist_full.json", wf.count("hist_full\\.json") >= 2)
r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts/build_history_full.py"), "--check"],
                   capture_output=True, text=True)
check("全量包 --check 幂等通过", r.returncode == 0, (r.stdout + r.stderr)[-300:])
for p in ["sw.js", "gd/sw.js", "dx/sw.js", "lt/sw.js"]:
    m = re.search(r"var VERSION = 'v(\d+)';", rd(p))
    check(p + " 缓存版本不低于 v32", bool(m) and int(m.group(1)) >= 32,
          m.group(0) if m else "")

print("\n总计 %d 项，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项：" + "; ".join(FAIL[:20]))
    raise SystemExit(1)
