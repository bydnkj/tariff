# -*- coding: utf-8 -*-
"""V22 回归：四仓库并联线路 + 长效缓存映射 + 流式更新包加速。

覆盖：
  1. 生成端：parallel-sources.json 线路/站点/竞速/长效缓存配置，生成脚本自检；
  2. 前端静态：四站引入映射脚本、四站 SW cache-map 与长效缓存保护、
     line-router 竞速与原有降级链保留、工作流与守护链归类；
  3. Node 端到端：长效缓存映射事件/台账、镜像线路探测、白名单资源并联竞速
     （首胜 + abort 余者）、非白名单不产生额外流量、镜像全挂回落原链路。
"""
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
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


print("\n=== ① 并联线路清单与生成端 ===")
cfg = jd("parallel-sources.json")
check("清单版本 v22", cfg.get("v") == 22)
check("线路总数 3 主仓 + 8 镜像", len(cfg.get("lines") or []) == 11, len(cfg.get("lines") or []))
check("四站点映射齐全", set(cfg.get("sites") or {}) == {"mobile", "unicom", "telecom", "gb"})
mirrors = [x for x in cfg["lines"] if x.get("branch") == "mirror"]
check("八条镜像线路", len(mirrors) == 8)
check("镜像分支全部 @mirror", all("@mirror/" in x["base"] or "/mirror/" in x["base"] for x in mirrors))
repos = {x["repo"] for x in mirrors}
check("四个加速仓库齐全", repos == {"rdtscx/tariff-yidong", "rdtscx/tariff-liantong",
                                   "rdtscx/tariff-dianxin", "rdtscx/tariff-guangdian"}, repos)
for key, s in cfg["sites"].items():
    check(key + " 镜像线路两条", len(s["lines"]) == 2)
    check(key + " 数据前缀与线路 paths 一致",
          all(s["data_prefix"] in next(x for x in mirrors if x["id"] == lid)["paths"]
              for lid in s["lines"]))
    check(key + " manifest 路径正确", s["manifest"].endswith("data/updates/manifest.json"))
check("竞速白名单含更新包与首屏数据", any("\\.json\\.gz" in x for x in cfg["race"]["whitelist"])
      and any("latest" in x for x in cfg["race"]["whitelist"]))
check("竞速并发上限", 2 <= cfg["race"]["max"] <= 4)
check("长效缓存标记", cfg["cache"]["long_lived"] is True and cfg["cache"]["map_key"])
r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts/build_parallel_sources.py"), "--check"],
                   capture_output=True, text=True)
check("生成脚本 --check 通过", r.returncode == 0, (r.stdout + r.stderr)[-300:])
sync = rd("scripts/sync_parallel_mirrors.py")
check("镜像同步幂等", "amend" in sync and "force-with-lease" in sync)
check("镜像同步 Basic 凭据", "AUTHORIZATION: basic" in sync)
check("镜像同步仅当天包", 'fn.startswith("day-")' in sync)
check("镜像同步只读校验", "def remote_state(" in sync and "--check" in sync)

print("\n=== ② 前端静态与守护链 ===")
PAGES = ["index.html", "lt/index.html", "dx/index.html", "gd/index.html"]
SWS = ["sw.js", "lt/sw.js", "dx/sw.js", "gd/sw.js"]
for p in PAGES:
    s = rd(p)
    check(p + " 引入长效缓存映射脚本", "parallel-sites.js" in s)
    check(p + " 仍在 line-router 之后", s.index("line-router.js") < s.index("parallel-sites.js"))
for p in SWS:
    s = rd(p)
    check(p + " 支持 cache-map", "data.type === 'cache-map'" in s)
    check(p + " 长效缓存上限放宽", "var MAX_ENTRIES = 6000;" in s)
    check(p + " 淘汰保护 data 条目", "var isData = function" in s)
    check(p + " 预缓存映射脚本", "parallel-sites.js" in s)
check("主站清单网络优先", "(framework|site-bundle|version-days|parallel-sources)" in rd("sw.js"))
lr = rd("line-router.js")
check("竞速实现", all(x in lr for x in ["function raceFetch(", "function matchMirrors(",
                                        "function raceable(", "tariff-parallel-race"]))
