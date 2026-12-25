/* site-bundle.zip 轻量流式解压器（页面与 Service Worker 共用）
   参考 tc 的「构建哈希指纹 + 本地框架包」思路：
   - site-bundle.zip 由 scripts/build_site_bundle.py 确定性生成，
     内含主站与 lt/dx/gd 三个子站的整体框架 + 核心数据；
   - 本模块只做 ZIP 中心目录解析 + 逐条目 DecompressionStream('deflate-raw')
     流式解压，解压结果逐条交给调用方写入长效 CacheStorage，
     不依赖第三方库、不等整包解压完就开始落盘；
   - 兼容 Chrome / Edge / Safari 16.4+ / Firefox 113+；
     不支持 deflate-raw 时返回可用标志 false，由调用方回退逐文件预缓存。 */
(function (root) {
  'use strict';
  var EOCD = 0x06054b50, CDR = 0x02014b50, LDR = 0x04034b50;
  var decoder = new TextDecoder('utf-8');

  function u16(dv, p) { return dv.getUint16(p, true); }
  function u32(dv, p) { return dv.getUint32(p, true); }

  function findEocd(dv) {
    var min = Math.max(0, dv.byteLength - 65557);
    for (var p = dv.byteLength - 22; p >= min; p--) {
      if (u32(dv, p) === EOCD) return p;
    }
    return -1;
  }

  /* 解析中心目录，返回 [{path, method, compressedSize, offset}] */
  function entries(bytes) {
    var dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    var eocd = findEocd(dv);
    if (eocd < 0) throw new Error('ZIP EOCD 缺失');
    var count = u16(dv, eocd + 10);
    var cdOff = u32(dv, eocd + 16);
    var out = [], p = cdOff;
    for (var i = 0; i < count; i++) {
      if (p + 46 > dv.byteLength || u32(dv, p) !== CDR) break;
      var method = u16(dv, p + 10);
      var size = u32(dv, p + 20);
      var nameLen = u16(dv, p + 28);
      var extraLen = u16(dv, p + 30);
      var commentLen = u16(dv, p + 32);
      var localOff = u32(dv, p + 42);
      var name = decoder.decode(bytes.subarray(p + 46, p + 46 + nameLen));
      out.push({ path: name, method: method, size: size, offset: localOff });
      p += 46 + nameLen + extraLen + commentLen;
    }
    return out;
  }

  function concatChunks(chunks) {
    var len = 0, i;
    for (i = 0; i < chunks.length; i++) len += chunks[i].length;
    var buf = new Uint8Array(len), off = 0;
    for (i = 0; i < chunks.length; i++) { buf.set(chunks[i], off); off += chunks[i].length; }
    return buf;
  }

  function inflateRaw(bytes) {
    if (typeof DecompressionStream !== 'function' || typeof Blob !== 'function' || !Blob.prototype.stream) {
      return Promise.reject(new Error('DecompressionStream(deflate-raw) 不可用'));
    }
    var stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('deflate-raw'));
    var reader = stream.getReader(), chunks = [];
    function pump() {
      return reader.read().then(function (r) {
        if (r.done) return concatChunks(chunks);
        chunks.push(r.value);
        return pump();
      });
    }
    return pump();
  }

  /* 逐条目流式解压并回调 onFile({path, bytes})；任一失败抛出，由调用方降级 */
  async function extract(bytes, onFile, filter) {
    var dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    var list = entries(bytes);
    for (var i = 0; i < list.length; i++) {
      var e = list[i];
      if (filter && !filter(e.path)) continue;
      if (e.offset + 30 > dv.byteLength || u32(dv, e.offset) !== LDR) continue;
      var nameLen = u16(dv, e.offset + 26);
      var extraLen = u16(dv, e.offset + 28);
      var start = e.offset + 30 + nameLen + extraLen;
      var raw = bytes.subarray(start, start + e.size);
      var out;
      if (e.method === 0) out = raw;
      else if (e.method === 8) out = await inflateRaw(raw);
      else continue;
      await onFile({ path: e.path, bytes: out });
    }
    return list.length;
  }

  root.__tariffUnzip = {
    supported: typeof DecompressionStream === 'function',
    entries: entries,
    extract: extract
  };
})(typeof self !== 'undefined' ? self : window);
