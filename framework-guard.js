/* 框架版本守卫：本地版本号与线上 framework.json 不一致时同步版本并触发增量补包。

   重要：framework.json 的 hash 是「框架代码 + 当前业务数据」的内容哈希，
   每次抓取/小包轮更都会变。它只能代表「数据版本」，不能代表「本地框架过期」。
   旧实现把两者混为一谈，只要线上 hash 与缓存 HTML 里的 data-fw-hash 不同就
   带 _fresh 整页强制网络重载 —— 结果是：
     · 用户本地已部署的缓存框架被绕过，每次打开都重新拉一遍全站资源；
     · 强刷打断正在进行的 gzip 流式落盘与声明式部分更新；
     · 页面被反复重载，历史区回到未渲染状态，用户看到「变化历史没加载出来」。

   现在改为「缓存即部署、数据只做增量」：
     - 线上版本只同步到 DOM（<html data-fw-hash>、关于页版本号）与
       localStorage 的 tariffFwHashSeen.v1，让本地展示与线上一致；
     - 派发 tariff-hist-gap 让 history-pack-client 只补本地缓存里没有的小包，
       落盘后由 partial-stream.js 流式更新历史区，用户直接看到最新记录；
     - 只有 Service Worker 脚本自身更新（controllerchange）才整页 reload，
       且带会话级去重；数据版本变化绝不触发整页刷新。 */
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
  var busy = false, reloading = false, lastSeen = '';

  function seen() {
    try { return String(localStorage.getItem(SEEN_KEY) || '').toLowerCase(); } catch (e) { return ''; }
  }
  /* 页面内同步版本号：不刷新、不回源拉框架，缓存 HTML 继续作为本地部署基石 */
  function syncVersion(remote) {
    lastSeen = remote;
    try { localStorage.setItem(SEEN_KEY, remote); } catch (e) {}
    try { document.documentElement.setAttribute('data-fw-hash', remote); } catch (e) {}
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
  /* SW 脚本自身更新才需要整页 reload；同一会话只做一次 */
  function reload() {
    if (reloading) return;
    reloading = true;
    location.reload();
  }
  function watchSw() {
    if (!('serviceWorker' in navigator)) return;
    navigator.serviceWorker.getRegistration().then(function (reg) {
      if (!reg) return;
      navigator.serviceWorker.addEventListener('controllerchange', reload);
      reg.update().catch(function () {});
    }).catch(function () {});
  }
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
    if (busy || reloading) return;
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
      /* 版本一致且不是近七天缺口：无需任何动作，完全使用本地缓存 */
      if (valid && remote === cur && !(idx >= 0 && idx <= 6)) return;
      if (valid && remote !== lastSeen) syncVersion(remote);
      /* 只要数据版本变化或命中七天缺口，就走增量补包链路；
         「落盘即应用」由 partial-stream.js 负责，绝不整页强刷。 */
      requestGap({ idx: idx, local: cur, latest: (vd || {}).latest, remote: remote });
      watchSw();
    }).catch(function () { if (timer) clearTimeout(timer); })
      .then(function () { busy = false; });
  }
  setTimeout(check, 2500);
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible') check();
  });
})();