check("镜像清单加载", "function loadMirrors()" in lr and "tariff-mirrors-ready" in lr)
check("原顺序降级保留", "function sequential(" in lr and "__TARIFF_LINES_READY__" in lr)
check("竞速失败回落降级", "return resp || sequential(u, rel, init);" in lr)
ps = rd("parallel-sites.js")
check("映射只读 SW 缓存", "cache-map" in ps and "function buildMap(" in ps)
check("映射长效台账", "tariffParallelMap.v1:" in ps and "long_lived: true" in ps)
check("映射事件", "tariff-cache-map" in ps)
check("包完成后刷新映射", "tariff-pack-complete" in ps)
check("映射不接管 fetch", "window.fetch =" not in ps)
wf = rd(".github/workflows/parallel-mirror-sync.yml")
check("镜像工作流定时", 'cron: "*/30 * * * *"' in wf)
check("镜像工作流跨仓令牌", "TARIFF_CROSS_TOKEN" in wf)
check("镜像工作流生成/同步/校验", all(x in wf for x in
      ["build_parallel_sources.py", "sync_parallel_mirrors.py --apply",
       "sync_parallel_mirrors.py --check"]))
check("调度归类含镜像工作流", '"parallel-mirror-sync.yml"' in rd("scripts/check_schedule.py"))
check("守护链保活镜像工作流", '"parallel-mirror-sync.yml"' in rd("scripts/auto_recover.py")
      and "parallel-mirror-sync.yml" in rd(".github/workflows/build-watchdog.yml"))

