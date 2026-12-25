/* 统一刷新仲裁闸门（主站与 lt/dx/gd 三个子站共用）
   ------------------------------------------------------------------
   解决「打开前 20 秒随机性自动刷新、反复循环」：
     · 以 CacheStorage 为真值维护两条独立且单调的版本线：
         site    —— 站点数据包（data/updates/manifest.json.version、
                     data/latest.json.updated、bundle-version.json）
         history —— 变化历史小包（data/hpacks/manifest.json.version）
       两者发布时间不同（历史小包通常落后于站点数据包），不能混用比较；
       每条线分别维护「本地已部署版本 local」与「当前页面展示版本 shown」；
     · 任何来源（同源主仓、四个加速镜像仓库、framework.json、
       version-days.json、fetch_status.json、历史小包、SW 部署）报告更新时，
       先做版本比对：
         - 与本地已部署包一致（<= local）→ 判定为「一致/老版本」，掐断此次更新，
           不触发刷新、不回写更老的数据；
         - 严格更新（> local）→ 允许流式落盘，落盘成功后才进入刷新候选；
     · 只有当「更新的流式更新包已真实部署到本地框架」且
       「候选版本 > 页面展示版本」时，才允许一次受控刷新；
       同一版本只刷一次、20 秒启动窗口内最多一次、两次刷新间有冷却，
       杜绝多链路竞争造成的连续刷新。

   版本口径：各清单时间为北京时间 "YYYY-MM-DD HH:MM:SS"，规范化为 14 位数字
   后做严格字典序比较（等价时间序）。bundle_hash / pack rev 是无序内容哈希，
   只做「相等 / 不等」判定，绝不拿它当版本大小比较。 */
