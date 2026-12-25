/* 框架版本守卫：本地版本号与线上 framework.json 不一致时同步展示版本并触发增量补包。

   重要：framework.json 的 hash 是「框架代码 + 当前业务数据」的内容哈希，
   每次抓取/小包轮更都会变。它只能代表「数据版本」，不能代表「本地框架过期」。
   旧实现把两者混为一谈，带 _fresh 整页强制网络重载，导致缓存被绕过、
   首屏连刷、流式落盘被掐断。

   现在改为：
     - 线上版本只同步到展示区（#fwHash 文本）与 tariffFwHashSeen.v1，
       绝不改写 <html data-fw-hash>（它是本地长效缓存框架的身份指纹）；
     - 派发 tariff-hist-gap 让 history-pack-client 只补本地缓存里没有的小包；
     - 所有自动刷新统一由 refresh-gate.js 仲裁：与本地已部署更新包一致/更老
       一律掐断；仅当更新的流式包确实落盘且版本前进时才允许一次受控刷新；
     - SW controllerchange 不再独立触发 reload，避免首次安装或 SW 字节更新时
       随机重载打断用户。 */
(function () {
  'use strict';
  if (!/^https?:$/.test(location.protocol) || !('fetch' in window)) return;
  var LOCAL = String(document.documentElement.getAttribute('data-fw-hash') || '')
    .toLowerCase().slice(0, 8);
  if (!/^[0-9a-f]{8}$/.test(LOCAL)) return;

  var SEEN_KEY = 'tariffFwHashSeen.v1';
  /* 子站与主站都指向仓库根的那份 framework.json（子站退一级） */
  var URL = /\/(lt|dx|gd)\//.test(location.pathname) ? '../framework.json' : 'framework.json';
  var VDAYS = /\/(lt|dx|gd)\//.test(location.pathname) ? '../version-days.json' : 'version-days.json';
  var busy = false, lastSeen = '';

  function gate() { return window.__tariffRefreshGate || null; }
  function seen() {
    try { return String(localStorage.getItem(SEEN_KEY) || '').toLowerCase(); } catch (e) { return ''; }
  }
  /* 页面内同步展示版本号：不刷新、不回源拉框架、不改写本地框架指纹 */
  function syncVersion(remote) {
    lastSeen = remote;
    try { localStorage.setItem(SEEN_KEY, remote); } catch (e) {}
    var el = document.getElementById('fwHash');
    if (el) el.textContent = remote;
    try {
      window.dispatchEvent(new CustomEvent('tariff-framework-version', {
        detail: { hash: remote, local: LOCAL }
      }));
    } catch (e) {}
  }
  /* 触发增量补包：history-pack-client 以 CacheStorage 为真值，只拉本地没有的包 */
  function requestGap(detail) {
    try {
      window.dispatchEvent(new CustomEvent('tariff-hist-gap', { detail: detail || {} }));
    } catch (e) {}
  }
  /* 借鉴 tc：云端 bundle_hash 与本地不一致 → bundle-client 流式部署完成后
     才把候选交给统一刷新闸门；与本地已更新包一致则直接掐断。 */
  window.addEventListener('tariff-bundle-updated', function (ev) {
    var d = (ev && ev.detail) || {};
    var g = gate();
    if (!d.deployed || !d.hash) return;
    if (g) {
      g.request({
        version: d.version || g.local,
        rev: d.rev || '',
        deployed: true,
        source: 'bundle:' + d.hash
      });
      return;
    }
    /* 闸门脚本未加载时的保守降级：只做局部事件，绝不整页刷新 */
    try {
      window.dispatchEvent(new CustomEvent('tariff-data-refreshed', { detail: { version: d.version || '' } }));
    } catch (e) {}
  });
  /* 30 天轮更版本号台账里，本地版本号落在近 7 天中的某一天时，
     说明本地框架只是落后几天：由 history-pack-client 流式补齐空缺小包。 */
  function gapIndex(vd, hash) {
    var days = (vd && Array.isArray(vd.days)) ? vd.days : [];
    for (var i = 0; i < days.length && i < 30; i++) {
      if (String(days[i].hash || '').toLowerCase() === hash) return i;
    }
    return -1;
  }
  function check() {
    if (busy) return;
    busy = true;
    var ctrl = ('AbortController' in window) ? new AbortController() : null;
    var timer = ctrl ? setTimeout(function () { try { ctrl.abort(); } catch (e) {} }, 6000) : null;
    var cb = Date.now();
    Promise.all([
      fetch(URL + '?_fresh=1&cb=' + cb,
        { cache: 'no-store', signal: ctrl ? ctrl.signal : undefined })
        .then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; }),
      fetch(VDAYS + '?_fresh=1&cb=' + cb, { cache: 'no-store' })
        .then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; })
    ]).then(function (rs) {
      if (timer) clearTimeout(timer);
      var j = rs[0], vd = rs[1];
      var remote = String((j && j.hash) || '').toLowerCase().slice(0, 8);
      var valid = /^[0-9a-f]{8}$/.test(remote);
      var cur = seen() || LOCAL;
      var idx = gapIndex(vd, cur);
      var g = gate();
      var siteUpdated = '';
      if (j && j.sites) {
        siteUpdated = j.sites.mobile || j.sites.unicom || j.sites.telecom || j.sites.gb || '';
      }
      if (g && siteUpdated) {
        var obs = g.observe('framework-json', siteUpdated);
        /* 其他仓库/线上清单与本地已更新包一致：掐断此次老版本更新 */
        if (obs.consistent && !(idx >= 0 && idx <= 6)) {
          if (valid && remote !== lastSeen) syncVersion(remote);
          return;
        }
      }
      if (valid && remote !== lastSeen) syncVersion(remote);
      /* 数据版本变化或命中七天缺口 → 走增量补包链路，刷新由闸门统一裁决 */
      requestGap({ idx: idx, local: cur, latest: (vd || {}).latest, remote: remote });
    }).catch(function () { if (timer) clearTimeout(timer); })
      .then(function () { busy = false; });
  }
  setTimeout(check, 2500);
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible') check();
  });
})();
