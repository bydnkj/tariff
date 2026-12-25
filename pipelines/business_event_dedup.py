#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""变化历史「业务事件」去重：同一业务在同一类标签里一生只记一次。

问题：已下线业务在后续抓取轮次里又被判一次下架，于是变化历史里
两条（甚至多条）记录都挂着同一个业务的「下架」标签；新增 / 修改 /
恢复标签也有同样的重复，用户翻历史时看到同一业务反复刷屏。

口径（与前端 __normHist 的 histDedupEvents 完全一致）：
  - 台账键 = (板块 key, 标签类型, 业务名)，标签类型 ∈ added/removed/modified/restored；
  - 按时间升序遍历全部历史，只保留该键第一次出现的记录；
  - 不同标签之间互不干扰：added → removed 是真实生命周期，两条都保留；
  - 删除某个业务事件时，同步清理该标签下的 details / dates / provs / list /
    before / after 等载荷，并把该标签计数改成剩余业务名条数；
  - 清理后整条记录没有任何变化则丢弃（与 clean_all_zero_records 口径一致），
    带 note（baseline / structure_upgraded）或 recovered 的记录保留。

纯函数、不读写文件，供生成端（build_site / pipeline_common）、
幂等自愈脚本（dedup_history_business.py）与回归测试复用。
"""
import json

TYPES = ("added", "removed", "modified", "restored")
SKIP_SECTIONS = ("ts", "recovered")


def _strip_payload(blk, t, name):
    """删掉某标签下以业务名为键/元素的载荷，不动 <t>_names 与计数 <t>。"""
    pref = t + "_"
    for k in list(blk.keys()):
        if not k.startswith(pref):
            continue
        v = blk[k]
        if isinstance(v, dict):
            if name in v:
                del v[name]
        elif isinstance(v, list):
            blk[k] = [x for x in v if not (
                (isinstance(x, str) and x == name)
                or (isinstance(x, dict) and (x.get("name") or x.get("title")) == name)
            )]


def _block_has_change(blk):
    if not isinstance(blk, dict):
        return False
    for t in TYPES:
        names = blk.get(t + "_names")
        if isinstance(names, list) and names:
            return True
    return False


def dedup_history_events(history, drop_empty=True):
    """按 (板块, 标签, 业务名) 全量去重，返回 (新历史, 统计)。

    history: list[dict]，按 ts 升序（内部仍显式排序，保证「首次」口径稳定）。
    """
    recs = [r for r in (history or []) if isinstance(r, dict)]
    recs.sort(key=lambda r: str(r.get("ts") or ""))
    seen = set()
    out = []
    stats = {"records": len(recs), "changed_records": 0,
             "removed_events": 0, "dropped_records": 0}
    for rec in recs:
        changed = False
        # 浅拷贝外层，深拷贝板块，避免污染调用方持有的原始对象
        rec2 = dict(rec)
        for sec, blk in list(rec.items()):
            if sec in SKIP_SECTIONS or not isinstance(blk, dict):
                continue
            blk2 = json.loads(json.dumps(blk, ensure_ascii=False))
            rec2[sec] = blk2
            for t in TYPES:
                names = blk2.get(t + "_names")
                # 计数一律对齐业务名条数（含历史里「有计数无名称」的噪声遗留），
                # 这样去重后摘要、分片与前端 pills 口径完全一致。
                if t in blk2 and isinstance(blk2[t], (int, float)):
                    want = len(names) if isinstance(names, list) else 0
                    if blk2[t] != want:
                        blk2[t] = want
                        changed = True
                if not isinstance(names, list) or not names:
                    continue
                keep, local, drop_payload = [], set(), set()
                for n in names:
                    # 先判本记录内重复：只在列表里跳过，绝不能加进 drop_payload，
                    # 否则会把刚保留的业务名对应的详情/日期/省份载荷一起删掉。
                    if n in local:
                        stats["removed_events"] += 1
                        continue
                    key = (sec, t, n)
                    if key in seen:
                        drop_payload.add(n)
                        stats["removed_events"] += 1
                    else:
                        local.add(n)
                        seen.add(key)
                        keep.append(n)
                if len(keep) != len(names):
                    blk2[t + "_names"] = keep
                    changed = True
                for n in drop_payload:
                    _strip_payload(blk2, t, n)
                if t in blk2 and isinstance(blk2[t], (int, float)) and blk2[t] != len(keep):
                    blk2[t] = len(keep)
                    changed = True
        if changed:
            stats["changed_records"] += 1
        alive = any(_block_has_change(v) for k, v in rec2.items()
                    if k not in SKIP_SECTIONS)
        keep_note = any(isinstance(v, dict) and v.get("note")
                        for k, v in rec2.items() if k not in SKIP_SECTIONS)
        if drop_empty and not alive and not keep_note and not rec2.get("recovered"):
            stats["dropped_records"] += 1
            continue
        out.append(rec2)
    return out, stats


def event_ledger(history):
    """已有历史里的全部业务事件台账（生成端可用于前置过滤）。"""
    led = set()
    for rec in history or []:
        if not isinstance(rec, dict):
            continue
        for sec, blk in rec.items():
            if sec in SKIP_SECTIONS or not isinstance(blk, dict):
                continue
            for t in TYPES:
                for n in (blk.get(t + "_names") or []):
                    led.add((sec, t, n))
    return led


def strip_events_from_shard(shard, events):
    """从历史详情分片里删掉 events={(sec, type, name)} 对应的载荷。

    分片结构：{sec: {"<type>_details": {biz: snap}, ...}}；
    dates / provs / list 等若在分片里也一并处理（按前缀匹配）。
    """
    if not isinstance(shard, dict) or not events:
        return shard, 0
    by_sec = {}
    for sec, t, name in events:
        by_sec.setdefault(sec, set()).add((t, name))
    removed = 0
    for sec, pairs in by_sec.items():
        blk = shard.get(sec)
        if not isinstance(blk, dict):
            continue
        for t, name in pairs:
            pref = t + "_"
            for k in list(blk.keys()):
                if not k.startswith(pref):
                    continue
                v = blk[k]
                if isinstance(v, dict) and name in v:
                    del v[name]
                    removed += 1
                elif isinstance(v, list):
                    nv = [x for x in v if not (
                        (isinstance(x, str) and x == name)
                        or (isinstance(x, dict) and (x.get("name") or x.get("title")) == name)
                    )]
                    if len(nv) != len(v):
                        blk[k] = nv
                        removed += 1
    return shard, removed
