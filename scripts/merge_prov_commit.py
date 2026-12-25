#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""分省分散抓取：单板块产物「增量合并提交」。

背景：四运营商每省一个独立定时抓取任务（.github/workflows/prov-*.yml），
129 个任务在同一 2 小时节拍窗口内并行运行。原整站工作流用
`git reset --hard FETCH_HEAD` + 整目录替换提交，在并行下会互相覆盖：
后提交的省份把启动时 checkout 的旧副本写回，抹掉别的省刚抓到的数据。

本脚本只写入「本板块」的产物，并对共享文件做字段级 / 记录级合并：
  - <scope>.json              直接覆盖（本板块独立文件，天然不冲突）
  - latest.json               sections 按 section 更新、prov_stats 按 key 更新
  - history.json              只并入本轮新增记录（按 ts 去重、保序、截断 240）
  - hist/<ts>.json            只补齐新增分片，绝不删除已有分片
  - _miss.json                按板块键合并（其余省份状态保留）
  - updates/                  每个任务把本板块最新数据并入当天增量包
  - pipelines/mobile/snapshots/<scope>.json  主站本轮新快照（必须入库）
任何一次 push 冲突都会重新对齐线上最新数据再合并，最多重试 8 次。

用法:
  python3 scripts/merge_prov_commit.py --site mobile --scope beijing \
      --built _site/data --start-file /tmp/prov_start
  python3 scripts/merge_prov_commit.py --site unicom --scope beijing \
      --built lt/data --start-file /tmp/prov_start
