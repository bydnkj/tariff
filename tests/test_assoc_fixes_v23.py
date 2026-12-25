# -*- coding: utf-8 -*-
"""V23 回归：抓取状态日期错位 / 柱状图滑动误触 / 四仓库关联链路。

覆盖：
  1. 日期错位：fetch-status.yml 归一化 UTC 口径、前端消费 utc/show、
     旧数据兜底也不对北京时间二次 +8，Node 端到端验证四站显示与「x 小时前」一致；
  2. 滑动误触：四站注入手势抑制，Node 端到端验证静止轻点放行、
     拖动 / 惯性 / 兜底捕获均吞掉 click，且不动任何动画代码；
  3. 关联链路：清单与镜像 files 台账同源、同步器整体指纹幂等、
     line-router 只对「白名单 ∩ 台账」竞速、镜像纳入降级链、
     抓取收尾 / 汇聚器 / 看门狗三处派发与交叉巡检。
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
          + ((" :: " + str(extra)[:400]) if not cond else ""))
    if not cond:
        FAIL.append(name)


def rd(p):
    return open(os.path.join(ROOT, p), encoding="utf-8").read()


def jd(p):
    return json.load(open(os.path.join(ROOT, p), encoding="utf-8"))


def node(code, *args):
    with tempfile.TemporaryDirectory() as td:
        f = os.path.join(td, "r.js")
        open(f, "w", encoding="utf-8").write(code)
        return subprocess.run(["node", f] + list(args), capture_output=True,
                              text=True, timeout=120)


HTMLS = ["index.html", "lt/index.html", "dx/index.html", "gd/index.html"]

print("\n=== ① 抓取状态日期错位修复 ===")
fs = rd(".github/workflows/fetch-status.yml")
for token in ["def normal_epoch(", "NOW_UTC + 600", "t -= 8 * 3600", "def bj_of(",
              '"utc": int(ft)', '"show": bj_of(ft)',
              "fetch_ts = normal_epoch(fetch)", "V23"]:
    check("汇总端归一化 " + token[:32], token in fs)
import yaml
inline = ""
for _st in (yaml.safe_load(fs)["jobs"]["status"]["steps"]):
    _m = re.search(r"python3 - <<'PY'\n(.*?)\nPY", _st.get("run", ""), re.S)
    if _m and "normal_epoch" in _m.group(1):
        inline = _m.group(1)
check("汇总端内嵌脚本可提取", bool(inline))
p = "/tmp/v23_fetch_inline.py"
open(p, "w", encoding="utf-8").write(inline)
r = subprocess.run(["python3", "-m", "py_compile", p], capture_output=True, text=True)
check("汇总端内嵌脚本语法", r.returncode == 0, r.stderr[-300:])

main = rd("index.html")
for token in ["__V23_STATUS_TZ", "function stShow(", "s.utc * 1000",
              "+ '<span class=\"st-t\">' + esc(stShow(s))"]:
    check("前端归一化 " + token[:36], token in main)
check("stRender 不再直接 bjTime(fetch)", "esc(bjTime(s.fetch))" not in main)

TIME_RUNNER = r'''
const fs = require('fs'), vm = require('vm');
const html = fs.readFileSync(process.argv[2], 'utf8');
const a = html.indexOf('var ST = { last:null, p:null };');
const b = html.indexOf('function openStatus()', a);
const code = html.slice(a, b);
const NOW = Date.UTC(2026, 11, 23, 10, 26, 40);   // 北京 18:26:40（截图时刻）
class D extends Date { constructor(...x){ if(x.length===0) super(NOW); else super(...x); }
                       static now(){ return NOW; } }
const box = { innerHTML: '' };
const ctx = {
  Date: D, Math, isFinite, esc: s => String(s),
  localStorage: { getItem: () => null },
  bjTime: function (s) {
    var m = /^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})(:\d{2})?/.exec(String(s || ''));
    if (!m) return s;
    var t = Date.parse(m[1] + 'T' + m[2] + (m[3] || ':00') + 'Z');
    if (isNaN(t)) return s;
    var d = new Date(t + 8 * 3600 * 1000), p = n => (n < 10 ? '0' : '') + n;
    return d.getUTCFullYear() + '-' + p(d.getUTCMonth()+1) + '-' + p(d.getUTCDate()) + ' ' +
           p(d.getUTCHours()) + ':' + p(d.getUTCMinutes()) + ':' + p(d.getUTCSeconds());
  },
  document: { getElementById: () => box }
};
vm.runInNewContext(code + '\n;globalThis.API={stParse,stShow,stAge,stRender,ST};', ctx);
const A = ctx.API;
const UTC_BJ = A.stParse('2026-12-23 17:12:15');   // 北京口径 → 回拨 8h
const site = (key, fetch, utc, show) => ({ key, name: key, fetch, utc, show, changed: false });
function render(sites) { A.ST.last = { sites }; box.innerHTML = ''; A.stRender(); return box.innerHTML; }
const news = render([
  site('mobile', '2026-12-23 17:12:15', 1798017135, '2026-12-23 17:12:15'),
  site('unicom', '2026-12-23 09:12:21', 1798017141, '2026-12-23 17:12:21')
]);
const olds = render([
  site('mobile', '2026-12-23 17:12:15', undefined, undefined),
  site('unicom', '2026-12-23 09:12:21', undefined, undefined)
]);
console.log(JSON.stringify({
  bjUtc: UTC_BJ, expectUtc: Date.UTC(2026, 11, 23, 9, 12, 15),
  showNew: A.stShow({ show: '2026-12-23 17:12:15', fetch: 'x' }),
  showOldBj: A.stShow({ fetch: '2026-12-23 17:12:15' }),
  showOldUtc: A.stShow({ fetch: '2026-12-23 09:12:21' }),
  news, olds
}));
'''
r = node(TIME_RUNNER, os.path.join(ROOT, "index.html"))
check("时间 Node runner 执行", r.returncode == 0 and '"bjUtc"' in r.stdout,
      (r.stdout + r.stderr)[:400])
if r.returncode == 0 and '"bjUtc"' in r.stdout:
    o = json.loads(r.stdout)
    check("北京时间口径回拨为 UTC", o["bjUtc"] == o["expectUtc"], o)
    check("归一化 show 原样展示", o["showNew"] == "2026-12-23 17:12:15", o["showNew"])
    check("旧数据北京口径不再跨天", o["showOldBj"] == "2026-12-23 17:12:15", o["showOldBj"])
    check("旧数据 UTC 口径正确换算", o["showOldUtc"] == "2026-12-23 17:12:21", o["showOldUtc"])
    check("新台账渲染不出现次日", "2026-12-24" not in o["news"], o["news"][:300])
    check("旧数据渲染不出现次日", "2026-12-24" not in o["olds"], o["olds"][:300])
    check("两站北京口径显示一致", "2026-12-23 17:12:15" in o["olds"]
          and "2026-12-23 17:12:21" in o["olds"], o["olds"][:300])
    check("age 不再误判刚刚", "刚刚" not in o["news"] and "刚刚" not in o["olds"])
    check("age 显示 1 小时前", o["news"].count("1 小时前") == 2, o["news"][:300])

print("\n=== ② 柱状图滑动误触弹窗修复 ===")
for f in HTMLS:
    s = rd(f)
    check(f + " 注入手势抑制", "__TREND_V23_TAP_GUARD" in s)
    check(f + " 捕获阶段吞 click", 'document.addEventListener("click", swallow, true)' in s)
    check(f + " 位移阈值与抑制窗口", "MOVE_LIMIT = 8" in s and "SUPPRESS_MS = 420" in s)
    check(f + " 滚动/惯性判定", "lastSc.scrollLeft - lastSl" in s)
    check(f + " document 动态判定", "function inTrend(" in s and "document.__trendTapGuard" in s)
    check(f + " 抗容器重建", "partial-stream.js 会用 streamHTMLUnsafe" in s)
    check(f + " 不改动趋势动画", "__TREND_V15_SMOOTH" in s and "animationend" in s)

GUARD_RUNNER = r'''
const fs = require('fs'), vm = require('vm');
const html = fs.readFileSync(process.argv[2], 'utf8');
const st = html.indexOf('/* ══════════ __TREND_V23_TAP_GUARD');
const en = html.indexOf('})();', st);
const code = html.slice(st, en + 5);
function scenario(kind) {
  const R = { stopped: 0, prevented: 0 };
  function El(cls) {
    this.className = cls || '';
    this.classList = { contains: c => (cls || '').indexOf(c) >= 0 };
    this.scrollLeft = 0; this.listeners = {}; this.parentNode = null;
  }
  El.prototype.addEventListener = function (t, f) {
    (this.listeners[t] = this.listeners[t] || []).push(f);
  };
  const doc = new El('');
  const root = new El('trend-wrap'), sc = new El('trend-scroll'), svg = new El(''), rect = new El('td-hit');
  root.id = 'histTrend';
  rect.parentNode = svg; svg.parentNode = sc; sc.parentNode = root; root.parentNode = doc;
  const ctx = { document: { addEventListener: (t, f) => doc.addEventListener(t, f),
                            getElementById: () => root },
                Date, Math, window: {}, console };
  vm.runInNewContext(code, ctx);
  function fire(t, e) {
    e = e || {};
    e.target = e.target || rect;
    e.preventDefault = () => R.prevented++;
    e.stopPropagation = () => R.stopped++;
    (doc.listeners[t] || []).forEach(f => f(e));
    return e;
  }
  const at = { clientX: 100, clientY: 100 };
  fire('pointerdown', Object.assign({}, at));
  if (kind === 'drag') fire('pointermove', Object.assign({}, at, { clientX: 190 }));
  if (kind === 'inertia') { sc.scrollLeft = 40; fire('pointermove', Object.assign({}, at)); }
  fire('pointerup', Object.assign({}, at));
  if (kind === 'inertia') sc.scrollLeft = 180;   // 抬手后惯性仍在滑
  fire('click', Object.assign({}, at));
  return R;
}
console.log(JSON.stringify({
  tap: scenario('tap'), drag: scenario('drag'), inertia: scenario('inertia')
}));
'''
for f in HTMLS:
    r = node(GUARD_RUNNER, os.path.join(ROOT, f))
    ok = r.returncode == 0 and '"tap"' in r.stdout
    check(f + " 手势 runner 执行", ok, (r.stdout + r.stderr)[:400])
    if ok:
        o = json.loads(r.stdout)
        check(f + " 静止轻点放行", o["tap"]["stopped"] == 0, o["tap"])
        check(f + " 拖动抬手吞掉 click", o["drag"]["stopped"] >= 1, o["drag"])
        check(f + " 惯性未停吞掉 click", o["inertia"]["stopped"] >= 1, o["inertia"])

print("\n=== ③ 四仓库与主仓关联链路修复 ===")
cfg = jd("parallel-sources.json")
bs = rd("scripts/build_parallel_sources.py")
sm = rd("scripts/sync_parallel_mirrors.py")
lr = rd("line-router.js")
check("清单版本仍为 22（兼容）", cfg.get("v") == 22)
check("清单声明镜像文件口径", cfg.get("mirror_files") == [
    "data/latest.json", "data/announce.json", "data/hpacks/manifest.json",
    "data/updates/manifest.json"], cfg.get("mirror_files"))
check("清单声明体积上限", cfg.get("max_mirror_bytes") == 524288)
check("白名单含 updates/manifest",
      any("updates/manifest" in x for x in cfg["race"]["whitelist"]))
for key, meta in cfg["sites"].items():
    d = meta["dir"]
    check(key + " 站点镜像文件完整", meta.get("mirror_files") ==
          [d + x for x in cfg["mirror_files"]], meta.get("mirror_files"))
for token in ["MIRROR_FILES = [", "MAX_MIRROR_BYTES", '"mirror_files":',
              '"max_mirror_bytes":', "镜像文件台账口径缺失"]:
    check("生成脚本 " + token[:30], token in bs)
for token in ["def sha_of(", '"fingerprint"', '"files":', "def remote_state(",
              "api.github.com/repos", "force-with-lease", "amend",
              "AUTHORIZATION: basic", 'fn.startswith("day-")', "max_mirror_bytes"]:
    check("同步器 " + token[:30], token in sm)
check("同步器幂等改整体指纹", 'cur.get("fingerprint") == state["fingerprint"]' in sm)
check("同步器按台账写文件", "for rel, src in paths.items():" in sm)
for token in ["function mirrorHas(", "m.files", "m.fingerprint",
              "matchMirrors(rel).forEach", "白名单 ∩ 台账"]:
    check("线路层 " + token[:30], token in lr)
check("无台账时最小能力集降级", "/\\.json\\.gz$/.test(rel) || /(^|\\/)updates\\/manifest\\.json$/.test(rel)" in lr)

wf_fetch = rd(".github/workflows/fetch-status.yml")
wf_worker = rd(".github/workflows/prov-commit-worker.yml")
wf_watch = rd(".github/workflows/hist-full-watchdog.yml")
wf_mirror = rd(".github/workflows/parallel-mirror-sync.yml")
check("抓取收尾派发镜像同步", "派发四仓库并联镜像同步" in wf_fetch
      and "actions/workflows/${WF}/dispatches" in wf_fetch)
check("汇聚器入库派发镜像同步", "四仓库并联镜像同步（本轮有入库才派发）" in wf_worker
      and "parallel-mirror-sync.yml" in wf_worker)
check("看门狗镜像关联巡检", "id: mirrorcheck" in wf_watch
      and "sync_parallel_mirrors.py --check" in wf_watch)
check("看门狗落后自愈派发", "steps.mirrorcheck.outcome == 'failure'" in wf_watch)
check("镜像校验带跨仓权威令牌", "GH_TOKEN: ${{ secrets.TARIFF_CROSS_TOKEN || secrets.GITHUB_TOKEN }}" in wf_mirror)
check("派发均带去重窗口", all("PENDING" in x for x in (wf_fetch, wf_worker, wf_watch)))
r = subprocess.run(["python3", os.path.join(ROOT, "scripts/build_parallel_sources.py"),
                    "--check"], capture_output=True, text=True)
check("生成脚本 --check 通过", r.returncode == 0, r.stdout[-200:])
r = subprocess.run(["python3", os.path.join(ROOT, "scripts/sync_parallel_mirrors.py"),
                    "--check"], capture_output=True, text=True,
                   env=dict(os.environ, GH_TOKEN=os.environ.get("GH_TOKEN", "")))
check("同步器 --check 可执行", "校验通过" in r.stdout or "镜像落后" in r.stdout,
      (r.stdout + r.stderr)[-300:])

ASSOC_RUNNER = r'''
const fs = require('fs'), vm = require('vm');
const [lrFile, cfgFile] = process.argv.slice(2);
const cfg = JSON.parse(fs.readFileSync(cfgFile, 'utf8'));
const LEDGER = {
  files: {
    'data/latest.json': { bytes: 10, sha: 'a' },
    'data/updates/manifest.json': { bytes: 10, sha: 'b' },
    'data/updates/day-20261223.json.gz': { bytes: 10, sha: 'c' },
    'data/extra.json': { bytes: 10, sha: 'd' }     // 台账有、非白名单 → 只走降级链
  },
  fingerprint: 'f123'
};
const R = { fetches: [], mainFail: false };
function Resp(o) { return { ok: o.ok !== false, status: o.status || 200,
  headers: { get: () => '' }, text: () => Promise.resolve(o.text || '{}'),
  json: () => Promise.resolve(o.json), body: { cancel() {} } }; }
const isMain = u => u.indexOf('rdtscx.github.io/tariff/') >= 0 ||
  u.indexOf('gh/rdtscx/tariff@main') >= 0 || u.indexOf('/rdtscx/tariff/main/') >= 0;
function fakeFetch(input, init) {
  const url = typeof input === 'string' ? input : input.url;
  const opt = init || {};
  R.fetches.push(url);
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => {
      if (url.indexOf('parallel-sources.json') >= 0) return resolve(Resp({ json: cfg }));
      if (url.indexOf('_probe=') >= 0) return resolve(Resp({ text: JSON.stringify(LEDGER) }));
      if (R.mainFail && isMain(url)) return reject(new Error('main down'));
      return resolve(Resp({ text: '{"ok":1}' }));
    }, 8);
    if (opt.signal) opt.signal.addEventListener('abort', () => {
      clearTimeout(t); reject(new Error('aborted'));
    });
  });
}
const location = { origin: 'https://rdtscx.github.io', pathname: '/tariff/',
                   href: 'https://rdtscx.github.io/tariff/' };
const win = new EventTarget(); win.fetch = fakeFetch; win.location = location;
const ctx = { window: win, self: win, location, document: new EventTarget(),
  fetch: fakeFetch, CustomEvent, Event, EventTarget, URL, AbortController, AbortSignal,
  setTimeout, clearTimeout, console };
const wait = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  vm.runInNewContext(fs.readFileSync(lrFile, 'utf8'), ctx, { filename: 'line-router.js' });
  await wait(220);
  const L = win.__TARIFF_LINES__;
  const isMirror = u => u.indexOf('@mirror') >= 0 || u.indexOf('/mirror/') >= 0;
  // ① 白名单 ∩ 台账：竞速真实发往镜像
  let b = R.fetches.length;
  const r1 = await win.fetch('https://rdtscx.github.io/tariff/data/latest.json');
  const raceFetches = R.fetches.slice(b);
  // ② 白名单内但台账没有：绝不发往镜像
  b = R.fetches.length;
  await win.fetch('https://rdtscx.github.io/tariff/data/history.json');
  const histFetches = R.fetches.slice(b);
  // ③ 非白名单但台账有：主仓三线路全挂时由镜像兜底
  R.mainFail = true;
  b = R.fetches.length;
  let extraOk = false;
  try { const r3 = await win.fetch('https://rdtscx.github.io/tariff/data/extra.json');
        extraOk = !!(r3 && r3.ok); } catch (e) {}
  const extraFetches = R.fetches.slice(b);
  console.log(JSON.stringify({
    mirrorReady: !!(L && L.mirrorReady), races: L ? L.races : 0,
    ledgerCount: (L && L.probes['mirror-mobile'] || {}).files,
    fingerprint: L ? L.mirrors['mirror-mobile'].fingerprint : '',
    raceOk: !!(r1 && r1.ok), raceFetches, histFetches, extraOk, extraFetches
  }));
})().catch(e => console.log(JSON.stringify({ error: String(e) })));
'''
r = node(ASSOC_RUNNER, os.path.join(ROOT, "line-router.js"),
         os.path.join(ROOT, "parallel-sources.json"))
check("关联 Node runner 执行", r.returncode == 0 and '"mirrorReady"' in r.stdout,
      (r.stdout + r.stderr)[:400])
if r.returncode == 0 and '"mirrorReady"' in r.stdout:
    o = json.loads(r.stdout)
    is_mirror = lambda u: "@mirror" in u or "/mirror/" in u
    check("台账文件数被解析", o["ledgerCount"] == 4, o["ledgerCount"])
    check("镜像指纹被记录", o["fingerprint"] == "f123", o["fingerprint"])
    check("白名单∩台账触发竞速", o["races"] >= 1 and o["raceOk"], o["races"])
    check("竞速真实发往镜像", any(is_mirror(u) for u in o["raceFetches"]), o["raceFetches"])
    check("台账缺失文件零镜像请求", len(o["histFetches"]) == 1
          and not any(is_mirror(u) for u in o["histFetches"]), o["histFetches"])
    check("主仓全挂时镜像兜底成功", o["extraOk"] is True, o["extraFetches"])
    check("兜底确实落到镜像线路", any(is_mirror(u) for u in o["extraFetches"]), o["extraFetches"])

print("\n=== ④ 框架回写保障（存量用户能拿到新前端） ===")
for f in ["sw.js", "lt/sw.js", "dx/sw.js", "gd/sw.js"]:
    sw = rd(f)
    check(f + " 触发框架回写", "V23_FRAMEWORK_REFRESH" in sw)
    check(f + " 长效缓存名不变", "var VERSION = 'v32';" in sw)
    check(f + " 回写走 saveNavigation", "saveNavigation(cache, u, r)" in sw)
check("长效数据缓存不被换名清空", "key !== CACHE" in rd("sw.js"))

print("\n总计 %d 项，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    for x in FAIL:
        print("  FAILED:", x)
    sys.exit(1)
