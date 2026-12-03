/* 资费监控 · 主站 Service Worker（长期缓存 + 增量更新）
   缓存策略：
   - version.json：网络优先，保证版本/更新检测拿到最新。
   - HTML 导航页与其余同源资源（data 数据、图片、logo、图标、manifest、脚本样式）：
     缓存优先 + 后台更新（stale-while-revalidate）。老用户先读本地缓存秒开/离线可用，
     后台静默回源比对，服务端有更新则覆盖缓存，新增内容一并入库；无缓存才回源并写入。
   - 缓存键忽略查询串；条目长期保留，仅在同前缀大版本升级时清理旧版本缓存。
   三个子站各有独立 Service Worker 与独立缓存，这里不接管子站路径。 */
var VERSION = 'v4';
var PREFIX = 'tariff-cache-';
var CACHE = PREFIX + VERSION;
var ROOT = new URL('./', self.location).href;
var SUB_PATHS = ['telecom/', 'unicom/', 'gb/'].map(function (dir) {
  return new URL(dir, self.location).pathname;
});
var MAX_ENTRIES = 600; // 软上限：超出后按写入顺序淘汰最旧条目，防止缓存无限膨胀

function isVersionUrl(url) {
  try { return new URL(url).searchParams.has('_v'); } catch (e) { return false; }
}

function cacheKeys(url) {
  var u = new URL(url);
  u.hash = '';
  u.search = '';
  var keys = [u.href];
  if (u.pathname.slice(-1) === '/') keys.push(u.href + 'index.html');
  else if (/\/index\.html$/.test(u.pathname)) keys.push(u.href.slice(0, -10));
  return keys;
}

function saveNavigation(cache, url, response) {
  if (!response || !response.ok || response.status === 206) return;
  cacheKeys(url).forEach(function (key) {
    cache.put(key, response.clone()).catch(function () {});
  });
}

/* 容量兜底：条目超限时删除最旧的一批（Cache 按写入顺序遍历，近似 LRU） */
function trimCache(cache) {
  return cache.keys().then(function (keys) {
    if (keys.length <= MAX_ENTRIES) return;
    var excess = keys.length - MAX_ENTRIES;
    var del = keys.slice(0, excess);
    return Promise.all(del.map(function (k) { return cache.delete(k); }));
  });
}

function putResponse(cache, request, response) {
  if (!response || !response.ok || response.status === 206) return Promise.resolve();
  /* 统一去掉查询串再入库：_v/_t/_d/_fresh 等变体共用一个条目，避免同一文件多份缓存 */
  var key = request;
  try { var u = new URL(request.url); u.search = ""; u.hash = ""; key = u.href; } catch (e) {}
  return cache.put(key, response.clone()).then(function () { return trimCache(cache); });
}

function offlineResponse() {
  return new Response('<!doctype html><meta charset="utf-8"><title>暂时离线</title><body style="font:14px/1.6 system-ui;padding:32px;color:#334155"><h1 style="font-size:18px">暂时无法加载</h1><p>本页尚未缓存，请联网后再打开一次。</p></body>', {
    status: 503,
    headers: { 'Content-Type': 'text/html; charset=utf-8' }
  });
}

self.addEventListener('install', function (event) {
  event.waitUntil(
    caches.open(CACHE).then(function (cache) {
      return cache.add(ROOT).catch(function () {});
    }).then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.map(function (key) {
        // 只清理同前缀下的旧版本缓存；当前版本条目长期保留
        if (key.indexOf(PREFIX) === 0 && key !== CACHE) return caches.delete(key);
      }));
    }).then(function () { return self.clients.claim(); })
  );
});

self.addEventListener('message', function (event) {
  var data = event.data;
  if (!data || data.type !== 'cache-page' || typeof data.url !== 'string') return;
  var url;
  try { url = new URL(data.url); } catch (e) { return; }
  if (url.origin !== self.location.origin) return;
  event.waitUntil(
    caches.open(CACHE).then(function (cache) {
      return fetch(url.href, { cache: 'no-cache' }).then(function (response) {
        saveNavigation(cache, url.href, response);
      }).catch(function () {});
    })
  );
});

/* 缓存优先 + 后台更新：先返回本地缓存，后台回源刷新；未命中则回源并入库 */
function cacheFirstSWR(request, url) {
  return caches.open(CACHE).then(function (cache) {
    return cache.match(request, { ignoreSearch: true }).then(function (cached) {
      var net = fetch(request, { cache: 'default' }).then(function (response) {
        if (response && response.ok) putResponse(cache, request, response);
        return response;
      }).catch(function () { return cached; });
      if (cached) { net.catch(function () {}); return cached; }
      return net;
    });
  });
}

/* 网络优先：先回源拿最新，成功入库；离线回退缓存（用于 version.json 等需实时感知的文件） */
function networkFirst(request, url) {
  return caches.open(CACHE).then(function (cache) {
    return fetch(request, { cache: 'no-cache' }).then(function (response) {
      if (response && response.ok) putResponse(cache, request, response);
      return response;
    }).catch(function () {
      return cache.match(request, { ignoreSearch: true }).then(function (cached) {
        return cached || offlineResponse();
      });
    });
  });
}

self.addEventListener('fetch', function (event) {
  var request = event.request;
  if (request.method !== 'GET') return;

  var url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname === new URL('./sw.js', self.location).pathname) return;
  for (var i = 0; i < SUB_PATHS.length; i++) {
    if (url.pathname.indexOf(SUB_PATHS[i]) === 0) return;
  }

  /* 抓取状态实时性要求最高：网络优先，失败才回退缓存，避免读到旧快照 */
  if (/\/data\/fetch_status\.json$/.test(url.pathname)) {
    event.respondWith(networkFirst(request, url));
    return;
  }

  /* 页面要求新鲜数据（自动纠偏刷新）时绕过缓存，直连网络 */
  if (url.searchParams.has("_fresh")) {
    event.respondWith(networkFirst(request, url));
    return;
  }

  /* 版本检测文件必须拿最新，走网络优先 */
  if (/\/version\.json$/.test(url.pathname)) {
    event.respondWith(networkFirst(request, url));
    return;
  }

  /* 带 _v= 版本号的导航页：强制网络拿最新框架（版本更新后不被旧缓存挡住） */
  var isNav = request.mode === 'navigate' || /\.html$/.test(url.pathname) || url.pathname.slice(-1) === '/';
  if (isNav && isVersionUrl(request.url)) {
    event.respondWith(networkFirst(request, url));
    return;
  }

  /* 其余同源资源（HTML、data 数据、图片、图标、manifest、脚本样式）：缓存优先 + 后台增量更新 */
  event.respondWith(cacheFirstSWR(request, url));
});
