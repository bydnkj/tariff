#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V21 抓取后全量包同步器：把最新抓取产物自动压缩进四站 hist_full.json。

背景：
  分省抓取（129 个任务）→ Province Commit Worker 汇聚入库 → History Day Packs
  里 build_history_full.py 把 data/hist 分片与当前完整字段压缩成
  <site>/data/hist_full.json（V20 全量加载包）。但「包有没有真的跟上本轮
  抓取」此前没有可观测、可自愈的判定点：同步链停更、提交被拒、包被覆写，
  前端都会静默停在旧包。

本脚本是「抓取 → 压缩入包」的唯一幂等入口，做两件事：
  1. 调用 build_history_full.py 的同源纯函数重算并原子写入四站全量包
     （内容不变不重写，绝不编造字段，数据全部来自真实抓取产物）；
  2. 生成灯塔台账 data/hist_full_status.json：记录每站包的 sha256 / 字节数 /
     det、cur 条数 / 覆盖率 / 源 history.json 最新 ts，以及按小时取整的
     updated_at 心跳。看门狗据此判定「包是否与源一致」「同步链是否停更」。

用法：
    python3 scripts/sync_history_full.py --apply   # 重建包 + 刷新台账（幂等）
    python3 scripts/sync_history_full.py --check  # 只校验，不写入
"""
import argparse
import datetime
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_history_full import SITES, expected_payload, atomic_write  # noqa: E402

STATUS_PATH = os.path.join(ROOT, "data", "hist_full_status.json")
STATUS_V = 21
# 心跳按小时取整：同一小时内重复同步不产生无谓提交，超过 1 小时必然刷新。
HEARTBEAT = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:00:00Z")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def site_paths(d):
    return os.path.join(ROOT, d, "data", "hist_full.json")


def site_snapshot(d, site, tz):
    """该站当前应有的包内容与落盘现状（纯读）。"""
    text, stat = expected_payload(d, site, tz)
    path = site_paths(d)
    exists = os.path.isfile(path)
    cur_text = None
    if exists:
        with open(path, encoding="utf-8") as f:
            cur_text = f.read()
    return {
        "text": text, "stat": stat, "path": path, "exists": exists,
        "ok": bool(text is not None and cur_text == text),
        "sha256": sha256_file(path) if exists else "",
    }


def snapshots():
    return {site: site_snapshot(d, site, tz)
            for d, (site, tz) in SITES.items()}


def expected_status(snaps):
    """按当前落盘包内容重算台账（用于幂等比较）。"""
    sites = {}
    latest = {}
    for site, s in snaps.items():
        st = s["stat"] or {}
        sites[site] = {
            "sha256": s["sha256"], "bytes": len((s["text"] or "").encode("utf-8")),
            "det": st.get("det", 0), "cur": st.get("cur", 0),
            "coverage": st.get("coverage", 0),
            "latest_ts": st.get("latest_ts", ""),
        }
        latest[site] = st.get("latest_ts", "")
    return {"v": STATUS_V, "updated_at": HEARTBEAT,
            "chain": "sync_history_full.py",
            "source_latest_ts": latest, "sites": sites}


def write_status(snaps):
    """写灯塔台账；内容一致则不重写，返回是否发生变化。"""
    payload = expected_status(snaps)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"
    return atomic_write(STATUS_PATH, text)


def build_all(apply=True):
    """重建四站包（apply=True）并按需刷新台账，返回结构化结果。"""
    result = {"apply": apply, "sites": {}, "rebuilt": [], "status_changed": False}
    for d, (site, tz) in SITES.items():
        text, stat = expected_payload(d, site, tz)
        if text is None:
            result["sites"][site] = {"ok": False, "reason": "history.json 不可读"}
            continue
        path = site_paths(d)
        changed = False
        if apply:
            changed = atomic_write(path, text)
            if changed:
                result["rebuilt"].append(site)
        result["sites"][site] = {
            "ok": True, "changed": changed, "stat": stat,
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        }
    if apply:
        result["status_changed"] = write_status(snapshots())
    return result


def check_all():
    """校验四站包与台账，返回 (是否通过, 明细列表)。"""
    snaps = snapshots()
    bad = []
    for site, s in snaps.items():
        if not s["ok"]:
            bad.append("%s 全量包与当前抓取产物不一致或缺失" % site)
        if not s["stat"]:
            bad.append("%s history.json 不可读" % site)
    try:
        with open(STATUS_PATH, encoding="utf-8") as f:
            led = json.load(f)
    except Exception as e:
        led = None
        bad.append("灯塔台账不可读: %s" % str(e)[:100])
    if isinstance(led, dict):
        if led.get("v") != STATUS_V:
            bad.append("灯塔台账版本异常")
        exp = expected_status(snaps)
        for site, e in exp["sites"].items():
            g = (led.get("sites") or {}).get(site) or {}
            if g.get("sha256") != e["sha256"]:
                bad.append("%s 台账 sha256 与全量包不一致" % site)
        if (led.get("source_latest_ts") or {}) != exp["source_latest_ts"]:
            bad.append("台账源 ts 与当前 history.json 不一致")
    return (not bad), bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.check:
        ok, bad = check_all()
        for x in bad:
            print("[hist-full-sync] FAIL", x)
        print("[hist-full-sync]", "校验通过" if ok else "校验失败 %d 项" % len(bad))
        return 0 if ok else 1
    r = build_all(apply=True)
    for site, x in r["sites"].items():
        print("[hist-full-sync]", site,
              "重建" if x.get("changed") else "一致",
              (x.get("stat") or {}).get("det"), (x.get("stat") or {}).get("cur"))
    print("[hist-full-sync] 重建站点", r["rebuilt"],
          "| 台账刷新", r["status_changed"], "| 心跳", HEARTBEAT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