print("\n=== ③ Node 端到端 ===")
RUNNER = r'''
const fs = require('fs'), vm = require('vm');
const [psFile, lrFile, cfgFile] = process.argv.slice(2);
const cfg = JSON.parse(fs.readFileSync(cfgFile, 'utf8'));
const R = { events: [], fetches: [], aborts: [], mirrorFail: false, delay: {} };
function Resp(o) {
  return { ok: o.ok !== false, status: o.status || 200,
    headers: { get: () => '' }, body: { cancel() {} },
    json: () => Promise.resolve(o.json), text: () => Promise.resolve(o.text || '{}') };
}
function fakeFetch(input, init) {
  const url = typeof input === 'string' ? input : input.url;
  const opt = init || {};
  R.fetches.push(url);
  let d = 8;
  Object.keys(R.delay).forEach(k => { if (url.indexOf(k) >= 0) d = R.delay[k]; });
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => {
      if (url.indexOf('parallel-sources.json') >= 0) return resolve(Resp({ json: cfg }));
      if (url.indexOf('_probe=') >= 0) {
        if (R.mirrorFail && (url.indexOf('@mirror') >= 0 || url.indexOf('/mirror/') >= 0))
          return reject(new Error('mirror down'));
        return resolve(Resp({ text: '{}' }));
      }
      if (R.mirrorFail && (url.indexOf('@mirror') >= 0 || url.indexOf('/mirror/') >= 0))
        return reject(new Error('mirror down'));
      return resolve(Resp({ text: '{"ok":1}' }));
    }, d);
    if (opt.signal) opt.signal.addEventListener('abort', () => {
      clearTimeout(t); R.aborts.push(url); reject(new Error('aborted'));
    });
  });
}
function MessageChannel() {
  const p1 = { onmessage: null };
  const p2 = { postMessage: d => setTimeout(() => { if (p1.onmessage) p1.onmessage({ data: d }); }, 0) };
  this.port1 = p1; this.port2 = p2;
}
const store = {};
const localStorage = { getItem: k => (k in store ? store[k] : null),
                       setItem: (k, v) => { store[k] = String(v); } };
const location = { origin: 'https://rdtscx.github.io', pathname: '/tariff/',
                   href: 'https://rdtscx.github.io/tariff/' };
const win = new EventTarget();
win.fetch = fakeFetch; win.location = location;
const document = new EventTarget(); document.hidden = false;
const swWorker = { postMessage: (msg, ports) => {
  if (msg.type === 'cache-map') ports[0].postMessage({ ok: true, urls: [
    'https://rdtscx.github.io/tariff/data/latest.json',
    'https://rdtscx.github.io/tariff/data/history.json',
    'https://rdtscx.github.io/tariff/data/updates/.pack-state/_tariff_day-20261223__abc123.json',
    'https://rdtscx.github.io/tariff/data/updates/day-20261223.json.gz',
    'https://rdtscx.github.io/tariff/index.html'
  ], count: 5 });
} };
const ctx = {
  window: win, self: win, location, document, localStorage, fetch: fakeFetch,
  navigator: { serviceWorker: { ready: Promise.resolve({ active: swWorker }) } },
  MessageChannel, CustomEvent, Event, EventTarget, URL, AbortController, AbortSignal,
  setTimeout, clearTimeout, console
};
['tariff-cache-map', 'tariff-parallel-ready', 'tariff-mirrors-ready',
 'tariff-lines-ready', 'tariff-parallel-race'].forEach(t =>
  win.addEventListener(t, e => R.events.push({ type: t, detail: e.detail })));
const wait = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  vm.runInNewContext(fs.readFileSync(psFile, 'utf8'), ctx, { filename: 'parallel-sites.js' });
  await wait(120);
  const P = win.__TARIFF_PARALLEL__;
  vm.runInNewContext(fs.readFileSync(lrFile, 'utf8'), ctx, { filename: 'line-router.js' });
  await wait(200);
  const L = win.__TARIFF_LINES__;
  // 竞速：github 慢、jsdelivr 镜像快
  R.delay = { 'rdtscx.github.io': 250, '@mirror': 5, '/mirror/': 30 };
  const before = R.fetches.length;
  const resp = await win.fetch('https://rdtscx.github.io/tariff/data/updates/day-20261223.json.gz');
  const raceFetches = R.fetches.length - before;
  const raceBest = L ? L.parallelBest : '';   /* 首轮竞速胜出线路；后续回落会清空 */
  // 非白名单：不产生竞速
  const before2 = R.fetches.length;
  await win.fetch('https://rdtscx.github.io/tariff/data/beijing.json');
  const plainFetches = R.fetches.length - before2;
  // 镜像全挂：竞速失败回落顺序降级
  R.mirrorFail = true;
  const before3 = R.fetches.length;
  let fallbackOk = false;
  try { const r2 = await win.fetch('https://rdtscx.github.io/tariff/data/latest.json');
        fallbackOk = !!(r2 && r2.ok); } catch (e) {}
  const fallbackFetches = R.fetches.length - before3;
  console.log(JSON.stringify({
    map: P && P.map, sourcesReady: !!(P && P.ready), ledger: store,
    events: R.events.map(x => x.type), mirrorReady: !!(L && L.mirrorReady),
    mirrorCount: L ? Object.keys(L.mirrors).length : 0,
    mirrorBest: L ? L.mirrorBest : '', probes: L ? L.probes : {},
    races: L ? L.races : 0, raceWins: L ? L.raceWins : 0,
    parallelBest: raceBest, raceOk: !!(resp && resp.ok),
    raceFetches, plainFetches, aborts: R.aborts.length,
    fallbackOk, fallbackFetches
  }));
})().catch(e => { console.log(JSON.stringify({ error: String(e) })); });
'''
with tempfile.TemporaryDirectory() as td:
    runner = os.path.join(td, "r.js")
    open(runner, "w", encoding="utf-8").write(RUNNER)
    r = subprocess.run(["node", runner, os.path.join(ROOT, "parallel-sites.js"),
                        os.path.join(ROOT, "line-router.js"),
                        os.path.join(ROOT, "parallel-sources.json")],
                       capture_output=True, text=True, timeout=120)
    check("Node runner 执行", r.returncode == 0 and '"error"' not in r.stdout,
          (r.stdout + r.stderr)[:400])
    if r.returncode == 0 and '"error"' not in r.stdout:
        o = json.loads(r.stdout)
        check("长效缓存映射事件", "tariff-cache-map" in o["events"], o["events"])
        check("长效缓存台账落盘", any("tariffParallelMap.v1:" in k for k in o["ledger"]))
        m = o["map"] or {}
        check("映射只含 data JSON 条目", m.get("count") == 2, m.get("count"))
        check("映射含 pack-state 长效标记", len(m.get("packs") or {}) == 1, m.get("packs"))
        check("映射标记长效", m.get("long_lived") is True)
        check("并联清单加载完成", o["sourcesReady"] is True)
        check("镜像线路就绪", o["mirrorReady"] is True)
        check("八条镜像线路注入", o["mirrorCount"] == 8, o["mirrorCount"])
        check("镜像并发探测完成", "tariff-mirrors-ready" in o["events"], o["events"])
        check("探测择优产生镜像首选", bool(o["mirrorBest"]), o["mirrorBest"])
        check("白名单触发竞速", o["races"] >= 1 and o["raceWins"] >= 1, o)
        check("竞速并发请求 >1", o["raceFetches"] > 1, o["raceFetches"])
        check("竞速取到可用响应", o["raceOk"] is True)
        check("竞速取消落后者", o["aborts"] >= 1, o["aborts"])
        check("竞速胜出线路被记录", bool(o["parallelBest"]), o["parallelBest"])
        check("派发竞速事件", "tariff-parallel-race" in o["events"], o["events"])
        check("非白名单零额外流量", o["plainFetches"] == 1, o["plainFetches"])
        check("镜像全挂回落成功", o["fallbackOk"] is True)
        check("回落走顺序降级", o["fallbackFetches"] >= 1, o["fallbackFetches"])

print("\n总计 %d 项，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项：" + "; ".join(FAIL[:20]))
    raise SystemExit(1)