(function () {
  'use strict';
  if (!/^https?:$/.test(location.protocol)) return;
  if (window.__tariffRefreshGate) return;

  var SITE = location.pathname.replace(/\/index\.html$/, '/');
  if (SITE.slice(-1) !== '/') SITE += '/';
  var TAG = SITE.replace(/[^0-9A-Za-z]/g, '_');
  var CACHE = 'tariff-site-v32';
  var STATE_URL = new URL('data/.refresh-gate/' + TAG + '.json', location.origin + SITE).href;
  var LS_STATE = 'tariffRefreshState.v2:' + SITE;
  var LS_DONE = 'tariffRefreshDone.v2:' + SITE;
  var LS_AT = 'tariffRefreshAt.v2:' + SITE;
  var LS_BOOT = 'tariffRefreshBoot.v2:' + SITE;
  var BOOT_AT = Date.now();
  var STARTUP_WINDOW = 20000;   /* 首开 20 秒保护窗口 */
  var COOLDOWN = 8000;          /* 两次自动刷新最小间隔 */

  function chan() {
    return { local: '', localRev: '', shown: '', shownRev: '' };
  }
  var state = {
    site: SITE,
    channels: { site: chan(), history: chan() },
    bundle: '',       /* 已部署的整体框架包 hash（仅做一致性判定） */
    sources: {},      /* 各仓库/线路上报的版本，用于一致性核验 */
    blocked: {},      /* 被掐断的老版本更新统计 */
    ready: false,
    bootAt: BOOT_AT
  };
  /* 兼容旧字段引用（site 通道为主版本线） */
  Object.defineProperties(state, {
    local: { get: function () { return state.channels.site.local; } },
    localRev: { get: function () { return state.channels.site.localRev; } },
    shown: { get: function () { return state.channels.site.shown; } },
    shownRev: { get: function () { return state.channels.site.shownRev; } }
  });
  window.__tariffRefreshGate = state;

  function norm(v) {
    var s = String(v || '').replace(/[^0-9]/g, '');
    if (s.length === 8) s += '000000';
    return s.slice(0, 14);
  }
  function newer(a, b) {
    var x = norm(a), y = norm(b);
    return !!x && (!y || x > y);
  }
  function equal(a, b) {
    var x = norm(a), y = norm(b);
    return !!x && !!y && x === y;
  }
  function revChanged(a, b) { return !!a && !!b && a !== b; }
  function isNewerPair(v, r, baseV, baseR) {
    if (newer(v, baseV)) return true;
    return equal(v, baseV) && revChanged(r, baseR);
  }
  function chOf(name) {
    return state.channels[name === 'history' ? 'history' : 'site'];
  }
  function emit(type, detail) {
    try { window.dispatchEvent(new CustomEvent(type, { detail: detail })); } catch (e) {}
  }
  function block(reason, detail) {
    state.blocked[reason] = (state.blocked[reason] || 0) + 1;
    emit('tariff-refresh-blocked', { reason: reason, detail: detail || {} });
    return { ok: false, reason: reason };
  }
  function persist() {
    try {
      localStorage.setItem(LS_STATE, JSON.stringify({
        channels: state.channels, bundle: state.bundle
      }));
    } catch (e) {}
    if (!('caches' in window) || !caches.open) return Promise.resolve();
    return caches.open(CACHE).then(function (c) {
      return c.put(new Request(STATE_URL), new Response(JSON.stringify({
        channels: state.channels, bundle: state.bundle, site: SITE, at: Date.now()
      }), { headers: { 'Content-Type': 'application/json; charset=utf-8' } }));
    }).catch(function () {});
  }
  function readJsonCache(cache, path) {
    var u = new URL(path, location.origin + SITE).href;
    return cache.match(u, { ignoreSearch: true }).then(function (r) {
      return r && r.ok ? r.json().catch(function () { return null; }) : null;
    }).catch(function () { return null; });
  }
  function cacheTruth() {
    if (!('caches' in window) || !caches.open) return Promise.resolve({});
    return caches.open(CACHE).then(function (c) {
      return Promise.all([
        readJsonCache(c, STATE_URL),
        readJsonCache(c, 'data/updates/manifest.json'),
        readJsonCache(c, 'data/latest.json'),
        readJsonCache(c, 'data/hpacks/manifest.json'),
        c.keys().catch(function () { return []; })
      ]).then(function (rs) {
        var st = rs[0] || {}, man = rs[1] || {}, latest = rs[2] || {},
            hman = rs[3] || {}, keys = rs[4] || [];
        var sc = (st.channels && st.channels.site) || {};
        var hc = (st.channels && st.channels.history) || {};
        var siteV = '', histV = '';
        [sc.local, st.local, man.version, latest.updated].forEach(function (v) {
          if (newer(v, siteV)) siteV = v;
        });
        [hc.local, hman.version].forEach(function (v) {
          if (newer(v, histV)) histV = v;
        });
        /* 扫描本站已落盘的包状态标记，得到当天最新 rev（内容哈希无序，取集合） */
        var revs = Object.create(null);
        keys.forEach(function (req) {
          var path = '';
          try { path = new URL(req.url).pathname; } catch (e) { return; }
          if (path.indexOf('/data/updates/.pack-state/') < 0) return;
          var m = /\/data\/updates\/\.pack-state\/(.+)__([0-9a-zA-Z]+)\.json$/.exec(path);
          if (!m) return;
          var id = '';
          try { id = decodeURIComponent(m[1]); } catch (e) { id = m[1]; }
          if (id.indexOf(TAG) !== 0) return;
          var day = (String(id).slice(TAG.length).match(/day-(\d{8})/) || [])[1] || '';
          if (day && norm(day + '000000') === norm(siteV)) revs[m[2]] = 1;
        });
        var allRev = Object.keys(revs);
        var siteR = sc.localRev || st.localRev || (allRev.length ? allRev.sort().pop() : '');
        return {
          site: { local: siteV, localRev: siteR },
          history: { local: histV, localRev: hc.localRev || '' },
          bundle: st.bundle || ''
        };
      });
    }).catch(function () { return {}; });
  }

  var readyPromise = cacheTruth().then(function (truth) {
    var ls = {};
    try { ls = JSON.parse(localStorage.getItem(LS_STATE) || '{}') || {}; } catch (e) {}
    var lsc = ls.channels || {};
    ['site', 'history'].forEach(function (name) {
      var c = chOf(name);
      var t = truth[name] || {};
      var l = lsc[name] || {};
      /* 本地真值取缓存与台账的最大值，台账被清也能从缓存自愈 */
      c.local = newer(t.local, l.local) ? t.local : (l.local || t.local || '');
      c.localRev = newer(t.local, l.local) ? t.localRev : (l.localRev || t.localRev || '');
      /* shown 初始化为本地已部署版本：当前页面刚出壳时展示的就是它 */
      c.shown = c.local;
      c.shownRev = c.localRev;
    });
    state.bundle = truth.bundle || ls.bundle || '';
    try { localStorage.setItem(LS_BOOT, state.channels.site.local); } catch (e) {}
    state.ready = true;
    emit('tariff-refresh-gate-ready', {
      local: state.channels.site.local, shown: state.channels.site.shown,
      historyLocal: state.channels.history.local, bundle: state.bundle
    });
    return state;
  });
  state.readyPromise = readyPromise;
  state.norm = norm;
  state.newer = newer;
  state.equal = equal;

  /* 记录外部仓库/线路上报的数据版本，用于一致性核验与老版本掐断 */
  state.observe = function (source, version, rev, channel) {
    var v = String(version || ''), r = String(rev || '');
    var c = chOf(channel);
    if (v) state.sources[source] = { version: v, rev: r, channel: channel || 'site', at: Date.now() };
    var stale = !isNewerPair(v, r, c.local, c.localRev);
    if (stale && v) state.blocked['stale-source:' + source] = (state.blocked['stale-source:' + source] || 0) + 1;
    return { stale: stale, consistent: stale, local: c.local };
  };
  state.isStale = function (version, rev, channel) {
    var c = chOf(channel);
    return !isNewerPair(version, rev, c.local, c.localRev);
  };
  /* 与本地已更新包一致（或更老）：明确返回 true，调用方据此掐断老版本更新 */
  state.isConsistent = function (version, rev, channel) {
    return state.isStale(version, rev, channel);
  };
  /* 检查某一通道上所有已观测仓库是否与本地部署包一致 */
  state.allSourcesConsistent = function (channel) {
    var name = channel || 'site';
    var keys = Object.keys(state.sources);
    for (var i = 0; i < keys.length; i++) {
      var s = state.sources[keys[i]];
      if ((s.channel || 'site') !== name) continue;
      if (isNewerPair(s.version, s.rev, chOf(name).local, chOf(name).localRev)) return false;
    }
    return true;
  };

  /* 仅在流式包真正写入 SW 长效缓存后调用；推进对应通道的 local（缓存真值），
     并返回是否比当前页面展示的版本更新。 */
  state.recordDeploy = function (info) {
    info = info || {};
    var c = chOf(info.channel);
    var v = String(info.version || '');
    var r = String(info.rev || '');
    var isNew = isNewerPair(v, r, c.shown, c.shownRev);
    if (newer(v, c.local) || (equal(v, c.local) && r && r !== c.localRev)) {
      c.local = v || c.local;
      c.localRev = r || c.localRev;
    }
    if (info.bundle) state.bundle = String(info.bundle).toLowerCase().slice(0, 8);
    persist();
    emit('tariff-deploy-recorded', {
      channel: info.channel || 'site', version: v, rev: r,
      newer: isNew, source: info.source || ''
    });
    return { newer: isNew, shown: c.shown, local: c.local };
  };

    /* 唯一的自动更新入口（固定网址 · 无跳转热更新）。candidate:
       { version, rev, deployed, source, channel }
     deployed 必须为 true（流式更新包已落盘本地框架），否则一律掐断。 */
  state.request = function (candidate) {
    candidate = candidate || {};
    var c = chOf(candidate.channel);
    var v = String(candidate.version || '');
    var r = String(candidate.rev || '');
    if (!v || !norm(v)) return block('no-version', candidate);
    /* ① 未落盘：绝不为「远端声称有更新」刷新 */
    if (!candidate.deployed) return block('not-deployed', candidate);
    /* ② 与当前页面展示的数据包一致或更老：掐断此次老版本更新 */
    if (!isNewerPair(v, r, c.shown, c.shownRev)) return block('consistent', candidate);
    var key = (candidate.channel || 'site') + ':' + norm(v) + ':' + (r || '');
    try {
      if (localStorage.getItem(LS_DONE) === key) return block('already-refreshed', candidate);
    } catch (e) {}
    var now = Date.now();
    var last = 0;
    try { last = parseInt(sessionStorage.getItem(LS_AT) || '0', 10) || 0; } catch (e) {}
    if (now - last < COOLDOWN) return block('cooldown', candidate);
    /* ③ 启动 20 秒窗口：只允许一次新包刷新，防止首屏多链路竞争反复重载 */
    var bootUsed = false;
    try {
      var bs = parseInt(sessionStorage.getItem(LS_BOOT + ':used') || '0', 10) || 0;
      bootUsed = bs > 0 && now - bs < STARTUP_WINDOW;
    } catch (e) {}
    if (now - BOOT_AT < STARTUP_WINDOW && bootUsed) return block('startup-guarded', candidate);

    /* 允许更新：只写去重标记与现场，随后在固定网址内无刷新热更新。
       绝不改写网址 / 整页重载，长效框架与缓存原地保留。 */
    try {
      localStorage.setItem(LS_DONE, key);
      sessionStorage.setItem(LS_AT, String(now));
      if (now - BOOT_AT < STARTUP_WINDOW) sessionStorage.setItem(LS_BOOT + ':used', String(now));
    } catch (e) {}
    c.shown = v;
    c.shownRev = r;
    try { if (window.__saveUiState) window.__saveUiState(); } catch (e) {}
    try { if (window.__TARIFF_URL_LOCK__ && window.__TARIFF_URL_LOCK__.clean) window.__TARIFF_URL_LOCK__.clean(); } catch (e) {}
    emit('tariff-refresh-triggered', {
      channel: candidate.channel || 'site', version: v, rev: r,
      source: candidate.source || ''
    });
    var fired = false;
    function applyHot() {
      if (fired) return;
      fired = true;
      try {
        if (typeof window.__tariffHotUpdate === 'function') {
          window.__tariffHotUpdate('refresh-gate:' + (candidate.source || ''));
        } else if (typeof window.__tariffSoftRefresh === 'function') {
          window.__tariffSoftRefresh();
        }
      } catch (e) {}
      emit('tariff-refresh-hot-updated', {
        channel: candidate.channel || 'site', version: v, rev: r,
        source: candidate.source || ''
      });
    }
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', applyHot, { once: true });
    } else { applyHot(); }
    return { ok: true, reason: 'hot-updated', version: v };
  };

  window.__tariffRefreshOnce = state.request;
})();
