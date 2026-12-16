/* 资费监控 · 主站 Service Worker（长期缓存 + 增量更新）
   缓存策略：
   - version.json：网络优先，保证版本/更新检测拿到最新。
   - HTML 导航页与其余同源资源（data 数据、图片、logo、图标、manifest、脚本样式）：
     缓存优先 + 后台更新（stale-while-revalidate）。老用户先读本地缓存秒开/离线可用，
     后台静默回源比对，服务端有更新则覆盖缓存，新增内容一并入库；无缓存才回源并写入。
   - 缓存键忽略查询串；条目长期保留，仅在同前缀大版本升级时清理旧版本缓存。
   主站与三个子站共用同一个缓存命名空间（tariff-site-v*），子站页面/数据都落在主站这份缓存下，
   长期保留；版本升级只清理旧大版本缓存。 */
var VERSION = 'v11';
var PREFIX = 'tariff-site-';
var CACHE = PREFIX + VERSION;
var ROOT = new URL('./', self.location).href;
var OLD_PREFIXES = ['tariff-cache-', 'tariff-lt-cache-', 'tariff-dx-cache-', 'tariff-gd-cache-'];
var MAX_ENTRIES = 2000; // 软上限：四站共用一份缓存，放宽条目上限，避免互相挤掉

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

/* 导航页有效性校验：Pages 部署瞬间可能返回 200 但正文为 0 字节的空响应。
   一旦写进共享缓存，cacheFirstNav 会永久返回空白 HTML，页面所有脚本都不执行，
   framework-guard 与更新包客户端也无从自愈，形成整站白屏死结。
   写入前、读取时、SW 激活时三层都用它拦截。 */
function htmlValid(response) {
  if (!response || !response.ok || response.status === 206) return Promise.resolve(false);
  var ct = (response.headers.get('content-type') || '').toLowerCase();
  if (ct && ct.indexOf('text/html') < 0) return Promise.resolve(true);
  return response.clone().text().then(function (t) {
    return t.length > 1000 && /<html[\s>]/i.test(t);
  }).catch(function () { return false; });
}

function saveNavigation(cache, url, response) {
  if (!response || !response.ok || response.status === 206) return Promise.resolve();
  return htmlValid(response).then(function (ok) {
    if (!ok) return;
    cacheKeys(url).forEach(function (key) {
      cache.put(key, response.clone()).catch(function () {});
    });
  }).catch(function () {});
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
  /* 导航页（含 _fresh / _v 强制网络回来的）绝不能把空响应覆盖进缓存 */
  var nav = false;
  try { var u0 = new URL(request.url || request); nav = u0.pathname.slice(-1) === '/' || /\.html$/.test(u0.pathname); } catch (e) {}
  var guard = nav ? htmlValid(response) : Promise.resolve(true);
  return guard.then(function (ok) {
    if (!ok) return;
    /* 统一去掉查询串再入库：_v/_t/_d/_fresh 等变体共用一个条目，避免同一文件多份缓存 */
    var key = request;
    try { var u = new URL(request.url); u.search = ""; u.hash = ""; key = u.href; } catch (e) {}
    return cache.put(key, response.clone()).then(function () { return trimCache(cache); });
  });
}

function offlineResponse() {
  return new Response('<!doctype html><meta charset="utf-8"><title>暂时离线</title><body style="font:14px/1.6 system-ui;padding:32px;color:#334155"><h1 style="font-size:18px">暂时无法加载</h1><p>本页尚未缓存，请联网后再打开一次。</p></body>', {
    status: 503,
    headers: { 'Content-Type': 'text/html; charset=utf-8' }
  });
}

/* 框架文件（页面骨架、导航、图标、manifest）随 SW 一起预缓存，离线也能直接打开 */
var FRAMEWORK = ['index.html', 'nav.html', 'manifest.json', 'logo.png', 'prefetch.js', 'update-client.js', 'line-router.js', 'framework-guard.js',
  'history-pack-client.js',
  'html-setters-polyfill.js', 'template-for-polyfill.js', 'partial-stream.js',
  'lt/index.html', 'dx/index.html', 'gd/index.html']; /* 三个子站框架也一并缓存，切换即时出壳 */

self.addEventListener('install', function (event) {
  event.waitUntil(
    caches.open(CACHE).then(function (cache) {
      return Promise.all(FRAMEWORK.map(function (name) {
        var u = new URL(name, self.location).href;
        return fetch(u, { cache: 'reload' }).then(function (r) {
          if (r && r.ok) return htmlValid(r).then(function (ok) {
            if (ok) return cache.put(u, r.clone());
          });
        }).catch(function () {});
      }));
    }).then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.map(function (key) {
        // 清理旧版共享缓存与历史独立缓存；当前 CACHE 长期保留。
        for (var i = 0; i < OLD_PREFIXES.length; i++) {
          if (key.indexOf(OLD_PREFIXES[i]) === 0) return caches.delete(key);
        }
        if (key.indexOf(PREFIX) === 0 && key !== CACHE) return caches.delete(key);
      }));
    }).then(function () {
      /* 自愈存量用户：清掉此前被写坏的 0 字节 / 损坏导航页条目。
         不清空整个缓存（里面是用户已落盘的全部历史小包与详情分片）。 */
      return caches.open(CACHE).then(function (cache) {
        return cache.keys().then(function (keys) {
          return Promise.all(keys.map(function (req) {
            var u;
            try { u = new URL(req.url); } catch (e) { return; }
            if (!(u.pathname.slice(-1) === '/' || /\.html$/.test(u.pathname))) return;
            return cache.match(req).then(function (r) {
              return htmlValid(r).then(function (ok) { if (!ok) return cache.delete(req); });
            }).catch(function () {});
          }));
        });
      }).catch(function () {});
    }).then(function () { return self.clients.claim(); })
  );
});

