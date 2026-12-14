#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""更新包清单自检：manifest 与 latest.json 版本一致、包文件存在、gzip 可解压且内容合法。
供四个抓取工作流在提交前调用，把「压缩逻辑没生效」直接暴露在运行记录里。"""
import argparse
import gzip
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def norm(v):
    return re.sub(r"[^0-9]", "", str(v or ""))[:14]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True)
    ap.add_argument("--dir", required=True)
    args = ap.parse_args()
    data_dir = (ROOT / args.dir).resolve()
    out_dir = data_dir / "updates"
    mp = out_dir / "manifest.json"
    lp = data_dir / "latest.json"
    errs = []
    if not mp.is_file():
        print("[pack-check] FAIL 缺少 manifest.json:", mp)
        return 1
    if not lp.is_file():
        print("[pack-check] FAIL 缺少 latest.json:", lp)
        return 1
    manifest = json.loads(mp.read_text(encoding="utf-8"))
    latest = json.loads(lp.read_text(encoding="utf-8"))
    if manifest.get("site") != args.site:
        errs.append("site 不匹配: %s" % manifest.get("site"))
    if norm(manifest.get("version")) < norm(latest.get("updated")):
        errs.append("manifest.version 落后于 latest.updated: %s < %s" %
                    (manifest.get("version"), latest.get("updated")))
    packages = [p for p in (manifest.get("packages") or []) if isinstance(p, dict)]
    if not packages:
        errs.append("清单中没有任何更新包")
    newest = max((norm(p.get("to")) for p in packages), default="")
    if newest < norm(latest.get("updated")):
        errs.append("最新包版本落后于 latest.updated")
    bad = 0
    for p in packages:
        rel = str(p.get("file") or "")
        f = data_dir / rel[5:] if rel.startswith("data/") else None
        if not f or not f.is_file():
            bad += 1
            continue
        try:
            bundle = json.loads(gzip.decompress(f.read_bytes()).decode("utf-8"))
            if bundle.get("site") != args.site or "files" not in bundle:
                bad += 1
        except Exception as exc:
            bad += 1
            print("[pack-check] 坏包", rel, exc)
    if bad:
        errs.append("%d 个包文件缺失或无法解压" % bad)
    print("[pack-check]", args.site, "version", manifest.get("version"),
          "generated_at", manifest.get("generated_at"), "cutoff", manifest.get("cutoff"),
          "packages", len(packages), "坏包", bad)
    for e in errs:
        print("[pack-check] FAIL", e)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
