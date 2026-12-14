#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""30 天轮更版本号台账：按天记录主站哈希前八位版本号，以及当天四站历史小包。

触发时机（由 GitHub Actions 自动执行）：主站与三个子站只要出现新的变化历史
更新小包（data/hpacks/day-*.json.gz / manifest.json）就运行一次。

产物 version-days.json（仓库根）：
  {
    "latest": "<framework.json.hash 前八位>",
    "day": "20261214",
    "updated": "2026-12-14 00:00:00",
    "days": [   // 近 30 天，最新在前；每天一条，按天轮更，超出 30 天删最老
      {
        "day": "20261213",
        "hash": "xxxxxxxx",       // 当天主站版本号（今天=framework.hash）
        "ver":  "20261213T...",   // framework.json.ver（仅今天）
        "packs": {                // 当天四站各自的历史小包（供前端补齐空缺版本号）
          "mobile":  {"file":"data/hpacks/day-20261213.json.gz","hash":"xxxxxxxx"},
          "unicom":  {"file":"lt/data/hpacks/day-20261213.json.gz","hash":"xxxxxxxx"},
          ...
        }
      }
    ]
  }

前端 framework-guard.js / history-pack-client.js 据此判断本地展示的版本号
是否落在近 7 天中的某一天；若是，则流式下载从那天到今天之间「空缺版本号」
对应的历史小包，落盘到本地框架并更新展示。

历史回填：台账初次生成时按四站清单近 30 天逐日回填，历史日的版本号取
「当天四站小包哈希序列」的 SHA-256 前 8 位（确定性、幂等），今天的版本号
恒等于 framework.json.hash。这样「七天缺口补齐」从第一天起就可用可测。

注意：本文件不参与 framework 哈希计算（既不在 FRAMEWORK_FILES / DATA_FILES，
也不在 site-bundle 内容索引里），因此「记录哈希 → 哈希变化 → 再次记录」的
自引用循环不会发生，脚本幂等。
"""
import datetime
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITES = {"mobile": "", "unicom": "lt/", "telecom": "dx/", "gb": "gd/"}
KEEP_DAYS = 30
BJ = datetime.timezone(datetime.timedelta(hours=8))


def read_json(rel):
    p = os.path.join(ROOT, rel)
    if not os.path.isfile(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def digest8(rel):
    p = os.path.join(ROOT, rel)
    if not os.path.isfile(p):
        return ""
    return hashlib.sha256(open(p, "rb").read()).hexdigest()[:8]


def collect_day_packs():
    """按天汇总四站小包：{day: {site: {file, hash}}}，只取近 30 天轮更窗口。"""
    by_day = {}
    for site, d in SITES.items():
        m = read_json(d + "data/hpacks/manifest.json")
        if not isinstance(m, dict):
            continue
        for item in m.get("days") or []:
            day = str(item.get("day") or "")
            if not day:
                continue
            rel = d + item["file"]
            by_day.setdefault(day, {})[site] = {"file": rel, "hash": digest8(rel)}
    return by_day


def day_hash(day, packs):
    """历史日的版本号：当天四站小包有序哈希序列的 SHA-256 前 8 位。"""
    h = hashlib.sha256()
    h.update(("tariff-version-day:" + day + "\n").encode("utf-8"))
    for site in sorted(packs):
        p = packs[site]
        h.update((site + ":" + p["file"] + ":" + p["hash"] + "\n").encode("utf-8"))
    return h.hexdigest()[:8]


def main():
    fw = read_json("framework.json") or {}
    fw_hash = str(fw.get("hash") or "").lower()
    if len(fw_hash) != 8:
        print("[version-days] framework.json 哈希无效，跳过")
        return 1

    now = datetime.datetime.now(BJ)
    today = now.strftime("%Y%m%d")
    cutoff = (now - datetime.timedelta(days=KEEP_DAYS - 1)).strftime("%Y%m%d")

    by_day = collect_day_packs()
    # 今天恒为 framework.hash；历史日按当天小包内容确定性回填
    all_days = set(by_day) | {today}
    old = read_json("version-days.json") or {}
    old_by_day = {str(x.get("day") or ""): x for x in (old.get("days") or [])
                  if isinstance(x, dict)}
    days = []
    for day in sorted(all_days, reverse=True):
        if day < cutoff:
            continue
        packs = by_day.get(day, {})
        if day == today:
            entry = {"day": day, "hash": fw_hash, "ver": fw.get("ver", ""), "packs": packs}
        else:
            prev = old_by_day.get(day)
            h = day_hash(day, packs) if packs else (prev or {}).get("hash") or day_hash(day, {})
            # 历史日小包一旦变化，版本号随之变化（当天四站有新包的语义）
            entry = {"day": day, "hash": h, "packs": packs}
        days.append(entry)
    days = days[:KEEP_DAYS]

    meta = {
        "latest": fw_hash,
        "day": today,
        "updated": now.strftime("%Y-%m-%d %H:%M:%S"),
        "days": days,
    }
    payload = (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    p = os.path.join(ROOT, "version-days.json")
    cur = open(p, "rb").read() if os.path.isfile(p) else None
    # 幂等：当天版本号/小包没变就不改 updated，也不产生新提交
    if cur:
        try:
            prev = json.loads(cur.decode("utf-8"))
            if prev.get("days") == days and prev.get("latest") == fw_hash:
                meta["updated"] = prev.get("updated", meta["updated"])
                payload = (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        except Exception:
            pass
    if cur != payload:
        with open(p + ".tmp", "wb") as f:
            f.write(payload)
        os.replace(p + ".tmp", p)
        print("[version-days] 已更新 今天", today, "版本号", fw_hash,
              "| 台账", len(days), "天 | 有包天数", sum(1 for x in days if x["packs"]))
    else:
        print("[version-days] 无变化 今天", today, "版本号", fw_hash,
              "| 台账", len(days), "天 | 有包天数", sum(1 for x in days if x["packs"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
