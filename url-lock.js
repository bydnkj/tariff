/* 固定网址守卫 · 零跳转 / 零整页重载（__TARIFF_URL_LOCK_V1）
   ------------------------------------------------------------------
   用户要求：本站点在任何情况下都固定网址为 https://rdtscx.github.io/tariff/，
   不允许再进行跳转，因为跳转之后所有框架和信息缓存都得重新加载。

   本模块保证：
     1) 当前页面永远停留在进入时的规范网址（线上主站即
        https://rdtscx.github.io/tariff/，三子站保持各自规范路径），
        剥离任何 _r / _t / _fresh / _sync / _heal / _hpacks 等刷新参数；
     2) 绝不主动导航、不 location.replace / assign / reload、
        不跨线路或跨镜像仓库跳转；
     3) 新流式更新包落盘后，全部通过 __tariffSoftRefresh() 在原有页面内
        热更新数据与界面，框架、长效缓存与滚动/标签现场原样保留；
     4) 兜底接管 history.replaceState / pushState：任何脚本试图带参数或
        换路径改写地址栏时，一律规整回规范网址，且不触发页面重载。 */
(function () {
  'use strict';
  if (typeof window === 'undefined') return;
  if (window.__TARIFF_URL_LOCK__) return;

  var origin = location.protocol + '//' + location.host;
  var path = location.pathname.replace(/\/index\.html$/, '/');
  if (path.slice(-1) !== '/') path += '/';
  /* 主站固定 /tariff/；子站固定各自目录；永不跨域或换站 */
  var CANONICAL = origin + path;
  var state = {
    canonical: CANONICAL,
    locked: true,
    navigationsBlocked: 0,
    cleanups: 0,
    hotUpdates: 0,
    lastHotAt: 0,
    bootAt: Date.now()
  };
  window.__TARIFF_URL_LOCK__ = state;

  function emit(type, detail) {
    try { window.dispatchEvent(new CustomEvent(type, { detail: detail || {} })); } catch (e) {}
  }

  /* 把任意目标 URL 规整为规范网址：只保留同源同路径，去掉查询串与锚点。
     不改变 CacheStorage、不重新请求框架、不重载页面。 */
  function normalize(target) {
    try {
      var u = new URL(String(target || ''), location.href);
      if (u.origin !== origin) { state.navigationsBlocked++; return CANONICAL; }
      var p = u.pathname.replace(/\/index\.html$/, '/');
      if (p.slice(-1) !== '/') p += '/';
      if (p !== path) { state.navigationsBlocked++; return CANONICAL; }
      if (u.search || u.hash) state.navigationsBlocked++;
      return CANONICAL;
    } catch (e) {
      state.navigationsBlocked++;
      return CANONICAL;
    }
  }

  function clean() {
    var here = location.href.split('#')[0];
    if (here !== CANONICAL) {
      try {
        history.replaceState(null, '', CANONICAL);
        state.cleanups++;
      } catch (e) {}
    }
    return CANONICAL;
  }
  state.clean = clean;
  state.normalize = normalize;

  /* 兜底接管地址栏写入：只允许写入规范网址，且永不触发导航 */
  try {
    var origReplace = history.replaceState.bind(history);
    var origPush = history.pushState.bind(history);
    history.replaceState = function (data, title, url) {
      return origReplace(data, title, url == null ? CANONICAL : normalize(url));
    };
    history.pushState = function (data, title, url) {
      return origReplace(data, title, url == null ? CANONICAL : normalize(url));
    };
  } catch (e) {}

  /* 无刷新热更新：直接复用页面已有的软重绘，绝不动网址与长效缓存 */
  var running = null;
  var lastAt = 0;
  function hotUpdate(reason) {
    var now = Date.now();
    if (running) return running;
    if (now - lastAt < 300) return Promise.resolve(false);
    lastAt = now;
    state.lastHotAt = now;
    state.hotUpdates++;
    emit('tariff-url-lock-hot-update', { reason: reason || '', canonical: CANONICAL });
    var jobs = [];
    if (typeof window.__tariffSoftRefresh === 'function') {
      try { jobs.push(Promise.resolve(window.__tariffSoftRefresh())); } catch (e) {}
    }
    if (window.__tariffHistory && typeof window.__tariffHistory.load === 'function') {
      try {
        jobs.push(Promise.resolve(window.__tariffHistory.load()).catch(function () {}));
      } catch (e) {}
    }
    running = Promise.all(jobs).catch(function () {}).then(function () {
      running = null;
      clean();
      return true;
    });
    return running;
  }
  state.hotUpdate = hotUpdate;
  window.__tariffHotUpdate = hotUpdate;
  /* 兼容旧名称：任何遗留调用点都只做热更新，不重载页面 */
  window.__tariffReloadOnce = function () { return hotUpdate('compat'); };

  window.addEventListener('tariff-refresh-triggered', function (ev) {
    hotUpdate('refresh-gate:' + ((ev && ev.detail && ev.detail.source) || ''));
  }, true);
  window.addEventListener('tariff-data-refreshed', function () {
    hotUpdate('data-refreshed');
  }, true);

  clean();
  ['DOMContentLoaded', 'load', 'pageshow', 'visibilitychange'].forEach(function (ev) {
    window.addEventListener(ev, function () {
      if (!document.hidden) clean();
    });
  });
  /* 低频巡检：即便有脚本漏改查询串，也会被静默规整回固定网址 */
  setInterval(clean, 1500);
})();
