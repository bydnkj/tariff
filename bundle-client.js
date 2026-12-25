/* 四站整体框架长效缓存客户端（借鉴 tc 的框架版本指纹 + 长效缓存范式）
   ------------------------------------------------------------------
   目标：主站与 lt/dx/gd 三个子站的整体框架（四站 HTML、共享脚本、
   导航、图标、核心数据）由 site-bundle.zip 流式解压一次后常驻本地
   CacheStorage（tariff-site-v32）；再次打开任意站点直接从本地框架
   出壳，不再下载 HTML/JS/CSS，只流式载入增量压缩包内容。

   版本策略（刷新统一由 refresh-gate.js 仲裁）：
     · 本地指纹：HTML data-bundle-hash + localStorage 台账 + SW 部署状态；
     · 云端指纹：bundle-version.json 的 bundle_hash（仅做一致性判定，无序）；
     · 数据版本：bundle-version.json 的站点更新时间（单调时间序）；
     · 指纹一致 / SW 报告 unchanged → 零部署、零刷新；
     · 真有新包部署 → 记录部署事件，是否刷新完全交给 refresh-gate 决定，
       与本地已落盘更新包一致或更老时一律掐断，杜绝反复刷新。 */
(function () {
  'use strict';
  if (!/^https?:$/.test(location.protocol)) return;
  var SITE = location.pathname.replace(/\/index\.html$/, '/');
  var ROOT = SITE.replace(/\/(lt|dx|gd)\/$/, '/');
  var SITE_KEY = /\/(lt|dx|gd)\//.exec(SITE)
    ? { lt: 'unicom', dx: 'telecom', gd: 'gb' }[RegExp.$1] : 'mobile';
  var KEY = 'tariffBundleHash.v1';
  var state = { local: '', remote: '', busy: false, ok: false, error: '', files: 0 };
  window.__tariffBundle = state;

  function gate() { return window.__tariffRefreshGate || null; }

  function localHash() {
    var dom = String(document.documentElement.getAttribute('data-bundle-hash') || '').toLowerCase().slice(0, 8);
    try {
      var saved = String(localStorage.getItem(KEY) || '').toLowerCase().slice(0, 8);
      if (/^[0-9a-f]{8}$/.test(saved)) return saved;
    } catch (e) {}
    return /^[0-9a-f]{8}$/.test(dom) ? dom : '';
  }
  state.local = localHash();

  function emit(type, detail) {
    try { window.dispatchEvent(new CustomEvent(type, { detail: detail })); } catch (e) {}
  }
  function worker() {
    if (!('serviceWorker' in navigator)) return Promise.resolve(null);
    return navigator.serviceWorker.ready.then(function (reg) {
      return reg.active || navigator.serviceWorker.controller || null;
    }).catch(function () { return null; });
  }
  function post(msg, timeout) {
    return worker().then(function (w) {
      if (!w) return null;
      return new Promise(function (resolve) {
        var ch = new MessageChannel(), done = false;
        var timer = setTimeout(function () { if (!done) { done = true; resolve(null); } }, timeout || 60000);
        ch.port1.onmessage = function (ev) {
          if (done) return;
          done = true; clearTimeout(timer);
          resolve(ev.data || null);
        };
        try { w.postMessage(msg, [ch.port2]); }
        catch (e) { done = true; clearTimeout(timer); resolve(null); }
      });
    });
  }
  function deploy(hash) {
    if (state.busy) return Promise.resolve(false);
    state.busy = true;
    return post({ type: 'deploy-bundle', hash: hash || '' }, 90000).then(function (r) {
      state.busy = false;
      state.ok = !!(r && r.ok);
      state.files = (r && r.files) || 0;
      state.error = (r && r.error) || '';
      if (state.ok) {
        var h = String((r && r.hash) || hash || '').toLowerCase().slice(0, 8);
        if (/^[0-9a-f]{8}$/.test(h)) {
          state.local = h;
          try { localStorage.setItem(KEY, h); } catch (e) {}
          document.documentElement.setAttribute('data-bundle-hash', h);
        }
        var g = gate();
        var ver = String((r && r.version) || '');
        var histVer = String((r && r.historyVersion) || '');
        if (r && r.unchanged) {
          /* SW 确认本地长效框架已一致：既不部署也不刷新 */
          emit('tariff-bundle-ready', { hash: h, unchanged: true, version: ver });
          return false;
        }
        /* 仅当此次流式部署携带的数据版本严格更新时记录为新部署；
           是否刷新由 refresh-gate 与本地已落盘包比对后决定。 */
        var newer = !!ver && (!g || !g.isConsistent(ver));
        var newerHist = !!histVer && (!g || !g.isConsistent(histVer, '', 'history'));
        if (g) {
          if (ver) g.recordDeploy({ version: ver, bundle: h, source: 'bundle-zip' });
          if (histVer) g.recordDeploy({ version: histVer, channel: 'history', source: 'bundle-zip' });
        }
        emit('tariff-bundle-updated', {
          hash: h, files: state.files, deployed: true,
          version: ver, historyVersion: histVer, newer: newer, newerHistory: newerHist
        });
        return true;
      }
      return false;
    }, function () { state.busy = false; return false; });
  }
  state.deploy = deploy;

  function check() {
    if (state.busy || !navigator.onLine) return Promise.resolve(false);
    var ctrl = ('AbortController' in window) ? new AbortController() : null;
    var timer = ctrl ? setTimeout(function () { try { ctrl.abort(); } catch (e) {} }, 6000) : null;
    var url = new URL('bundle-version.json', location.origin + ROOT).href;
    return fetch(url + '?cb=' + Date.now(), {
      cache: 'no-store', signal: ctrl ? ctrl.signal : undefined
    }).then(function (r) {
      if (timer) clearTimeout(timer);
      if (!r || !r.ok) return null;
      return r.json();
    }).catch(function () { if (timer) clearTimeout(timer); return null; }).then(function (v) {
      if (!v) return false;
      state.remote = String(v.bundle_hash || v.hash || '').toLowerCase().slice(0, 8);
      /* 用本站北京时间数据更新时间做版本比对，不用 UTC 的 updatedAt */
      var ver = String((v.sites && v.sites[SITE_KEY] && v.sites[SITE_KEY].updated) || '');
      var g = gate();
      if (g && ver) {
        /* 记录其他仓库/线上清单的数据版本，供刷新闸门一致性核验 */
        g.observe('bundle-version', ver);
      }
      var need = !/^[0-9a-f]{8}$/.test(state.local) || state.remote !== state.local;
      if (!need) {
        emit('tariff-bundle-ready', { hash: state.local, unchanged: true, version: ver });
        return false;
      }
      emit('tariff-bundle-stale', { local: state.local, remote: state.remote, version: ver });
      return deploy(state.remote);
    });
  }
  state.check = check;

  function start() {
    /* 首次打开（本地尚未部署整体框架包）立刻流式部署；
       已部署则只做静默指纹比对，命中一致时零框架下载。 */
    setTimeout(check, state.local ? 1800 : 300);
  }
  if (document.readyState === 'complete') start();
  else window.addEventListener('load', start);
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible') setTimeout(check, 600);
  });
})();
