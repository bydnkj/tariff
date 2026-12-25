#!/usr/bin/env python3
"""五仓互联与流式包哈希校验更新（V24）静态与台账回归测试"""
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ok = 0
bad = []


def check(cond, label):
    global ok
    if cond:
        ok += 1
        print("PASS", label)
    else:
        bad.append(label)
        print("FAIL", label)


def current_pack(prefix):
    m = json.loads((ROOT / prefix / "data/updates/manifest.json").read_text("utf-8"))
    return prefix + m["packages"][0]["file"]


SITES = {
    "rdtscx/tariff": ("", "site-bundle.zip"),
    "rdtscx/tariff-yidong": ("", current_pack("")),
    "rdtscx/tariff-liantong": ("lt/", current_pack("lt/")),
    "rdtscx/tariff-dianxin": ("dx/", current_pack("dx/")),
    "rdtscx/tariff-guangdian": ("gd/", current_pack("gd/")),
}

# 1) 四站 HTML / SW / 构建脚本 / 工作流
for rel, src in [("index.html", "stream-hash-client.js"),
                 ("lt/index.html", "../stream-hash-client.js"),
                 ("dx/index.html", "../stream-hash-client.js"),
                 ("gd/index.html", "../stream-hash-client.js")]:
    s = (ROOT / rel).read_text("utf-8")
    check('<script src="%s"></script>' % src in s, rel + " 引入流式哈希客户端")
for rel in ["sw.js", "lt/sw.js", "dx/sw.js", "gd/sw.js"]:
    s = (ROOT / rel).read_text("utf-8")
    check("stream-hashes\\.txt" in s and "peer-mesh\\.json" in s and "networkFirst" in s,
          rel + " 清单实时策略")
check("stream-hash-client.js" in (ROOT / "scripts/build_site_bundle.py").read_text("utf-8"),
      "长效框架包纳入客户端")
check("stream-hash-client.js" in (ROOT / "scripts/gen_framework_hash.py").read_text("utf-8"),
      "框架哈希纳入客户端")
check((ROOT / ".github/workflows/stream-mesh-sync.yml").is_file(), "五仓互联工作流存在")

# 2) stream-hash-client.js 关键逻辑
js = (ROOT / "stream-hash-client.js").read_text("utf-8")
check("__SH_HASH_CLIENT_V1" in js, "客户端版本标记")
check("CURRENT|" in js and "parseLedger" in js, "解析 CURRENT 清单")
check("localMap()" in js and "readCachedMap()" in js, "读取本地哈希映射")
check("downloadPack" in js and "putCache" in js, "不一致时下发并落盘流式包")
check("recordDeploy" in js and "deployed: true" in js, "仅落盘后经统一闸门刷新")
check("ledgerSources" in js and "@mirror/stream-hashes.txt" in js, "五仓清单互为线路")

# 3) txt 清单与本地包哈希一致
ledger = (ROOT / "stream-hashes.txt").read_text("utf-8")
cur = {}
for line in ledger.splitlines():
    if line.startswith("CURRENT|"):
        p = line.split("|")
        cur[p[1]] = {"site": p[2], "pack": p[3], "hash": p[4], "rev": p[5], "ts": p[6], "role": p[7]}
check(len(cur) == 5, "CURRENT 恰好 5 个仓库/站点")
check(set(cur) == set(SITES), "CURRENT 覆盖主站点与四加速仓")
for repo, (prefix, expected_pack) in SITES.items():
    e = cur.get(repo) or {}
    p = ROOT / e.get("pack", "")
    real = hashlib.sha256(p.read_bytes()).hexdigest()[:12] if p.is_file() else None
    check(e.get("pack") == expected_pack and e.get("hash") == real and len(e.get("hash", "")) == 12,
          repo + " 映射哈希与本地流式包一致 (%s)" % real)
check(ledger.count("\nHIST|") >= 5, "HISTORY 追加式记录存在")
m = re.search(r"^# ledger_rev=([0-9a-f]{12})$", ledger, re.M)
mesh = json.loads((ROOT / "peer-mesh.json").read_text("utf-8"))
check(bool(m) and m.group(1) == mesh.get("ledger_rev"), "清单 ledger_rev 与 peer-mesh 一致")
check(mesh.get("mesh_rev") and len(mesh["mesh_rev"]) == 12, "mesh_rev 稳定收敛字段存在")
check(all("seen_ledger" in v for v in (mesh.get("peers") or {}).values()),
      "四仓互认回执已汇总")

# 4) 镜像同步包含双向沟通文件
sync = (ROOT / "scripts/sync_parallel_mirrors.py").read_text("utf-8")
check("stream-hashes.txt" in sync and "peer-mesh.json" in sync and "peer-status.json" in sync,
      "镜像同步下发清单与回执")
check("ledger_rev" in sync and "mesh_rev" in sync, "镜像指纹纳入互联版本")

print("\nTOTAL %d PASS / %d FAIL" % (ok, len(bad)))
raise SystemExit(1 if bad else 0)
