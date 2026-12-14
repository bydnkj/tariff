/* 框架版本守卫：本地版本号与线上 framework.json 不一致时主动刷新本地资源。
   参考 tc 站点二级设置页的哈希比对 + 主动更新方式：
     - 本地哈希写在 <html data-fw-hash="xxxxxxxx">，由 scripts/gen_framework_hash.py
       在每次站点/业务更新时计算（内容 SHA-256 前 8 位）并补齐写入；
     - 线上哈希来自 framework.json（带 _fresh 走 SW 网络优先，必拿最新）；
     - 不一致即 SW update + 带版本参数的强制网络重载，让本地框架与线上一致；
       绝不清空 tariff-site-v* 共享缓存（里面是用户已落盘的全部历史小包，
       清掉等于删除变化历史），只做增量补包；
     - 同一会话只自动刷新一次、60 秒冷却，避免缓存未就绪时反复重载成死循环。 */
(function () {
  'use strict';
  if (!/^https?:$/.test(location.protocol) || !('fetch' in window)) return;
  var LOCAL = String(document.documentElement.getAttribute('data-fw-hash') || '')
    .toLowerCase().slice(0, 8);
  if (!/^[0-9a-f]{8}$/.test(LOCAL)) return;

  var KEY = 'tariffFwSync.v1';
  /* 与 update-client.js 的短窗口刷新去重共用同一把钥匙 */
  var RELOAD_AT = 'tariffAutoReloadAt.v1:' + (function () {
    var p = location.pathname.replace(/\/index\.html$/, '/');
    if (p.slice(-1) !== '/') p += '/';
    return p;
  })();
  /* 两个客户端在流式下载/落盘期间挂起整页版本刷新：
     以前 1.8 秒强刷会掐断正在下载的 gzip 流，导致同一个 7MB 包被下两遍、
     历史小包也要重补，用户还会被连刷两次页面。 */
  function packsBusy() { return !!(window.__tariffPackBusy || window.__tariffHistBusy); }
  function waitIdle(cb, deadline) {
    if (!packsBusy() || Date.now() > deadline) { cb(); return; }
    setTimeout(function () { waitIdle(cb, deadline); }, 300);
  }
  /* 主站与子站都指向仓库根的那份 framework.json（子站退一级） */
  var URL = /\/(lt|dx|gd)\//.test(location.pathname) ? '../framework.json' : 'framework.json';
  var VDAYS = /\/(lt|dx|gd)\//.test(location.pathname) ? '../version-days.json' : 'version-days.json';
  var busy = false, reloading = false;

  function lastSync() {
    try { return parseInt(sessionStorage.getItem(KEY) || '0', 10) || 0; } catch (e) { return 0; }
  }
  function markSync() {
    try { sessionStorage.setItem(KEY, String(Date.now())); } catch (e) {}
  }
  function reload() {
    if (reloading) return;
    reloading = true;
    location.reload();
  }
  function refresh() {
    if (busy) return;
    busy = true;
    markSync();
    /* 绝不清空共享框架缓存：tariff-site-v* 里存着用户已落盘的全部历史小包与
       详情分片，清掉等于把「变化历史」全删了。改为 SW 更新 + 带 _fresh 的
       强制网络刷新，让新框架/脚本生效，本地历史资产原样保留。 */
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.getRegistration().then(function (reg) {
        if (reg) reg.update().catch(function () {});
      }).catch(function () {});
      navigator.serviceWorker.addEventListener('controllerchange', reload);
    }
    /* 顺带触发一次补包：只补缺口，不做全量重建 */
    try {
      window.dispatchEvent(new CustomEvent('tariff-hist-gap', { detail: { local: LOCAL } }));
    } catch (e) {}
    setTimeout(function () {
      waitIdle(function () {
        try {
          var at = parseInt(sessionStorage.getItem(RELOAD_AT) || '0', 10) || 0;
          if (Date.now() - at < 4000) return; /* 已被统一刷新，不重复 */
          sessionStorage.setItem(RELOAD_AT, String(Date.now()));
        } catch (e) {}
        var u = location.href.split('#')[0]
          .replace(/([?&])_(t|fresh|sync|r|hpacks)=[^&]*/g, '$1')
          .replace(/[?&]$/, '').replace(/\?&/g, '?');
        u += (u.indexOf('?') >= 0 ? '&' : '?') + '_fresh=1&_t=' + Date.now();
        location.replace(u);
      }, Date.now() + 90000);
    }, 1800);
  }
  /* 30 天轮更版本号台账里，本地版本号落在近 7 天中的某一天时，
     说明本地框架只是落后几天：不做全量清缓存重建，改由
     history-pack-client.js 流式下载「空缺版本号」对应的四站历史小包，
     落盘进本地框架并更新展示。 */
  function gapIndex(vd) {
    var days = (vd && Array.isArray(vd.days)) ? vd.days : [];
    for (var i = 0; i < days.length && i < 30; i++) {
      if (String(days[i].hash || '').toLowerCase() === LOCAL) return i;
    }
    return -1;
  }
  function check() {
    if (busy || reloading) return;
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
      var j = rs[0], idx = gapIndex(rs[1]);
      if (idx >= 0 && idx <= 6) {
        try {
          window.dispatchEvent(new CustomEvent('tariff-hist-gap', {
            detail: { idx: idx, local: LOCAL, latest: (rs[1] || {}).latest }
          }));
        } catch (e) {}
        return;
      }
      if (!j || !j.hash) return;
      var remote = String(j.hash).toLowerCase().slice(0, 8);
      if (!/^[0-9a-f]{8}$/.test(remote) || remote === LOCAL) return;
      if (Date.now() - lastSync() < 60000) return;
      refresh();
    }).catch(function () { if (timer) clearTimeout(timer); });
  }
  setTimeout(check, 2500);
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible') check();
  });
})();
