# -*- coding: utf-8 -*-
"""字段变更「一次性触发」去重（四站共用）。

问题背景
--------
上游资费专区完成一次字段调整后，本软件在随后好几轮抓取里会反复把它判成
一次「字段修改」（橘色），变化历史里连着出现好几条内容完全相同的改动。
实测 2026-12-20 主站：甘肃「IPTV移动高清影视包（融合版）」同一个
26GS201104 → 26GS200701 的字段变动，在 12:35 / 13:25 / 14:40 / 16:54
连续 4 轮被重复记入变化历史；湖北「送4800/3600元话费」同样如此。

成因不止一种，单靠「与上一条完全相同」的护栏挡不住：
  * 同一板块存在同名但方案编号不同的多版本业务，按名称建索引时后者覆盖
    前者，源站返回顺序一抖就被当成 A→B（或 B→A）的字段修改；
  * prev 基线偶尔未落地、或源站回弹到上一版数据，同一 A↔B 状态对反复出现；
  * 重复轮次里往往夹着其它板块的真实变化，整条记录并不「完全相同」。

设计
----
把每一条已写入变化历史的**逐字段差异**登记成无向指纹：

    (板块, 业务名, 字段, min(from,to), max(from,to))

无向是关键：A→B 与其回弹 B→A 属于同一处字段调整，不应再触发第二次。
本轮抓到字段变化时，只要该业务的差异里存在「窗口内没见过的新指纹」，
就判定为一次新的上游改动，照常触发并完整展示；若所有差异字段的指纹都
已登记过，则判定为同一业务改动的重复触发，予以抑制。

指纹不额外落状态文件，而是从已发布的历史摘要 + data/hist/<ts>.json 详情
分片重建：幂等、可回溯、无并发写冲突，且与「用户看到的变化历史」严格一致。
窗口外的旧指纹不再抑制，保证上游真的再次调整（或长期后回调）时仍能触发。
不删除任何已发布历史记录——只保证今后不再重复触发。
"""
import datetime
import json
import os
import re

DEFAULT_WINDOW_HOURS = int(os.getenv("FIELD_CHANGE_DEDUP_HOURS") or "48")

# 明细块里以「业务名」为键的字段，抑制时需要同步清理
_NAME_MAP_KEYS = ("modified_details", "modified_before", "modified_after")
_NAME_LIST_KEYS = ("modified_names",)
_BRIEF_LIST_KEYS = ("modified_list",)


def _norm(v):
    """与 build_site._norm_val / pipeline_common._norm_txt 同口径的值归一。"""
    x = "" if v is None else str(v)
    x = re.sub(r"<br\s*/?>", " ", x, flags=re.I)
    x = re.sub(r"</?p[^>]*>", " ", x, flags=re.I)
    x = re.sub(r"<[^>]*>", "", x)
    x = re.sub(r"&(?:nbsp|amp|lt|gt|quot|#39);", " ", x, flags=re.I)
    return re.sub(r"\s+", " ", x).strip()


def _brief_name(x):
    """modified_list 里是精简对象，取它的业务名（兼容 title/name/id）。"""
    if isinstance(x, str):
        return x
    if isinstance(x, dict):
        for k in ("title", "name", "id", "业务名称"):
            v = x.get(k)
            if v:
                return str(v)
    return ""


def fingerprint(sec, name, field, frm, to):
    """单条字段差异的无向指纹。"""
    a, b = _norm(frm), _norm(to)
    if a > b:
        a, b = b, a
    return "\x1f".join((str(sec), _norm(name), _norm(field), a, b))


def fingerprints_of(sec, name, det):
    """把一个业务的差异列表展开成指纹集合。"""
    out = set()
    if not isinstance(det, list):
        return out
    for row in det:
        if not isinstance(row, dict):
            continue
        f = row.get("field")
        if not f:
            continue
        out.add(fingerprint(sec, name, f, row.get("from"), row.get("to")))
    return out


def _parse_ts(v):
    s = str(v or "")[:19]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.datetime.strptime(s, fmt)
        except Exception:
            pass
    return None


def _collect_from_block(sec, blk, out):
    """从单个板块块（摘要或分片）里登记 modified_details 的指纹。"""
    if not isinstance(blk, dict):
        return
    det = blk.get("modified_details")
    if not isinstance(det, dict):
        return
    for name, rows in det.items():
        out.update(fingerprints_of(sec, name, rows))


