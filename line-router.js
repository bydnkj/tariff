/* 数据线路择优与容灾（主站与三个子站共用）
   借鉴 ChinaMNOs 讯览台的 __ROUTES__ 容灾守卫 + fetchTimeout 连续超时升级：
     - 常态：数据请求走 GitHub Pages 同源线路（Service Worker 缓存优先，秒开/离线可用）；
     - 普通数据请求失败或 8s 超时：自动按 jsDelivr → raw.githubusercontent 顺序重试；
     - 变化历史 / 更新包等大文件不设超时，按累计时间判失败会误杀慢网下的加载；
     - 连续 3 次同源失败：10 分钟内优先走已探测最快的备用线路（择优选线），之后自动回主线；
     - 启动时并发探测三条线路的 version.json，记录延迟，供「择优选线」与排障使用。
   HTML 导航线路仍由各页内联的跳线守卫管理：jsDelivr/raw 会把 .html 以
   text/plain 返回，不能作为整页导航线路，故这里只做「数据/更新包」级线路容灾。
   所有备用线路均实测返回 access-control-allow-origin: *，跨域 fetch 可用。 */
(function () {
  'use strict';
  if (window.__TARIFF_LINES__) return;

  var GH_ORIGIN = 'https://rdtscx.github.io';
  var BASE = '/tariff/';
  var LINES = {
    github: { base: '', name: 'GitHub Pages' },
    cdn: { base: 'https://cdn.jsdelivr.net/gh/rdtscx/tariff@main/', name: 'jsDelivr' },
    raw: { base: 'https://raw.githubusercontent.com/rdtscx/tariff/main/', name: 'raw.githubusercontent' }
  };
  var TIMEOUT = 8000;
  /* 变化历史类大文件「不按累计时间判定失败」：
     之前的 60/45/30s 超时一到就掐断请求并切备用线路，备用线路返回未压缩
     的十几 MB，同样超时后报「数据线路全部不可用」→ loadHistory 抛错 →
     时间线显示加载失败。慢网/移动端下宁可让页面长时间加载，也不误判失败；
     只有真实网络错误或 5xx 才触发换线。其余小文件保留 8s 以便快速换线。 */
  function timeoutOf(rel) {
    if (/\/history\.json$/.test(rel)) return 0;
    if (/\/history_recent\.json$/.test(rel)) return 0;
    if (/\/qindex\.json$/.test(rel)) return 0;
    /* 增量更新包同理：包内含历史摘要，按时间掐断会让缓存永远不前进 */
    if (/\.json\.gz$/.test(rel)) return 0;
    return TIMEOUT;
  }
  var state = {
    line: 'github', failures: 0, degradedUntil: 0, switched: 0,
    probes: {}, lastError: '', best: 'github', startedAt: Date.now()
  };
  window.__TARIFF_LINES__ = state;

  var nativeFetch = window.fetch ? window.fetch.bind(window) : null;
  if (!nativeFetch) return;

  function urlOf(input) {
    try {
      var raw = (typeof input === 'string') ? input : (input && input.url);
      return raw ? new URL(raw, location.href) : null;
    } catch (e) { return null; }
  }

  /* 只接管本站 data/ 下的 JSON 与 .json.gz（更新包）。
     HTML、脚本、图片、API 一律不接管，避免影响导航与框架缓存策略。 */
  function dataPath(u) {
    if (!u || u.origin !== GH_ORIGIN) return null;
    if (u.pathname.indexOf(BASE) !== 0) return null;
    var rel = u.pathname.slice(BASE.length);
    if (rel.indexOf('data/') === -1 && !/\/data\//.test(rel)) return null;
    if (!/\.json(\.gz)?$/.test(rel)) return null;
    return rel;
  }

  function altUrl(line, rel) { return LINES[line].base + rel; }

  function timed(url, init, ms) {
    var opt = Object.assign({}, init || {});
    /* ms <= 0 表示不限时：不设超时 signal，请求可以一直等到自然完成 */
    if (!ms || ms <= 0) return nativeFetch(url, init || opt);
    /* 调用方自带的 signal 优先，不覆盖（避免掐断页面自己的取消逻辑） */
    if (opt.signal) return nativeFetch(url, opt);
    if (window.AbortSignal && AbortSignal.timeout) {
      opt.signal = AbortSignal.timeout(ms);
      return nativeFetch(url, opt);
    }
    var c = new AbortController();
    var t = setTimeout(function () { try { c.abort(); } catch (e) {} }, ms);
    opt.signal = c.signal;
    return nativeFetch(url, opt).then(function (r) { clearTimeout(t); return r; },
      function (e) { clearTimeout(t); throw e; });
  }

  function noteFailure(line, err) {
    state.lastError = String((err && err.message) || err || '');
    if (line === 'github') {
      state.failures++;
      if (state.failures >= 3) {
        state.degradedUntil = Date.now() + 10 * 60 * 1000;
        try { window.dispatchEvent(new CustomEvent('tariff-line-degraded', { detail: { best: state.best } })); } catch (e) {}
      }
    }
  }

  window.fetch = function (input, init) {
    var u = urlOf(input);
    var rel = dataPath(u);
    if (!rel) return nativeFetch(input, init);

    var prefer = Date.now() < state.degradedUntil ? state.best : 'github';
    var order = prefer === 'github' ? ['github', 'cdn', 'raw']
      : [prefer, 'github', prefer === 'cdn' ? 'raw' : 'cdn'];
    var i = 0;
    function attempt() {
      if (i >= order.length) return Promise.reject(new Error('数据线路全部不可用: ' + state.lastError));
      var line = order[i++];
      var target = line === 'github' ? u.href : altUrl(line, rel);
      return timed(target, init, timeoutOf(rel)).then(function (resp) {
        if (!resp) throw new Error('空响应');
        /* 明确 4xx 是资源本身不存在（如历史分片缺失），换线重试没有意义 */
        if (resp.status >= 400 && resp.status < 500) return resp;
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        if (line !== 'github') {
          state.line = line; state.switched++;
          try { window.dispatchEvent(new CustomEvent('tariff-line-switch', { detail: { line: line, url: rel } })); } catch (e) {}
        } else if (Date.now() >= state.degradedUntil) {
          state.failures = 0; state.line = 'github';
        }
        return resp;
      }).catch(function (err) {
        noteFailure(line, err);
        return attempt();
      });
    }
    return attempt();
  };

  /* 启动探测：三条线路同时拉 version.json，取首个成功且最快的一条作为降级首选。
     探测本身不阻断页面（异步），失败只记录，不影响主线。 */
  function probe(line) {
    var url = altUrl(line, 'version.json');
    if (line === 'github') url = new URL('version.json', location.origin + BASE).href;
    var t0 = Date.now();
    return timed(url + (url.indexOf('?') < 0 ? '?' : '&') + '_probe=' + t0,
      { cache: 'no-store' }, 4000).then(function (r) {
        if (!r || !r.ok) throw new Error('HTTP ' + (r && r.status));
        return { line: line, ms: Date.now() - t0, ok: true };
      }).catch(function (e) {
        return { line: line, ms: Date.now() - t0, ok: false, err: String((e && e.message) || e) };
      });
  }
  Promise.all(['github', 'cdn', 'raw'].map(probe)).then(function (rs) {
    rs.forEach(function (r) { state.probes[r.line] = r; });
    var ok = rs.filter(function (r) { return r.ok; }).sort(function (a, b) { return a.ms - b.ms; });
    if (ok.length && ok[0].line !== 'github') state.best = ok[0].line;
    window.__TARIFF_LINES_READY__ = true;
    try { window.dispatchEvent(new CustomEvent('tariff-lines-ready', { detail: state.probes })); } catch (e) {}
  });
})();
