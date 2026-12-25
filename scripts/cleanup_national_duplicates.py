#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""收敛历史中的全国性业务跨省重复变化（回补历史 + 幂等自愈）。

问题：全国性（集团/全网）业务会出现在所有省份的抓取结果里，一旦下架/恢复/
改字段，每个省都各自记一条，变化历史里出现「全国 1 条 + 31 省各 1 条」的
刷屏（如 2026-12-22 12:26:31「互娱0.50元」）。

处理：
  - 全国性业务的变化只保留在 quanguo（全国）板块；
  - 省份板块里同名的全国性变化被移除（含详情分片/日期/精简列表同步清理）；
  - quanguo 板块增加 `<type>_provs: {业务名: [省份key...]}` 记录涉及省份；
  - 全国块缺失时把变化搬到全国块；字段结构升级/合并全网的历史误报记录
    （note=structure_upgraded / merge_quanguo）只剔除全国项，不再搬进全国页。

用法：
    python3 scripts/cleanup_national_duplicates.py --dry-run
    python3 scripts/cleanup_national_duplicates.py --apply [--site mobile]
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipelines"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from site_compact import unpack_shard, pack_shard  # noqa: E402
from national_items import (  # noqa: E402
    TYPES, SECTION_KEYS, ARTIFACT_NOTES, ARTIFACT_RESTORE_MIN, PROVINCE_CN,
    is_national_item, names_in_block_marked_national, add_prov_to_qblock,
    _strip_name_from_lists, _move_payload, _brief_name, _block_has_change,
    name_has_local_evidence,
)

SITES = {
    "mobile": ("", 0),
    "unicom": ("lt", 8),
    "telecom": ("dx", 8),
    "gb": ("gd", 8),
}