def load_ledger(history, hist_dir, ts_file, now, window_hours=None,
                unpack=None):
    """重建「窗口内已触发过的字段变更指纹」集合。

    history   : 历史摘要列表（[{'ts':..., '板块': {...}}, ...]）
    hist_dir  : 详情分片目录（主站 data/hist、子站 <站点>/data/hist）
    ts_file   : ts -> 分片文件名的回调（主站无偏移、子站 +8 小时）
    now       : 本轮时间戳字符串，与 history 里的 ts 同一时钟基准
    window_hours: 抑制窗口，默认 FIELD_CHANGE_DEDUP_HOURS（48 小时）
    unpack    : 分片解码回调（site_compact.unpack_shard），缺省原样使用
    """
    hours = DEFAULT_WINDOW_HOURS if window_hours is None else window_hours
    now_dt = _parse_ts(now)
    cutoff = now_dt - datetime.timedelta(hours=hours) if (now_dt and hours > 0) else None
    out = set()
    scanned = 0
    for rec in (history or []):
        if not isinstance(rec, dict):
            continue
        ts = str(rec.get("ts") or "")
        if cutoff is not None:
            dt = _parse_ts(ts)
            if dt is None or dt < cutoff:
                continue
        scanned += 1
        # 老历史的明细可能还内联在摘要里
        for sec, blk in rec.items():
            if sec not in ("ts", "recovered"):
                _collect_from_block(sec, blk, out)
        # 新历史的明细在分片里
        if not hist_dir or not os.path.isdir(hist_dir):
            continue
        try:
            fn = ts_file(ts)
        except Exception:
            continue
        fp = os.path.join(hist_dir, fn)
        if not os.path.isfile(fp):
            continue
        try:
            with open(fp, encoding="utf-8") as f:
                shard = json.load(f) or {}
            if unpack:
                shard = unpack(shard)
        except Exception:
            continue
        for sec, blk in (shard or {}).items():
            if isinstance(blk, dict):
                _collect_from_block(sec, blk, out)
    return out, scanned


def filter_record(rec, ledger):
    """抑制「同一业务改动的重复触发」，返回 (新记录, 抑制条数, 保留条数)。

    只处理带逐字段明细的条目；没有明细（明细被限量截断、历史遗留）时一律
    保留，遵循「宁可多展示也不能漏报」的既有原则。
    added / removed / restored 属独立变化，不受影响。
    """
    if not isinstance(rec, dict):
        return rec, 0, 0
    out = dict(rec)
    suppressed, kept = 0, 0
    for sec, blk in list(rec.items()):
        if sec in ("ts", "recovered") or not isinstance(blk, dict):
            continue
        det = blk.get("modified_details")
        if not isinstance(det, dict) or not det:
            # 无明细但有 modified：无法判定是否重复，保留
            kept += int(blk.get("modified") or 0)
            continue
        drop = set()
        for name, rows in det.items():
            fps = fingerprints_of(sec, name, rows)
            if not fps:
                continue
            if fps.issubset(ledger):
                drop.add(name)
            else:
                kept += 1
        if not drop:
            continue
        suppressed += len(drop)
        nb = dict(blk)
        nb["modified"] = max(0, int(blk.get("modified") or 0) - len(drop))
        for k in _NAME_MAP_KEYS:
            v = nb.get(k)
            if isinstance(v, dict):
                nb[k] = {n: x for n, x in v.items() if n not in drop}
        for k in _NAME_LIST_KEYS:
            v = nb.get(k)
            if isinstance(v, list):
                nb[k] = [n for n in v if n not in drop]
        for k in _BRIEF_LIST_KEYS:
            v = nb.get(k)
            if isinstance(v, list):
                nb[k] = [x for x in v if _brief_name(x) not in drop]
        if any(nb.get(k) for k in ("added", "removed", "restored", "modified")):
            out[sec] = nb
        else:
            out.pop(sec, None)   # 该板块本轮只剩被抑制的重复改动，不占位
    return out, suppressed, kept


def has_change(rec):
    """记录里是否还有值得写入历史的实质变化。"""
    return any(isinstance(v, dict) and any(v.get(k) for k in
               ("added", "removed", "modified", "restored"))
               for k, v in (rec or {}).items() if k not in ("ts", "recovered"))
