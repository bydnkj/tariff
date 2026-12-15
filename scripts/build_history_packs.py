#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把四站点各自的「变化历史」改造为按天的小压缩包（history day packs）。

背景：原先每站一个大 history.json（主站 12.8MB）+ 几十~几百个 hist 详情分片，
慢网/移动端下「变化历史」加载慢且容易失败。现在把变化历史整体拆成按天的小包：
  <site>/data/hpacks/day-YYYYMMDD.json.gz   当天所有历史条目 + 当天涉及的详情分片
  <site>/data/hpacks/manifest.json          小包清单（近 30 天轮更 + 更早归档）

包内容（gzip 解压后的 JSON）：
  {
    "site": "mobile", "day": "20261213", "tz": 0,
    "entries": [ ...history.json 原始条目... ],
    "details": { "data/hist/<文件>.json": {...详情...} }
  }

前端 history-pack-client.js 按清单流式下载缺失小包、解压后落盘到
CacheStorage（本地框架），完全落盘后刷新页面；页面 loadHistory 从落盘的
小包合并出完整历史，不再一次性拉 13MB 明文。

设计要点：
  - 确定性 gzip（mtime=0）+ 解压回环校验，内容不变则字节不变 → 工作流幂等；
  - 分天口径与各站展示层一致：主站 UTC(tz=0)，三个子站北京时间(+8)，
    与 hist 分片文件名口径、__normHist 的 bjTime 完全对齐；
  - 清单 days 为近 30 天（轮更窗口），archive 为 30 天前按天小包（不轮更，
    保证老历史仍可查看）；超出清单引用的旧 .gz 自动清理；
  - 只有内容真正变化才重写文件，避免每轮抓取产生无意义提交。

用法：
    python3 scripts/build_history_packs.py
    python3 scripts/build_history_packs.py --check   # 只校验不写入
