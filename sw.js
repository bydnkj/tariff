/* 资费监控 · 主站本地缓存 Service Worker
   仅缓存本站 HTML 框架，不缓存 data/ 数据与任何跨域请求。
   三个子站各有独立 Service Worker 与独立缓存，这里不接管子站路径。 */
var VERSION = 'v2';
var PREFIX = 'tariff-cache-';
var CACHE = PREFIX + VERSION;
var ROOT = new URL('./', self.location).href;
var SUB_PATHS = ['telecom/', 'unicom/', 'gb/'].map(function (dir) {
  return new URL(dir, self.location).pathname;
});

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

self.addEventListener('fetch', function (event) {
  var request = event.request;
  if (request.method !== 'GET' || request.mode !== 'navigate') return;

  var url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname === new URL('./sw.js', self.location).pathname) return;
  for (var i = 0; i < SUB_PATHS.length; i++) {
    if (url.pathname.indexOf(SUB_PATHS[i]) === 0) return;
  }

  var versionBust = isVersionUrl(request.url);
  var network = fetch(request, { cache: 'no-cache' }).then(function (response) {
    return caches.open(CACHE).then(function (cache) {
      saveNavigation(cache, request.url, response);
      return response;
    });
  });
  event.waitUntil(network.catch(function () {}));

  event.respondWith((async function () {
    var cache = await caches.open(CACHE);
    if (!versionBust) {
      var cached = await cache.match(request, { ignoreSearch: true });
      if (cached) return cached;
    }
    try {
      return await network;
    } catch (e) {
      if (versionBust) {
        var fallback = await cache.match(request, { ignoreSearch: true });
        if (fallback) return fallback;
      }
      return offlineResponse();
    }
  })());
});