"""
import argparse
import datetime
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipelines"))
from pipeline_common import classify_restored_history, migrate_restored_shard  # noqa: E402
from national_items import (national_names_from_items,
                            names_in_block_marked_national,
                            route_national_record)  # noqa: E402

try:
    from site_compact import unpack_obj as _unpack_obj
except Exception:  # pragma: no cover - 兼容单测替换 ROOT 的场景
    _unpack_obj = lambda x: x

SITES = {
    # site: (仓库内数据目录, 时间格式时区偏移小时, 主站?)
    "mobile": ("data", 8, True),
    "unicom": ("lt/data", 0, False),
    "telecom": ("dx/data", 0, False),
    "gb": ("gd/data", 0, False),
}

HISTORY_LIMIT = 240
ART = "/tmp/prov_merge_art"

# 同一轮分省抓取里，各省上报的「纯全国性业务变化」记录要合并成一条，
# 否则 31 个省各写一条全国板块记录，全国栏照样刷屏。
NATIONAL_MERGE_WINDOW = 12 * 3600
_SKIP_SHARDS = set()      # 已被合并进旧记录的 ts 对应分片，merge_shards 不再落盘


def _parse_ts(ts):
    try:
        return datetime.datetime.strptime(str(ts or "")[:19], "%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def _has_change_nums(block):
    return any(int(block.get(t) or 0) for t in ("added", "removed", "modified", "restored"))


def _quanguo_only(rec):
    """记录是否只包含全国板块的有效变化（省份块为空或无变化）。"""
    if not isinstance(rec, dict):
        return False
    qb = rec.get("quanguo")
    if not isinstance(qb, dict) or not _has_change_nums(qb):
        return False
    for k, v in rec.items():
        if k in ("ts", "quanguo"):
            continue
        if isinstance(v, dict) and (_has_change_nums(v) or v.get("note")):
            return False
    return True


def _quanguo_sig(rec):
    """全国变化签名：忽略 *_provs 登记，只看业务名/计数/明细本身。"""
    qb = (rec or {}).get("quanguo") if isinstance(rec, dict) else None
    if not isinstance(qb, dict):
        return ""
    return json.dumps({k: v for k, v in qb.items() if not k.endswith("_provs")},
                      ensure_ascii=False, sort_keys=True)


def _merge_provs_into(target, src):
    """把 src 全国块里的 *_provs 省份登记并入 target（去重保序）。"""
    tq = target.get("quanguo")
    sq = (src or {}).get("quanguo")
    if not isinstance(tq, dict) or not isinstance(sq, dict):
        return
    for k, v in sq.items():
        if not k.endswith("_provs") or not isinstance(v, dict):
            continue
        tm = tq.get(k)
        if not isinstance(tm, dict):
            tm = {}
            tq[k] = tm
        for name, provs in v.items():
            if not isinstance(provs, list):
                continue
            cur = tm.get(name)
            if not isinstance(cur, list):
                cur = []
                tm[name] = cur
            for p in provs:
                if p not in cur:
                    cur.append(p)


def _shard_name(ts):
    return re.sub(r"[^0-9A-Za-z]", "-", str(ts or "")) + ".json"


def _national_baseline(data_dir, recs=()):
    """全国性业务名基线：全国目录 + 记录里带集团标识的详情名。"""
    names = set()
    p = os.path.join(data_dir, "quanguo.json")
    try:
        j = read_json(p)
        if isinstance(j, dict):
            j = _unpack_obj(j)
            names |= national_names_from_items(j.get("items") or [])
    except Exception:
        pass
    for r in recs:
        if not isinstance(r, dict):
            continue
        for sec, blk in r.items():
            if sec in ("ts", "quanguo"):
                continue
            if isinstance(blk, dict):
                names |= names_in_block_marked_national(blk)
        qb = r.get("quanguo")
        if isinstance(qb, dict):
            names |= names_in_block_marked_national(qb)
    return names


def _route_fresh(rec, nat_base):
    """旧版分省产物兜底：并入前再把省栏里的全国性变化收敛到全国栏。"""
    if not isinstance(rec, dict):
        return rec
    nat = set(nat_base or ())
    if not nat:
        return rec
    qb = rec.get("quanguo")
    if isinstance(qb, dict):
        for t in ("added", "removed", "modified", "restored"):
            for n in (qb.get(t + "_names") or []):
                if isinstance(n, str) and n:
                    nat.add(n)
    out, _st = route_national_record(rec, nat)
    if not _has_change_nums(out.get("quanguo") or {}) and not any(
            isinstance(v, dict) and _has_change_nums(v) for k, v in out.items() if k != "ts"):
        return None
    return out


def merge_history(data_dir):
    """只把「本轮新增」的历史记录并入线上 history（按 ts 去重、保序、截断）。"""
    global _SKIP_SHARDS
    _SKIP_SHARDS = set()
    base = git_show(os.path.join(os.path.relpath(data_dir, ROOT), "history.json")) or []
    online_path = os.path.join(data_dir, "history.json")
    online = read_json(online_path) or []
    built = read_json(os.path.join(ART, "history.json")) or []
    if not isinstance(base, list):
        base = []
    if not isinstance(online, list):
        online = []
    if not isinstance(built, list):
        built = []

    base_ts = {str(r.get("ts") or "") for r in base if isinstance(r, dict)}
    # 管线「本轮变化与上一条完全相同」时不 append，只把上一条的 ts 推进；
    # 这时 built 长度与 base 相同，且只有最后一条内容签名相同。用全库内容
    # 签名集合会把「不同轮次恰好相同的真实变化」误判为重跑而永久丢弃
    # （例如连续两轮同为新增 1 条），故必须同时满足这两个条件才抑制。
    last_sig = hist_sig(base[-1]) if base and isinstance(base[-1], dict) else None
    ts_only_roll = len(built) <= len(base)
    fresh = []
    for r in built:
        if not isinstance(r, dict):
            continue
        ts = str(r.get("ts") or "")
        if ts in base_ts:
            continue
        if ts_only_roll and hist_sig(r) == last_sig:
            continue
        fresh.append(r)
        base_ts.add(ts)

    nat_base = _national_baseline(data_dir, fresh)
    if nat_base:
        routed = []
        for r in fresh:
            rr = _route_fresh(r, nat_base)
            if rr is not None:
                routed.append(rr)
        fresh = routed

    online_ts = {str(r.get("ts") or "") for r in online if isinstance(r, dict)}
    added = 0
    for r in fresh:
        ts = str(r.get("ts") or "")
        if ts in online_ts:
            continue
        # 同一轮各省上报的同一条全国性变化：并入已有全国记录，只累加省份登记，
        # 不再追加重复记录（连带跳过它的详情分片，避免自愈时被重新恢复）。
        if _quanguo_only(r):
            rdt = _parse_ts(ts)
            sig = _quanguo_sig(r)
            target = None
            for old in reversed(online):
                if not _quanguo_only(old) or _quanguo_sig(old) != sig:
                    continue
                odt = _parse_ts(old.get("ts"))
                if rdt and odt and abs((rdt - odt).total_seconds()) > NATIONAL_MERGE_WINDOW:
                    continue
                target = old
                break
            if target is not None:
                _merge_provs_into(target, r)
                online_ts.add(ts)
                _SKIP_SHARDS.add(_shard_name(ts))
                continue
        online.append(r)
        online_ts.add(ts)
        added += 1
    online.sort(key=lambda r: str(r.get("ts") or "") if isinstance(r, dict) else "")
    online = online[-HISTORY_LIMIT:]
    # __V27_ROUND_RESTORED：入库前兜底改判，旧版分省产物也不会把补录算成新增
    classify_restored_history(online)
    write_json(online_path, online)
    return added, len(online)


def merge_shards(data_dir):
    """只补齐新增分片，绝不删除已有分片（历史详情不能被并行轮次抹掉）。"""
    src = os.path.join(ART, "hist")
    dst = os.path.join(data_dir, "hist")
    os.makedirs(dst, exist_ok=True)
    online = read_json(os.path.join(data_dir, "history.json")) or []
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    from round_history import shard_name
    from site_compact import pack_shard, unpack_shard
    shift = 0 if data_dir == "data" else 8
    fn_to_rec = {shard_name(str(r.get("ts") or ""), shift): r
                 for r in online if isinstance(r, dict) and r.get("ts")}
    out = []
    for fn in sorted(os.listdir(src)):
        if fn in _SKIP_SHARDS:
            continue
        s, d = os.path.join(src, fn), os.path.join(dst, fn)
        if os.path.exists(d):
            continue
        rec = fn_to_rec.get(fn)
        if rec:
            sh = unpack_shard(read_json(s, {}) or {}) or {}
            if migrate_restored_shard(sh, rec):
                write_json(d, pack_shard(sh))
                out.append(os.path.join(os.path.relpath(d, ROOT)))
                continue
        shutil.copyfile(s, d)
        out.append(os.path.join(os.path.relpath(d, ROOT)))
    return out


def run(args, cwd=ROOT, check=True):
    r = subprocess.run(args, cwd=cwd, text=True, capture_output=True)
    if check and r.returncode:
        raise RuntimeError("命令失败 %s: %s" % (" ".join(args), (r.stderr or r.stdout)[-600:]))
    return r


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def git_show(rel):
    r = run(["git", "show", "HEAD:" + rel], check=False)
    if r.returncode:
        return None
    try:
        return json.loads(r.stdout)
    except Exception:
        return None


def now_str(offset_hours):
    tz = datetime.timezone(datetime.timedelta(hours=offset_hours))
    return datetime.datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")


def hist_sig(rec):
    """时间戳不参与比较：同一批变化重跑只推进 ts，不应追加重复记录。"""
    return json.dumps({k: v for k, v in (rec or {}).items() if k != "ts"},
                      ensure_ascii=False, sort_keys=True)


def collect_art(built, scope, start_ts, is_mobile=False):
    """把本轮产物拷到 /tmp（后续 git reset --hard 会清掉工作区产物）。"""
    shutil.rmtree(ART, ignore_errors=True)
    os.makedirs(ART, exist_ok=True)
    got = {}

    p = os.path.join(built, scope + ".json")
    if not os.path.isfile(p):
        raise RuntimeError("本板块产物缺失: %s" % p)
    data = read_json(p)
    if not isinstance(data, dict) or not (data.get("items") or []):
        raise RuntimeError("本板块产物为空或格式异常（拒绝用空数据覆盖线上）: %s" % p)
    shutil.copyfile(p, os.path.join(ART, scope + ".json"))
    got["items"] = len(data.get("items") or [])

    for name in ("latest.json", "history.json", "history_recent.json", "_miss.json"):
        q = os.path.join(built, name)
        if os.path.isfile(q):
            shutil.copyfile(q, os.path.join(ART, name))
            got[name] = os.path.getsize(q)

    # 本轮新写的历史详情分片（mtime >= 抓取开始时间），只增不删
    shards = []
    hd = os.path.join(built, "hist")
    if os.path.isdir(hd):
        for fn in os.listdir(hd):
            if not fn.endswith(".json"):
                continue
            fp = os.path.join(hd, fn)
            if os.path.getmtime(fp) + 1 >= start_ts:
                shards.append(fn)
    sd = os.path.join(ART, "hist")
    os.makedirs(sd, exist_ok=True)
    for fn in shards:
        shutil.copyfile(os.path.join(hd, fn), os.path.join(sd, fn))
    got["shards"] = len(shards)

    # 主站新快照：fetch job 把本轮快照作为 _snapshot.json 放进产物 artifact。
    # commit job 是新 checkout，仓库里的快照是旧版本，绝不能按 mtime 去猜。
    # 该快照必须随本板块提交，否则下一轮时间倒退保护会一直保留旧数据。
    if is_mobile:
        sp = os.path.join(built, "_snapshot.json")
        if not os.path.isfile(sp) or os.path.getsize(sp) == 0:
            raise RuntimeError("主站本轮快照未随产物上传（_snapshot.json 缺失）")
        shutil.copyfile(sp, os.path.join(ART, "_snapshot.json"))
        got["snapshot"] = os.path.getsize(sp)
    return got


def merge_latest(data_dir, scope, offset_hours):
    """字段级合并 latest.json：只更新本板块条目，其余省份原样保留。"""
    online = read_json(os.path.join(data_dir, "latest.json")) or {}
    built = read_json(os.path.join(ART, "latest.json")) or {}
    if not online:
        online = dict(built)

    b_sec = None
    for s in (built.get("sections") or []):
        if isinstance(s, dict) and s.get("section") == scope:
            b_sec = s
            break
    if b_sec:
        secs = [s for s in (online.get("sections") or []) if isinstance(s, dict)]
        secs = [s for s in secs if s.get("section") != scope]
        secs.append(b_sec)
        # 保持原有排序习惯：quanguo 最前、hunan 次之、其余按键名
        secs.sort(key=lambda s: (0, "") if s.get("section") == "quanguo" else
                  (1, "") if s.get("section") == "hunan" else (2, str(s.get("section") or "")))
        online["sections"] = secs

    b_stats = (built.get("prov_stats") or {}).get(scope)
    if b_stats is not None:
        ps = dict(online.get("prov_stats") or {})
        ps[scope] = b_stats
        online["prov_stats"] = ps
    if scope == "quanguo" and built.get("quanguo_total") is not None:
        online["quanguo_total"] = built["quanguo_total"]
    # prov_total 是全站聚合值：单板块产物只含本省，直接覆盖会把总数砍成 1/N。
    # 只有本轮产物覆盖全部板块（整站兜底轮次）才刷新聚合值。
    if built.get("prov_total") is not None and \
            len(built.get("sections") or []) >= len(online.get("sections") or []):
        online["prov_total"] = built["prov_total"]
    stamp = now_str(offset_hours)
    online["updated"] = stamp
    if "timestamp" in online:      # 主站 latest 没有该字段，不凭空新增
        online["timestamp"] = stamp
    online.setdefault("default", built.get("default") or "beijing")
    write_json(os.path.join(data_dir, "latest.json"), online)
    return online


def merge_miss(data_dir, scope):
    p = os.path.join(data_dir, "_miss.json")
    built = read_json(os.path.join(ART, "_miss.json"))
    if not isinstance(built, dict) or scope not in built:
        return None
    online = read_json(p) or {}
    if not isinstance(online, dict):
        online = {}
    online[scope] = built[scope]
    write_json(p, online)
    return os.path.relpath(p, ROOT)


def build_update_pack(site, data_dir):
    """把本板块最新数据并入当天增量包；产物纳入同一次提交。"""
    r = run([sys.executable, "scripts/build_update_pack.py", "--site", site,
             "--dir", os.path.relpath(data_dir, ROOT)], check=False)
    if r.returncode:
        print("[warn] 增量包生成失败：%s" % (r.stderr or r.stdout)[-300:])
    ud = os.path.join(data_dir, "updates")
    out = []
    if os.path.isdir(ud):
        for fn in os.listdir(ud):
            if fn.endswith(".json.gz") or fn == "manifest.json":
                out.append(os.path.relpath(os.path.join(ud, fn), ROOT))
    return out


def attempt(site, scope, data_dir, offset_hours, is_mobile, items=0):
    """一次「对齐 → 合并 → 提交」尝试；返回 (是否已提交, 变更文件数)。"""
    run(["git", "fetch", "origin", "main"])
    run(["git", "reset", "--hard", "FETCH_HEAD"])
    os.makedirs(data_dir, exist_ok=True)

    shutil.copyfile(os.path.join(ART, scope + ".json"),
                    os.path.join(data_dir, scope + ".json"))
    paths = [os.path.relpath(os.path.join(data_dir, scope + ".json"), ROOT)]
    merge_latest(data_dir, scope, offset_hours)
    paths.append(os.path.relpath(os.path.join(data_dir, "latest.json"), ROOT))
    added, total = merge_history(data_dir)
    paths.append(os.path.relpath(os.path.join(data_dir, "history.json"), ROOT))
    paths += merge_shards(data_dir)
    mp = merge_miss(data_dir, scope)
    if mp:
        paths.append(mp)

    # 主站本轮快照必须入库
    snap_art = os.path.join(ART, "_snapshot.json")
    if is_mobile and os.path.isfile(snap_art):
        snap = os.path.join(ROOT, "pipelines", "mobile", "snapshots", scope + ".json")
        os.makedirs(os.path.dirname(snap), exist_ok=True)
        shutil.copyfile(snap_art, snap)
        paths.append(os.path.relpath(snap, ROOT))

    # 联通累积池由 Actions 缓存管理，绝不入库；更不能让增量包扫描到它
    # （约 68MB，会把当天更新包撑爆）。合并前从工作区移除。
    pool = os.path.join(data_dir, "_pool.json")
    if os.path.isfile(pool):
        os.remove(pool)

    paths += build_update_pack(site, data_dir)
    paths = sorted(set(p for p in paths if os.path.isfile(os.path.join(ROOT, p))))

    run(["git", "add", "-f", "--"] + paths)
    diff = run(["git", "diff", "--cached", "--name-only"]).stdout.split()
    if not diff:
        return True, 0
    bad = [p for p in diff if not p.startswith(os.path.relpath(data_dir, ROOT) + "/")
           and not p.startswith("pipelines/mobile/snapshots/")]
    if bad:
        raise RuntimeError("检测到非数据文件被暂存，已中止：%s" % bad[:5])
    msg = "prov fetch %s/%s items=%d hist+%d/%d" % (
        site, scope, items, added, total)
    run(["git", "commit", "-q", "-m", msg])
    r = run(["git", "push", "origin", "main"], check=False)
    if r.returncode:
        print("[warn] push 冲突，重新对齐后重试：%s" % (r.stderr or "")[-200:])
        return False, len(diff)
    print("[提交成功] %s/%s 变更 %d 个文件，历史新增 %d 条 / 共 %d 条"
          % (site, scope, len(diff), added, total))
    return True, len(diff)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True, choices=list(SITES))
    ap.add_argument("--scope", required=True)
    ap.add_argument("--built", required=True, help="本轮抓取产物目录")
    ap.add_argument("--start-file", default="", help="抓取开始 epoch 文件")
    ap.add_argument("--retries", type=int, default=16)
    args = ap.parse_args()

    rel_dir, offset_hours, is_mobile = SITES[args.site]
    data_dir = os.path.join(ROOT, rel_dir)
    built = os.path.join(ROOT, args.built) if not os.path.isabs(args.built) else args.built
    start_ts = 0
    if args.start_file and os.path.isfile(args.start_file):
        try:
            start_ts = float(open(args.start_file).read().strip())
        except Exception:
            start_ts = 0

    got = collect_art(built, args.scope, start_ts, is_mobile)
    print("[产物] %s/%s %s" % (args.site, args.scope, got))

    run(["git", "config", "user.name", "tariff-bot"])
    run(["git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"])

    for i in range(1, args.retries + 1):
        try:
            ok, n = attempt(args.site, args.scope, data_dir, offset_hours, is_mobile,
                            int(got.get("items") or 0))
            if ok:
                print("完成（第 %d 次尝试，变更 %d 文件）" % (i, n))
                return 0
        except Exception as e:
            print("[warn] 第 %d 次合并异常：%s" % (i, e))
        # 抖动退避：多个省份任务同时冲突时避免同步重试再次撞车
        time.sleep(2 + min(i, 8) * 2 + random.uniform(0, 4))
    print("::error::连续 %d 次提交均失败" % args.retries)
    return 1


if __name__ == "__main__":
    sys.exit(main())
