/* 业务内容共享复用层 · 内容寻址 / 会话级短效缓存
   ------------------------------------------------------------------
   目标：站点已经载入（缓存到内存或 SW）的业务内容，按「业务编号」或
   「套餐内容完全一致」判定为同一份业务后，可在其他页面/其他板块对这
   单个业务的展示中直接复用，不必再载入同一份相同业务；同时减少对
   CacheStorage / IndexedDB / localStorage 等长效缓存的依赖。

   与既有长效缓存的边界（重要，保证整体运行能力不变）：
   · 本层只做「优先读取的短效复用层」，不替换、不删除、不改动 SW、
     ppack-client、update-client 的任何长效缓存与离线能力；
   · 本层自身只使用内存 + sessionStorage（同源、同标签页跨页面导航可复用，
     关闭标签页即释放），不写 localStorage、不建 IndexedDB、
     不调用 navigator.storage.persist、不写 CacheStorage；
   · 短 TTL 过期即回落到原有 fetch 链路，数据的版本检测、增量更新、
     自动纠偏、离线兜底仍由原机制负责；
   · 所有入口都做能力探测与 try/catch，任何异常都静默回落原逻辑。

   键的设计：
   · 有「方案编号」→ ns#c:<编号>（编号即业务身份）
   · 无编号       → ns#s:<套餐内容稳定签名>（内容完全一致即同一份业务）
   ns 为运营商命名空间（mobile/lt/dx/gd），避免四家同编号业务串用。
*/
(function () {
  'use strict';

  var TTL = 30 * 60 * 1000;        // 会话内短效，远小于原先的 24h / 永久长效缓存
  var MAX_ITEMS = 300;             // sessionStorage 条目上限，避免占用用户储存
  var MAX_ITEM_BYTES = 20 * 1024;  // 单条业务体积上限，超限只留内存
  var SS_PREFIX = 'tcc.v1:';       // sessionStorage 键前缀
  var SS_INDEX = SS_PREFIX + 'idx';

  var mem = {};        // key -> { at, v }
  var secMem = {};     // ns|sec -> { at, list }
  var inflight = {};   // key -> Promise（同一业务并发只载入一次）

  function now() { return Date.now(); }

  /* 运营商命名空间：四个站点形态一致、数据不同，按路径隔离 */
  function ns() {
    try {
      var p = location.pathname;
      if (/\/lt\//.test(p)) return 'lt';
      if (/\/dx\//.test(p)) return 'dx';
      if (/\/gd\//.test(p)) return 'gd';
    } catch (e) {}
    return 'mobile';
  }

  /* FNV-1a 双种子哈希：短签名即可，无需引入外部库 */
  function hash(s) {
    var a = 0x811c9dc5, b = 0x01000193, i;
    for (i = 0; i < s.length; i++) {
      a ^= s.charCodeAt(i); a = (a * 0x01000193) >>> 0;
      b ^= s.charCodeAt(i); b = (b * 0x85ebca77) >>> 0;
    }
    return ('00000000' + a.toString(16)).slice(-8) + ('00000000' + b.toString(16)).slice(-8);
  }

  /* 套餐内容稳定签名：字段按名排序，去掉展示辅助字段，保证「内容完全一致」可复现 */
  function stableFields(f) {
    if (!f || typeof f !== 'object') return '';
    var ks = Object.keys(f).sort(), out = [];
    for (var i = 0; i < ks.length; i++) {
      var k = ks[i];
      if (k.charAt(0) === '_' || k === '__i' || k === '__f' || k === '__p' || k === '__d') continue;
      var v = f[k];
      if (v === null || v === undefined) continue;
      out.push(k + '=' + String(v));
    }
    return out.join('|');
  }

  function sig(it) {
    if (!it) return '';
    var f = it.fields || {};
    return hash(String(it.name || '') + '|' + stableFields(f));
  }

  function bizCode(it) {
    var f = (it && it.fields) || {};
    return String(f['方案编号'] || f['业务编号'] || '').trim();
  }

  /* 内容寻址键：优先业务编号，其次套餐内容签名 */
  function keyOf(it) {
    var c = bizCode(it);
    return ns() + (c ? '#c:' + c : '#s:' + sig(it));
  }

  /* 编号一致，或套餐内容完全一致 → 视为同一份业务 */
  function same(a, b) {
    if (!a || !b) return false;
    var ca = bizCode(a), cb = bizCode(b);
    if (ca && cb) return ca === cb;
    return sig(a) === sig(b);
  }

  function alive(rec) { return !!(rec && rec.at && (now() - rec.at) < TTL); }

  function ssGet(key) {
    try {
      var raw = sessionStorage.getItem(SS_PREFIX + key);
      if (!raw) return null;
      var rec = JSON.parse(raw);
      return alive(rec) ? rec.v : null;
    } catch (e) { return null; }
  }

  /* 会话级落盘：带条目上限与近似 LRU 淘汰，绝不写长效存储 */
  function ssSet(key, v) {
    try {
      var s = JSON.stringify(v);
      if (s.length > MAX_ITEM_BYTES) return;
      var idx = [];
      try { idx = JSON.parse(sessionStorage.getItem(SS_INDEX) || '[]'); } catch (e) { idx = []; }
      if (idx.indexOf(key) < 0) idx.push(key);
      while (idx.length > MAX_ITEMS) {
        var old = idx.shift();
        sessionStorage.removeItem(SS_PREFIX + old);
      }
      sessionStorage.setItem(SS_INDEX, JSON.stringify(idx));
      sessionStorage.setItem(SS_PREFIX + key, JSON.stringify({ at: now(), v: v }));
    } catch (e) {
      /* sessionStorage 配额不足/被禁用：只保留内存缓存，不影响页面 */
    }
  }

  /* 取单个业务内容：内存 → 会话 → null（调用方据此回落原载入逻辑） */
  function pick(itOrKey) {
    var key = (typeof itOrKey === 'string') ? itOrKey : keyOf(itOrKey);
    if (!key) return null;
    var rec = mem[key];
    if (alive(rec)) return rec.v;
    var v = ssGet(key);
    if (v !== null) { mem[key] = { at: now(), v: v }; return v; }
    return null;
  }
  function get(key) { return pick(key); }

  function set(key, v) {
    if (!key || v === null || v === undefined) return;
    mem[key] = { at: now(), v: v };
    ssSet(key, v);
  }

  /* 载入去重 + 短效复用：同一业务并发/跨页面只真正载入一次 */
  function load(key, loader) {
    var hit = pick(key);
    if (hit !== null) return Promise.resolve(hit);
    if (inflight[key]) return inflight[key];
    var p = Promise.resolve().then(loader).then(function (v) {
      if (v !== null && v !== undefined) set(key, v);
      inflight[key] = null;
      return v;
    }, function (e) { inflight[key] = null; throw e; });
    inflight[key] = p;
    return p;
  }

  /* 把已载入的一整份业务列表拆成「单个业务」登记，供其他页面直接复用。
     返回登记条数，便于验证与统计。 */
  function ingest(items) {
    if (!items || !items.length) return 0;
    var n = 0;
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      if (!it || !it.name) continue;
      var k = keyOf(it);
      if (!k) continue;
      if (!alive(mem[k])) { mem[k] = { at: now(), v: it }; ssSet(k, it); n++; }
    }
    return n;
  }

  function secKey(sec) { return ns() + '|' + (sec || ''); }

  /* 整份业务集合的复用：内容未变且未过期时，直接复用已载入的同一份业务，
     不再重复 fetch（也不再读写 SW 的长效缓存）。TTL 到期自动回落原链路。 */
  function sec(sec) {
    var rec = secMem[secKey(sec)];
    return alive(rec) ? rec.list : null;
  }
  function saveSec(sec, list) {
    if (!list || !list.length) return;
    secMem[secKey(sec)] = { at: now(), list: list };
    ingest(list);
  }

  function stats() {
    return { ns: ns(), ttl: TTL, mem: Object.keys(mem).length,
             secs: Object.keys(secMem).length, inflight: Object.keys(inflight).filter(function (k) { return !!inflight[k]; }).length };
  }

  function clear() {
    mem = {}; secMem = {}; inflight = {};
    try {
      var idx = JSON.parse(sessionStorage.getItem(SS_INDEX) || '[]');
      idx.forEach(function (k) { sessionStorage.removeItem(SS_PREFIX + k); });
      sessionStorage.removeItem(SS_INDEX);
    } catch (e) {}
  }

  window.TCC = {
    ns: ns, hash: hash, sig: sig, keyOf: keyOf, same: same,
    get: get, pick: pick, set: set, load: load,
    ingest: ingest, sec: sec, saveSec: saveSec,
    stats: stats, clear: clear
  };
})();