"""
import argparse
import datetime
import gzip
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 站点名 -> (相对目录, 展示时区偏移小时)
SITES = {
    "mobile": ("", 0),
    "unicom": ("lt/", 8),
    "telecom": ("dx/", 8),
    "gb": ("gd/", 8),
}
KEEP_DAYS = 30


def atomic_write(path, data, binary=False):
    tmp = str(path) + ".tmp"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(tmp, "wb" if binary else "w", **({} if binary else {"encoding": "utf-8"})) as f:
        f.write(data)
    if os.path.isfile(path) and open(path, "rb").read() == (data if binary else data.encode("utf-8")):
        os.unlink(tmp)
        return False
    os.replace(tmp, path)
    return True


def gzip_safe(payload):
    """确定性 gzip + 解压回环校验（同 build_update_pack.py）。"""
    last = None
    for level in (6, 1):
        try:
            packed = gzip.compress(payload, compresslevel=level, mtime=0)
            if gzip.decompress(packed) != payload:
                raise ValueError("gzip 解压回环不一致")
            return packed
        except Exception as exc:
            last = exc
    raise RuntimeError("gzip 压缩不可用: %s" % last)


def parse_ts(ts):
    return datetime.datetime.strptime(str(ts)[:19], "%Y-%m-%d %H:%M:%S")


def day_of(ts, tz):
    return (parse_ts(ts) + datetime.timedelta(hours=tz)).strftime("%Y%m%d")


def hist_file(ts, tz):
    """与页面 histDetUrl / split_history 完全一致的分片文件名口径。"""
    return (parse_ts(ts) + datetime.timedelta(hours=tz)).strftime("%Y-%m-%d-%H-%M-%S") + ".json"


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def build_site(site, d, tz, check=False):
    hist_path = os.path.join(ROOT, d, "data", "history.json")
    hist = read_json(hist_path)
    if not isinstance(hist, list):
        print("[hist-pack]", site, "history.json 不可读，跳过")
        return None
    out_dir = os.path.join(ROOT, d, "data", "hpacks")
    os.makedirs(out_dir, exist_ok=True)
    hist_dir = os.path.join(ROOT, d, "data", "hist")

    by_day = {}
    for e in hist:
        if not isinstance(e, dict) or not e.get("ts"):
            continue
        try:
            day = day_of(e["ts"], tz)
        except Exception:
            continue
        by_day.setdefault(day, []).append(e)

    # 轮更窗口必须以最新历史条目为准：移动站的 ts 是北京时间墙钟时间，
    # 而脚本运行在 UTC；若按运行机当前日期切窗，跨时区/延迟抓取会把 31 个
    # 自然日误判为“近 30 天”，导致 History Day Packs 自检持续失败。
    if by_day:
        latest_day = max(by_day)
        cutoff = (datetime.datetime.strptime(latest_day, "%Y%m%d")
                  - datetime.timedelta(days=KEEP_DAYS - 1)).strftime("%Y%m%d")
    else:
        today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=tz)))
        cutoff = (today - datetime.timedelta(days=KEEP_DAYS - 1)).strftime("%Y%m%d")

    days, archive = [], []
    changed = []
    for day in sorted(by_day):
        entries = by_day[day]
        details = {}
        for e in entries:
            try:
                fn = hist_file(e["ts"], tz)
            except Exception:
                continue
            p = os.path.join(hist_dir, fn)
            if os.path.isfile(p):
                det = read_json(p)
                if det is not None:
                    details["data/hist/" + fn] = det
        payload = {"site": site, "day": day, "tz": tz,
                   "entries": entries, "details": details}
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        packed = gzip_safe(raw)
        fname = "day-%s.json.gz" % day
        target = os.path.join(out_dir, fname)
        if not check and atomic_write(target, packed, binary=True):
            changed.append(fname)
        item = {
            "day": day,
            "file": "data/hpacks/" + fname,
            "bytes": len(packed),
            "hash": hashlib.sha256(packed).hexdigest()[:8],
            "count": len(entries),
            "details": len(details),
        }
        (days if day >= cutoff else archive).append(item)

    # 清理清单未引用的旧小包（例如跨天轮更后退出窗口的日期）
    referenced = {"day-%s.json.gz" % x["day"] for x in days + archive}
    for fn in os.listdir(out_dir):
        if fn.startswith("day-") and fn.endswith(".json.gz") and fn not in referenced:
            if not check:
                try:
                    os.unlink(os.path.join(out_dir, fn))
                    changed.append("-" + fn)
                except OSError:
                    pass

    version = str(hist[-1].get("ts") or "") if hist else ""
    manifest = {
        "site": site, "tz": tz, "version": version,
        "cutoff": cutoff,
        "count": len(hist),
        "days": list(reversed(days)),      # 最新在前，客户端按序流式补齐
        "archive": list(reversed(archive)),
    }
    payload = (json.dumps(manifest, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    mp = os.path.join(out_dir, "manifest.json")
    if not check and atomic_write(mp, payload, binary=True):
        changed.append("manifest.json")
    print("[hist-pack]", site, "条目", len(hist), "| 近30天包", len(days),
          "| 归档包", len(archive), "| 总压缩", round(sum(x["bytes"] for x in days + archive) / 1024, 1),
          "KB | 改动", len(changed))
    return manifest


def verify():
    """自检：每个包的 gzip 可解压，内容与 history.json 按天对齐，清单引用存在。"""
    errs = []
    for site, (d, tz) in SITES.items():
        mpath = os.path.join(ROOT, d, "data", "hpacks", "manifest.json")
        m = read_json(mpath)
        if not isinstance(m, dict) or not m.get("days"):
            errs.append("%s 清单缺失或为空" % site)
            continue
        hist = read_json(os.path.join(ROOT, d, "data", "history.json")) or []
        total = 0
        for item in m["days"] + m.get("archive", []):
            p = os.path.join(ROOT, d, item["file"])
            if not os.path.isfile(p):
                errs.append("%s 缺包 %s" % (site, item["file"]))
                continue
            raw = open(p, "rb").read()
            if hashlib.sha256(raw).hexdigest()[:8] != item["hash"]:
                errs.append("%s 哈希不符 %s" % (site, item["file"]))
                continue
            try:
                obj = json.loads(gzip.decompress(raw).decode("utf-8"))
            except Exception as e:
                errs.append("%s 解压失败 %s %s" % (site, item["file"], e))
                continue
            if obj.get("day") != item["day"] or len(obj.get("entries") or []) != item["count"]:
                errs.append("%s 条目数不符 %s" % (site, item["file"]))
            total += len(obj.get("entries") or [])
            for k, v in (obj.get("details") or {}).items():
                if not isinstance(v, (dict, list)):
                    errs.append("%s 详情异常 %s/%s" % (site, item["file"], k))
        if total != len(hist):
            errs.append("%s 包内条目合计 %d != history.json %d" % (site, total, len(hist)))
        print("[verify]", site, "包内条目", total, "/ history.json", len(hist))
    if errs:
        print("[verify] 失败 %d 项:" % len(errs))
        for e in errs[:20]:
            print("   ", e)
        return 1
    print("[verify] 四站历史小包全部通过")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只自检不写入")
    args = ap.parse_args()
    if args.check:
        return verify()
    for site, (d, tz) in SITES.items():
        build_site(site, d, tz)
    return verify()


if __name__ == "__main__":
    sys.exit(main())
