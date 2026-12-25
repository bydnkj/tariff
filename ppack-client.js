/* 全国资费「一省一包」流式解压客户端 · v13
   ------------------------------------------------------------------
   数据侧 scripts/build_prov_packs.py 每轮变化历史更新后把全省所有资费按省
   压成 <site>/data/ppacks/<prov>.json.gz（gzip NDJSON），字段名与重复文字
   抽成全站共享字典 _dict.json.gz，业务行只用整数索引调用，包体尽量瘦小。

   前端策略：
   · 未选省份 → 各省包同时发起 fetch，DecompressionStream('gzip') 边下边解，
     NDJSON 逐行还原成立即入站，全局按 __f 去重，做到全量加载不隐藏；
   · 选单独省份 → 只流式解压该省份的压缩包（本地长效缓存命中则直接入站）；
   · 解压后的字典化文本按省长存 IndexedDB，长效缓存，只有 manifest 中该省
     v 变化才重新下载新版；字典与清单同样长效缓存；
   · 浏览器不支持流式解压或包全不可用时抛错，由页面回退到完整索引加载。
*/
(function () {
  'use strict';
  var VER = '__PPACK_V13';
  var PP = {
    ver: VER,
    base: null,
    dbName: 'tariffPPacks.v1:' + location.pathname.replace(/\/index\.html$/, '/'),
    db: null, man: null, dic: null, prov: '', seq: 0, bootP: null,
    curP: null, curKey: '', failed: [],
    loading: false, done: 0, total: 0, mem: {},
    ok: (typeof DecompressionStream === 'function' && typeof TextDecoder === 'function')
  };
  window.PP = PP;

  function day() {
    var d = new Date();
    return '' + d.getFullYear() + (d.getMonth() + 1) + d.getDate();
  }
  function openDb() {
    if (PP.db) return Promise.resolve(PP.db);
    if (!window.indexedDB) return Promise.resolve(null);
    return new Promise(function (res) {
      try {
        var rq = indexedDB.open(PP.dbName, 1);
        rq.onupgradeneeded = function () {
          if (!rq.result.objectStoreNames.contains('packs')) rq.result.createObjectStore('packs');
        };
        rq.onsuccess = function () { PP.db = rq.result; res(PP.db); };
        rq.onerror = function () { res(null); };
        rq.onblocked = function () { res(null); };
      } catch (e) { res(null); }
    });
  }
  function get(k) {
    if (Object.prototype.hasOwnProperty.call(PP.mem, k)) return Promise.resolve(PP.mem[k]);
    return openDb().then(function (db) {
      if (!db) return null;
      return new Promise(function (res) {
        try {
          var rq = db.transaction('packs', 'readonly').objectStore('packs').get(k);
          rq.onsuccess = function () { PP.mem[k] = rq.result || null; res(PP.mem[k]); };
          rq.onerror = function () { res(null); };
        } catch (e) { res(null); }
      });
    });
  }
  function put(k, obj) {
    PP.mem[k] = obj;
    return openDb().then(function (db) {
      if (!db) return;
      return new Promise(function (res) {
        try {
          var tx = db.transaction('packs', 'readwrite');
          tx.objectStore('packs').put(obj, k);
          tx.oncomplete = function () { res(); };
          tx.onerror = function () { res(); };
          tx.onabort = function () { res(); };
        } catch (e) { res(); }
      });
    }).catch(function () {});
  }

  /* 网络/CDN/SW 升级瞬时抖动不该造成「某个省包没载入」：统一退避重试 */
  function retry(fn, times, delay) {
    var i = 0;
    function go() {
      return Promise.resolve().then(fn).catch(function (e) {
        if (++i >= times) throw e;
        return new Promise(function (r) { setTimeout(r, delay * i); }).then(go);
      });
    }
    return go();
  }

  /* gzip 流式解压：每个字节块立刻 decode → 按行回调入站；wantText 时回传全文用于本地长效缓存 */
  function streamGzip(url, onLine, wantText) {
    return fetch(url, { cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status + ' ' + url);
      if (!PP.ok || !r.body) throw new Error('不支持流式解压');
      var reader = r.body.pipeThrough(new DecompressionStream('gzip')).getReader();
      var td = new TextDecoder('utf-8'), buf = '', text = wantText ? [] : null, first = true;
      function pump() {
        return reader.read().then(function (x) {
          if (x.done) {
            buf += td.decode();
            if (buf) {
              if (text) text.push(buf);
              onLine(buf, first);
            }
            return text ? text.join('\n') : true;
          }
          buf += td.decode(x.value, { stream: true });
          var lines = buf.split('\n');
          buf = lines.pop();
          for (var i = 0; i < lines.length; i++) {
            if (!lines[i]) continue;
            if (text) text.push(lines[i]);
            onLine(lines[i], first);
            first = false;
          }
          return pump();
        });
      }
      return pump();
    });
  }

  function dec(v) {
    if (v === null || v === undefined) return '';
    if (typeof v === 'number') return (PP.dic.dict[v - 1] === undefined) ? '' : PP.dic.dict[v - 1];
    return v;
  }
  /* 一行 NDJSON → 页面统一的 {name, __f, __p, __d, fields} 全量字段结构 */
  PP.decodeLine = function (line) {
    var r = JSON.parse(line);
    var fields = { '方案编号': dec(r[1]), '归属': dec(r[2]), '资费类型': dec(r[3]) };
    var keys = PP.dic.keys, fa = r[7] || [];
    for (var i = 0; i < keys.length; i++) {
      var v = fa[i];
      if (v !== null && v !== undefined) fields[keys[i]] = dec(v);
    }
    return { name: dec(r[0]), __f: dec(r[6]),
             __p: (typeof r[4] === 'number') ? r[4] : null,
             __d: dec(r[5]), fields: fields };
  };

  PP.boot = function () {
    if (PP.bootP) return PP.bootP;
    if (!PP.base) PP.base = (window.DATA_BASE || './data/') + 'ppacks/';
    PP.bootP = get('m').then(function (local) {
      if (local && local.text) {
        try { PP.man = JSON.parse(local.text); } catch (e) {}
      }
      return retry(function () {
        return fetch(PP.base + 'manifest.json?_d=' + day(), { cache: 'no-store' });
      }, 3, 400).catch(function (e) {
          /* 离线：沿用本地长效清单，解压后的省包同样从本地长效缓存入站 */
          if (PP.man && PP.man.packs) return null;
          throw e;
        });
    }).then(function (r) {
      if (!r) return null;
      if (!r.ok) throw new Error('manifest HTTP ' + r.status);
      return r.json();
    }).then(function (m) {
      if (!m || !m.packs || !m.dict) {
        if (PP.man && PP.man.packs) return null;   // 离线：沿用本地长效清单
        throw new Error('manifest 格式异常');
      }
      PP.man = m;
      return put('m', { v: m.u, text: JSON.stringify(m) });
    }).then(function () {
      var dv = PP.man.dict.v;
      return get('d:' + dv).then(function (c) {
        if (c && c.text) {
          try { PP.dic = JSON.parse(c.text); } catch (e) { PP.dic = null; }
        }
        if (PP.dic && PP.dic.keys && PP.dic.dict) return;
        return retry(function () {
          return streamGzip(PP.base + '_dict.json.gz?_v=' + encodeURIComponent(dv),
                            function () {}, true).then(function (txt) {
            PP.dic = JSON.parse(txt);
            return put('d:' + dv, { v: dv, text: txt });
          });
        }, 3, 500);
      });
    }).catch(function (e) { PP.bootP = null; throw e; });
    return PP.bootP;
  };

  var renderTimer = 0;
  function throttleRender() {
    if (renderTimer) return;
    renderTimer = setTimeout(function () {
      renderTimer = 0;
      try { window.renderList && window.renderList('q'); } catch (e) {}
    }, 120);
  }
  /* 本地长效缓存命中：分批逐行入站（不联网、不解压，秒开） */
  function feedText(text, seq, feed, p) {
    var lines = text.split('\n'), bucket = [], i = 0;
    function step() {
      if (seq !== PP.seq) return Promise.resolve();
      var end = Math.min(i + 400, lines.length);
      for (; i < end; i++) {
        if (!lines[i] || lines[i].charAt(0) === '{') continue;  // 跳过 header
        try { bucket.push(PP.decodeLine(lines[i])); } catch (e) {}
      }
      if (bucket.length) { feed(bucket, p); bucket = []; }
      if (i < lines.length) return new Promise(function (r) { setTimeout(r, 0); }).then(step);
      return Promise.resolve();
    }
    return step();
  }
  function streamProv(p, seq, feed, onRetry) {
    var meta = PP.man.packs[p];
    if (!meta) return Promise.resolve();
    var v = meta.v;
    return retry(function () {
      /* 重试前先撤掉该省上一轮可能已经部分入站的行，避免重复业务 */
      if (onRetry) onRetry(p);
      var bucket = [];
      return get('p:' + p).then(function (c) {
        if (c && c.v === v && c.text) return feedText(c.text, seq, feed, p);
        return streamGzip(PP.base + p + '.json.gz?_v=' + encodeURIComponent(v), function (line, isHeader) {
          if (seq !== PP.seq || isHeader) return;
          try {
            bucket.push(PP.decodeLine(line));
            if (bucket.length >= 200) { feed(bucket, p); bucket = []; }
          } catch (e) {}
        }, true).then(function (txt) {
          if (bucket.length && seq === PP.seq) feed(bucket, p);
          if (seq === PP.seq) return put('p:' + p, { v: v, text: txt });
        });
      });
    }, 3, 600).then(function () {
      if (seq === PP.seq) PP.done++;
    }).catch(function (e) {
      if (window.console && console.warn) console.warn('[ppack] ' + p + ' 解压失败', e);
      throw e;   /* 不静默丢省：交给批次重试 / 页面兜底 */
    });
  }

  /* 未选省份：全部省包同时流式解压入站；选单省：只解压该省包 */
  PP.apply = function (prov, force) {
    prov = prov || '';
    if (force) { PP.bootP = null; PP.curP = null; PP.curKey = ''; }
    /* 同一目标（全省 / 某省）在加载中或已加载完成时复用同一 Promise，
       避免 setView / setProv / __ensureQuan 重复触发造成同一省包多次下载。 */
    var key = prov || '__all__';
    if (PP.curKey === key && PP.curP) return PP.curP;
    PP.curKey = key;
    PP.curP = PP.boot().then(function () {
      var seq = ++PP.seq;
      var want = prov ? [prov] : Object.keys(PP.man.packs);
      if (prov && !PP.man.packs[prov]) want = [];
      PP.loading = true; PP.done = 0; PP.total = want.length;
      var D = window.D, st = window.state;
      D.qitems = []; D._qReady = true;
      st.q.page = 1; st.q.__sig = null;
      var seen = {}, touched = {};
      function feed(items, p) {
        if (seq !== PP.seq) return;
        touched[p] = 1;
        for (var i = 0; i < items.length; i++) {
          var it = items[i];
          it.__pp = p;
          /* 未选省份时按 __f 全局去重（各省包都含通用业务）；
             选单省时单包内已去重，全部入站不丢数据。 */
          if (prov || !seen[it.__f]) {
            if (!prov) seen[it.__f] = 1;
            it.__i = D.qitems.length;
            D.qitems.push(it);
          }
        }
        st.q.__sig = null;
        throttleRender();
      }
      /* 某个省包重试时撤掉它上一轮可能已部分入站的行，杜绝重复业务 */
      function dropProv(p) {
        if (seq !== PP.seq || !touched[p]) return;
        var keep = [], i, it;
        for (i = 0; i < D.qitems.length; i++) {
          it = D.qitems[i];
          if (it.__pp === p) { if (!prov && it.__f) delete seen[it.__f]; continue; }
          keep.push(it);
        }
        for (i = 0; i < keep.length; i++) keep[i].__i = i;
        D.qitems = keep;
        delete touched[p];
        st.q.__sig = null;
      }
      /* 整批并行；个别省包失败时只重试失败项，最多 3 轮 */
      function runPacks(list, round) {
        var bad = [];
        return Promise.all(list.map(function (p) {
          return streamProv(p, seq, feed, dropProv).catch(function () { bad.push(p); });
        })).then(function () {
          if (bad.length && round < 3 && seq === PP.seq) {
            return new Promise(function (r) { setTimeout(r, 700 * round); })
              .then(function () { return runPacks(bad, round + 1); });
          }
          return bad;
        });
      }
      try { window.renderList && window.renderList('q'); } catch (e) {}
      return runPacks(want, 1).then(function (bad) {
          if (seq !== PP.seq) return D.qitems;
          PP.loading = false;
          PP.failed = bad;
          D._qReady = true;
          if (!D.qitems.length) throw new Error('省份包无可用数据');
          D.stats.quanguo_total = D.qitems.length;
          st.q.__sig = null;
          try {
            window.renderList && window.renderList('q');
            window.__refreshChrome && window.__refreshChrome();
          } catch (e) {}
          return D.qitems;
        });
    }).then(function (v) { return v; }, function (e) {
      PP.curP = null; PP.curKey = ''; throw e;
    });
    return PP.curP;
  };
  PP.setProv = function (v) {
    PP.prov = v || '';
    try {
      var qp = document.getElementById('qProv');
      if (qp && window.setPickText) {
        window.setPickText(qp, PP.prov ? ((window.NAME_MAP && window.NAME_MAP[PP.prov]) || PP.prov)
                                       : '全部省份', '');
      }
    } catch (e) {}
    try { window.state.q.page = 1; window.state.q.__sig = null; } catch (e) {}
    try { window.savePrefs && window.savePrefs(); } catch (e) {}
    if (window.__qP !== undefined) window.__qP = null;
    return window.__ensureQuan ? window.__ensureQuan(false) : Promise.resolve([]);
  };
  PP.status = function () {
    return { prov: PP.prov, loading: PP.loading, done: PP.done, total: PP.total,
             count: (window.D && window.D.qitems ? window.D.qitems.length : 0),
             dict: PP.dic ? PP.dic.dict.length : 0,
             packs: PP.man ? Object.keys(PP.man.packs).length : 0 };
  };
})();