/* 全站预取：并发下载，逐个入库；fresh=false 时只补缓存里缺失的文件。
   fresh=true 时用 cache:'no-cache' 回源，浏览器带 If-None-Match/If-Modified-Since，
   未变化的文件服务端只回 304，不产生正文流量。 */
function prefetchSite(cache, urls, fresh) {
  var queue = urls.slice();
  var failed = 0;
  function one(u) {
    return cache.match(u, { ignoreSearch: true }).then(function (cached) {
      /* 历史分片不可变：已缓存就不再校验，新版只补新增分片 */
      if (cached && (!fresh || /\/data\/hist\//.test(u))) return;
      return fetch(u, { cache: 'no-cache' }).then(function (response) {
        if (response && response.ok) return putResponse(cache, u, response);
        if (response && response.status === 404) return;
      }).catch(function () { failed++; });
    });
  }
  function worker() {
    if (!queue.length) return Promise.resolve();
    var u = queue.shift();
    return one(u).then(worker);
  }
  var workers = [];
  for (var i = 0; i < 4; i++) workers.push(worker());
  return Promise.all(workers).then(function () { return failed; });
}

self.addEventListener('message', function (event) {
  var data = event.data;
  if (!data) return;

  if (data.type === 'prefetch-site' && Array.isArray(data.urls)) {
    var reply = event.ports && event.ports[0];
    var urls = data.urls.filter(function (u) {
      try { return new URL(u).origin === self.location.origin; } catch (e) { return false; }
    });
    event.waitUntil(
      caches.open(CACHE).then(function (cache) {
        return prefetchSite(cache, urls, !!data.fresh);
      }).then(function (failed) {
        if (reply) reply.postMessage({ ok: failed === 0, failed: failed, total: urls.length });
      }).catch(function () {
        if (reply) reply.postMessage({ ok: false });
      })
    );
    return;
  }

  if (data.type === 'apply-pack' && Array.isArray(data.files)) {
    var packReply = event.ports && event.ports[0];
    var files = data.files.filter(function (f) {
      if (!f || typeof f.url !== 'string' || typeof f.body !== 'string') return false;
      try {
        var u = new URL(f.url);
        return u.origin === self.location.origin && /\/data\//.test(u.pathname);
      } catch (e) { return false; }
    });
    event.waitUntil(
      caches.open(CACHE).then(function (cache) {
        return Promise.all(files.map(function (f) {
          var headers = { 'Content-Type': 'application/json; charset=utf-8' };
          /* 落盘时把清单 hash 写进缓存条目头：collectMissing 以 CacheStorage
             为真值判定「本地已有该包」，即使 localStorage 台账被清也不会
             把已缓存的历史小包全部重新下载一遍。 */
          if (f.hash) headers['X-Tariff-Pack-Hash'] = String(f.hash);
          return cache.put(new Request(f.url), new Response(f.body, { headers: headers }));
        }));
      }).then(function () {
        if (packReply) packReply.postMessage({ ok: true, count: files.length });
      }).catch(function () {
        if (packReply) packReply.postMessage({ ok: false });
      })
    );
    return;
  }

  if (data.type !== 'cache-page' || typeof data.url !== 'string') return;
  var url;
  try { url = new URL(data.url); } catch (e) { return; }
  if (url.origin !== self.location.origin) return;
  event.waitUntil(
    caches.open(CACHE).then(function (cache) {
      return fetch(url.href, { cache: 'no-cache' }).then(function (response) {
        return saveNavigation(cache, url.href, response);
      }).catch(function () {});
    })
  );
});

/* 缓存优先 + 后台更新：先返回本地缓存，后台回源刷新；未命中则回源并入库 */
function cacheFirstSWR(request, url) {
  return caches.open(CACHE).then(function (cache) {
    return cache.match(request, { ignoreSearch: true }).then(function (cached) {
      var net = fetch(request, { cache: 'no-cache' }).then(function (response) {
        if (response && response.ok) putResponse(cache, request, response);
        return response;
      }).catch(function () { return cached; });
      if (cached) { net.catch(function () {}); return cached; }
      return net;
    });
  });
}

/* 导航页缓存：/、/index.html、带任意查询串的同一页共用一份缓存 */
function cacheFirstNav(request, url) {
  return caches.open(CACHE).then(function (cache) {
    var keys = cacheKeys(url.href);
    var hit = null;
    function fromNet() {
      return fetch(request, { cache: 'no-cache' }).then(function (response) {
        return saveNavigation(cache, url.href, response).then(function () { return response; });
      });
    }
    return keys.reduce(function (p, key) {
      return p.then(function (found) {
        if (found || hit) return found;
        return cache.match(key).then(function (r) { if (r) hit = r; return r; });
      });
    }, Promise.resolve(null)).then(function () {
      /* 命中的缓存若为空/损坏：强制回源修复，绝不把空白 HTML 交给页面 */
      if (hit) return htmlValid(hit).then(function (ok) { return ok ? hit : fromNet(); });
      return fromNet();
    });
  });
}

/* 历史分片按时间戳命名，写入后内容不再变化：命中缓存直接返回，不做后台校验，
   避免每次打开都把几十个分片重新请求一遍。 */
function cacheFirstImmutable(request) {
  return caches.open(CACHE).then(function (cache) {
    return cache.match(request, { ignoreSearch: true }).then(function (cached) {
      /* 历史详情分片：抓取早期可能先落一个空 {} 占位，随后才补齐内容。
         空分片若被当不可变缓存永久命中，用户永远看不到该条变更详情，
         且上层会误判「无此分片」去请求偏移后的文件名导致 404。 */
      var isHist = false;
      try { isHist = /\/data\/hist\/[^/]+\.json$/.test(new URL(request.url).pathname); } catch (e) {}
      if (cached && isHist) {
        return cached.clone().text().then(function (t) {
          if (t && t.trim().length > 2) return cached;
          return fetch(request, { cache: 'no-cache' }).then(function (response) {
            if (response && response.ok) putResponse(cache, request, response);
            return response && response.ok ? response : cached;
          }).catch(function () { return cached; });
        }).catch(function () { return cached; });
      }
      if (cached) return cached;
      return fetch(request, { cache: 'no-cache' }).then(function (response) {
        if (response && response.ok) putResponse(cache, request, response);
        return response;
      });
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

  /* 框架版本号与内容包清单必须实时：本地/线上哈希不一致时守卫据此主动刷新 */
  if (/\/(framework|site-bundle|version-days)\.json$/.test(url.pathname) || url.searchParams.has('_fresh')) {
    event.respondWith(networkFirst(request, url));
    return;
  }

  /* 抓取状态实时性要求最高：网络优先，失败才回退缓存，避免读到旧快照 */
  if (/\/data\/fetch_status\.json$/.test(url.pathname)) {
    event.respondWith(networkFirst(request, url));
    return;
  }

  /* 变化历史小包清单：必须实时，清单变化即驱动版本号与缺口补齐 */
  if (/\/data\/hpacks\/manifest\.json$/.test(url.pathname)) {
    event.respondWith(networkFirst(request, url));
    return;
  }
  /* 小包本体 .json.gz：流式下载，网络优先（不按时间掐断） */
  if (/\/data\/hpacks\/[^/]+\.json\.gz$/.test(url.pathname)) {
    event.respondWith(networkFirst(request, url));
    return;
  }
  /* 解压落盘后的小包缓存条目 data/hpacks/day-*.json：服务器上没有同名文件，
     命中缓存直接返回，绝不回源（否则必然 404）。 */
  if (/\/data\/hpacks\/[^/]+\.json$/.test(url.pathname)) {
    event.respondWith(cacheFirstImmutable(request));
    return;
  }
  /* 历史分片不可变，命中缓存直接返回 */
  if (/\/data\/hist\/[^/]+\.json$/.test(url.pathname)) {
    event.respondWith(cacheFirstImmutable(request));
    return;
  }

  /* 省份/公告/搜索索引等数据：先返回本地缓存秒开，同时后台条件校验并覆盖缓存。
     不能再用 cacheFirstImmutable：否则用户看过一次后，该省数据会永久停在旧版本，
     热更新内容永远进不来。历史分片仍按不可变文件处理。 */
  if (/\/data\/[^/]+\.json$/.test(url.pathname) &&
      !/\/data\/(latest|fetch_status)\.json$/.test(url.pathname)) {
    event.respondWith(cacheFirstSWR(request, url));
    return;
  }

  /* 预取/更新客户端脚本走网络优先，保证策略修复能立即生效，不被旧缓存挡住 */
  if (/\/(prefetch|update-client|history-pack-client|framework-guard|partial-stream)\.js$/.test(url.pathname)) {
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

  /* 页面框架缓存优先、不重复回源：版本变化由页面 version.json 检测后带 _v 强制刷新。
     这样二次打开不会再下载一遍 HTML。 */
  if (isNav) {
    event.respondWith(cacheFirstNav(request, url));
    return;
  }

  /* 其余同源资源（图片、图标、manifest、脚本样式）：缓存优先 + 后台增量更新 */
  event.respondWith(cacheFirstSWR(request, url));
});