def _load(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _dump(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def _hist_file(ts, shift=0):
    import datetime
    import re
    s = str(ts or "")[:19]
    try:
        dt = datetime.datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
        if shift:
            s = (dt + datetime.timedelta(hours=shift)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        pass
    return re.sub(r"[^0-9A-Za-z]", "-", s) + ".json"


def _quanguo_catalog_names(data_dir):
    """当前全国目录里的全国性业务名称（按全国标识过滤）。"""
    fp = os.path.join(data_dir, "quanguo.json")
    raw = _load(fp)
    if not isinstance(raw, dict):
        return set()
    try:
        from build_prov_packs import dec_v3
        items = dec_v3(raw)
    except Exception:
        items = raw.get("items") or []
    out = set()
    for it in items or []:
        if is_national_item(it):
            n = it.get("name") or it.get("title") or ""
            if n:
                out.add(str(n))
    return out


def _quanguo_history_names(history):
    out = set()
    for rec in history or []:
        if not isinstance(rec, dict):
            continue
        q = rec.get("quanguo")
        if not isinstance(q, dict):
            continue
        for t in TYPES:
            for n in (q.get(t + "_names") or []):
                if isinstance(n, str) and n:
                    out.add(n)
        for k, v in q.items():
            if k.endswith("_names") and isinstance(v, list):
                out.update(x for x in v if isinstance(x, str) and x)
    return out


def _q_type_of(qblock, name):
    if not isinstance(qblock, dict):
        return ""
    for t in TYPES:
        if name in (qblock.get(t + "_names") or []):
            return t
    return ""


def _scan_dir_marked(data_dir):
    """预扫描全部历史分片里带全国标识的业务名，避免多轮收敛。"""
    out = set()
    hd = os.path.join(data_dir, "hist")
    if not os.path.isdir(hd):
        return out
    for fn in os.listdir(hd):
        if not fn.endswith(".json"):
            continue
        raw = _load(os.path.join(hd, fn))
        if raw is None:
            continue
        try:
            shard = unpack_shard(raw)
        except Exception:
            continue
        out |= _scan_shard_marked(shard)
    return out


def _scan_shard_marked(shard):
    out = set()
    if not isinstance(shard, dict):
        return out
    for sec, blk in shard.items():
        if sec in ("ts", "recovered"):
            continue
        out |= names_in_block_marked_national(blk)
    return out


def _scan_rec_marked(rec):
    out = set()
    if not isinstance(rec, dict):
        return out
    for sec, blk in rec.items():
        if sec in ("ts", "recovered"):
            continue
        out |= names_in_block_marked_national(blk)
    return out


def process_record(rec, shard, nat_base, verbose=False):
    """处理单条记录（摘要 + 分片），返回 (rec, shard, stats, changed)。"""
    stats = {"moved": 0, "artifact_dropped": 0, "provs": 0}
    changed = False
    if not isinstance(rec, dict):
        return rec, shard, stats, False
    if shard is not None and not isinstance(shard, dict):
        shard = {}

    # 本记录里由标识命中的全国名（详情/分片里带 JT/000 等）
    nat = set(nat_base or ())
    nat |= _scan_rec_marked(rec)
    nat |= _scan_shard_marked(shard)

    q = rec.get("quanguo")
    if not isinstance(q, dict):
        q = None
    if q:
        for t in TYPES:
            for n in (q.get(t + "_names") or []):
                if isinstance(n, str) and n:
                    nat.add(n)
    if not nat:
        return rec, shard, stats, False

    sq = shard.get("quanguo") if isinstance(shard, dict) else None
    if not isinstance(sq, dict):
        sq = None

    for sec in list(rec.keys()):
        if sec in ("ts", "recovered", "quanguo"):
            continue
        block = rec.get(sec)
        if not isinstance(block, dict):
            continue
        if sec not in SECTION_KEYS and not any(k.endswith("_names") for k in block):
            continue
        artifact_note = str(block.get("note") or "") in ARTIFACT_NOTES
        sblock = shard.get(sec) if isinstance(shard, dict) else None
        if not isinstance(sblock, dict):
            sblock = None
        touched = False
        touched_prov = set()
        for typ in TYPES:
            names = [n for n in (block.get(typ + "_names") or [])
                     if isinstance(n, str) and n in nat and
                     not name_has_local_evidence((block, sblock), n)]
            if not names:
                continue
            touched = True
            uniq = list(dict.fromkeys(names))
            block[typ] = max(0, int(block.get(typ) or 0) - len(names))
            bulk_restore = (typ == "restored" and
                            (len(names) >= ARTIFACT_RESTORE_MIN or
                             int(block.get(typ) or 0) >= ARTIFACT_RESTORE_MIN))
            if artifact_note and bulk_restore:
                _strip_name_from_lists(block, typ, set(uniq))
                if sblock:
                    _strip_name_from_lists(sblock, typ, set(uniq))
                stats["artifact_dropped"] += len(uniq)
                changed = True
                continue
            if q is None:
                q = {}
                rec["quanguo"] = q
            if str(q.get("note") or "") == "baseline":
                q.pop("note", None)
            for n in uniq:
                # 全国块已有该业务时，归入全国块已有类型；否则按当前类型新建
                target = _q_type_of(q, n) or typ
                if target == typ:
                    names_list = q.get(typ + "_names")
                    if not isinstance(names_list, list):
                        names_list = []
                        q[typ + "_names"] = names_list
                    if n not in names_list:
                        names_list.append(n)
                        q[typ] = int(q.get(typ) or 0) + 1
                    # 先搬详情再剔除，否则省份块里的快照会被提前删掉
                    _move_payload(block, q, typ, {n})
                    if sblock:
                        if sq is None:
                            sq = {}
                            shard["quanguo"] = sq
                        _move_payload(sblock, sq, typ, {n})
                add_prov_to_qblock(q, target, n, sec)
                stats["provs"] += 1
                stats["moved"] += 1
            _strip_name_from_lists(block, typ, set(uniq))
            if sblock:
                _strip_name_from_lists(sblock, typ, set(uniq))
            changed = True
        touched_prov.add(sec)
        if touched and not any(int(block.get(t) or 0) for t in TYPES) \
                and not block.get("shifted"):
            note = str(block.get("note") or "")
            if not note or note in ARTIFACT_NOTES:
                rec.pop(sec, None)
                if isinstance(shard, dict) and isinstance(shard.get(sec), dict) and not shard[sec]:
                    shard.pop(sec, None)
        elif touched and sblock is not None and not sblock:
            shard.pop(sec, None)

    return rec, shard, stats, changed


def process_site(site, apply=False, verbose=False):
    sub, shift = SITES[site]
    data_dir = os.path.join(ROOT, sub, "data") if sub else os.path.join(ROOT, "data")
    hist_path = os.path.join(data_dir, "history.json")
    hist = _load(hist_path)
    if not isinstance(hist, list):
        print("[%s] history.json 不可读，跳过" % site)
        return {"changed_records": 0, "removed_records": 0, "moved": 0, "provs": 0}

    nat = _quanguo_catalog_names(data_dir)
    nat |= _quanguo_history_names(hist)
    nat |= _scan_dir_marked(data_dir)
    print("[%s] 全国性业务名称基线 %d 个，历史 %d 条" % (site, len(nat), len(hist)))

    out, total = [], {"changed_records": 0, "removed_records": 0,
                      "moved": 0, "artifact_dropped": 0, "provs": 0}
    for rec in hist:
        if not isinstance(rec, dict) or not rec.get("ts"):
            out.append(rec)
            continue
        ts = rec["ts"]
        shard_path = os.path.join(data_dir, "hist", _hist_file(ts, shift))
        raw_shard = _load(shard_path) if os.path.isfile(shard_path) else None
        had_shard = raw_shard is not None
        shard = unpack_shard(raw_shard) if raw_shard is not None else None
        orig_shard_dump = json.dumps(shard, ensure_ascii=False, sort_keys=True) \
            if isinstance(shard, dict) else None

        rec2, shard2, st, changed = process_record(rec, shard, nat, verbose)
        if changed:
            total["changed_records"] += 1
            total["moved"] += st["moved"]
            total["artifact_dropped"] += st["artifact_dropped"]
            total["provs"] += st["provs"]
            if verbose:
                print("  [%s] %s 收敛全国项 %d（省登记 %d，误报剔除 %d）"
                      % (site, ts, st["moved"], st["provs"], st["artifact_dropped"]))
            # 记录清空则整条移除
            alive = any(isinstance(v, dict) and _block_has_change(v)
                        for k, v in rec2.items() if k not in ("ts", "recovered"))
            if not alive and not rec2.get("recovered"):
                total["removed_records"] += 1
                if verbose:
                    print("  [%s] %s 清理后无有效变化，移除该条记录" % (site, ts))
                if apply and had_shard and os.path.isfile(shard_path):
                    try:
                        os.remove(shard_path)
                    except OSError:
                        pass
                continue
            if apply:
                new_dump = json.dumps(shard2, ensure_ascii=False, sort_keys=True) \
                    if isinstance(shard2, dict) else None
                if had_shard and new_dump != orig_shard_dump:
                    payload = pack_shard(shard2) if shard2 else {}
                    _dump(shard_path, payload)
                elif not had_shard and shard2:
                    payload = pack_shard(shard2)
                    _dump(shard_path, payload)
        out.append(rec2)

    if apply and (total["changed_records"] or total["removed_records"]):
        _dump(hist_path, out)
        # 刷新历史版本指纹
        vp = os.path.join(data_dir, "history_version.json")
        if os.path.isfile(vp):
            last_ts = ""
            for r in out:
                t = str((r or {}).get("ts") or "")
                if t > last_ts:
                    last_ts = t
            _dump(vp, {"count": len(out), "last_ts": last_ts})
        # 主站最近 7 天摘要随全量历史一起刷新
        rp = os.path.join(data_dir, "history_recent.json")
        if os.path.isfile(rp):
            import datetime
            newest = str(out[-1].get("ts") or "") if out else ""
            cutoff = ""
            try:
                dt = datetime.datetime.strptime(newest[:19], "%Y-%m-%d %H:%M:%S")
                cutoff = (dt - datetime.timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
            except Exception:
                cutoff = ""
            recent = [r for r in out if cutoff and str(r.get("ts") or "") >= cutoff]
            if len(recent) < 30:
                recent = out[-30:]
            _dump(rp, recent)
    print("[%s] 受影响记录 %d，移除记录 %d，收敛全国项 %d（省登记 %d，历史误报剔除 %d）"
          % (site, total["changed_records"], total["removed_records"],
             total["moved"], total["provs"], total["artifact_dropped"]))
    return total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default="", help="只处理指定站点（mobile/unicom/telecom/gb）")
    ap.add_argument("--apply", action="store_true", help="写回文件；缺省只报告")
    ap.add_argument("--dry-run", action="store_true", help="与缺省一致，只报告不写")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    apply = bool(args.apply) and not args.dry_run
    sites = [args.site] if args.site else list(SITES)
    for s in sites:
        if s not in SITES:
            print("未知站点: %s" % s)
            return 2
        process_site(s, apply=apply, verbose=args.verbose)
    if not apply:
        print("（dry-run：未写入任何文件，加 --apply 执行）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
