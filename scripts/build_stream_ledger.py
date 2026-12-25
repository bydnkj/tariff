#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""五仓流式压缩包哈希台账与互联状态汇总（主仓权威）。

产出两个文件（均在 main 分支根目录）：
  1) stream-hashes.txt —— txt 格式清单：
       · CURRENT：主站点 + 四个加速仓库当前分发的流式包哈希（5 行，管道分隔）；
       · MESH    ：四个加速仓回传的互认状态（peer-status.json 摘要）；
       · HISTORY ：追加式分发历史，记录每次哈希变化的分发包（含主站框架包、
                   四站当天更新包与四站变化历史小包），永不覆盖旧记录。
  2) peer-mesh.json —— 五仓互联状态机读汇总，供前端与各加速仓读取。

五仓沟通闭环：
    主仓生成 stream-hashes.txt / peer-mesh.json
      → sync_parallel_mirrors.py 把两份文件与各仓 peer-status.json 推到 mirror 分支
      → 各仓回执记录自己看到的 ledger_rev、包哈希与其余四仓状态
      → 本脚本下一轮读回四个 peer-status.json 写入 MESH/peer-mesh.json
    任一加速仓的包哈希与主仓映射不一致时，前端据 CURRENT 重新下发流式更新包。

用法：
    python3 scripts/build_stream_ledger.py            # 幂等写入（无变化不动文件）
    python3 scripts/build_stream_ledger.py --check    # 只读校验清单与本地包一致
"""
import argparse
import base64
import datetime
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("TARIFF_CROSS_TOKEN") or ""
LEDGER = ROOT / "stream-hashes.txt"
MESH = ROOT / "peer-mesh.json"
PRIMARY = "rdtscx/tariff"
SITES = {
    "mobile":  ("",   "rdtscx/tariff-yidong"),
    "unicom":  ("lt/", "rdtscx/tariff-liantong"),
    "telecom": ("dx/", "rdtscx/tariff-dianxin"),
    "gb":      ("gd/", "rdtscx/tariff-guangdian"),
}
UA = "tariff-stream-ledger"


def sha12(data):
    return hashlib.sha256(data).hexdigest()[:12]


def atomic_write(path, text):
    if path.is_file() and path.read_text("utf-8") == text:
        return False
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, "utf-8")
    tmp.replace(path)
    return True


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text("utf-8"))
    except Exception:
        return default


def remote_json(repo, path):
    """读 mirror 分支文件：优先 Contents API（无 CDN 缓存），降级 raw/CDN。"""
    path = path.lstrip("/")
    if TOKEN:
        try:
            api = ("https://api.github.com/repos/%s/contents/%s?ref=mirror&_t=%d"
                   % (repo, path, int(time.time())))
            req = urllib.request.Request(api, headers={
                "Authorization": "Bearer " + TOKEN,
                "Accept": "application/vnd.github+json",
                "User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.loads(r.read().decode("utf-8", "replace"))
            return json.loads(base64.b64decode(d["content"]).decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None     # 镜像尚未发布 peer-status.json，不再重复试 raw/CDN
        except Exception:
            pass
    for base in ("https://raw.githubusercontent.com/%s/mirror/%s",
                 "https://cdn.jsdelivr.net/gh/%s@mirror/%s"):
        try:
            req = urllib.request.Request(base % (repo, path), headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception:
            continue
    return None


def fmt_ts(s):
    """统一为 'YYYY-MM-DD HH:MM:SS'。"""
    s = str(s or "").strip()
    if "T" in s:
        s = s.replace("T", " ").rstrip("Z")
    return s[:19]


def now_bj():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def current_entries():
    """扫描五仓当前分发的流式包，返回 CURRENT 行列表 + 附加分发记录。"""
    lines = []
    extra = []
    fw = read_json(ROOT / "framework.json") or {}
    bv = read_json(ROOT / "bundle-version.json") or {}
    zip_path = ROOT / "site-bundle.zip"
    if zip_path.is_file():
        h = sha12(zip_path.read_bytes())
        rev = str(bv.get("bundle_hash") or fw.get("hash") or h[:8])[:12]
        bm = bv.get("sites", {}).get("mobile") or {}
        cand = [fmt_ts((fw.get("sites") or {}).get("mobile")),
                fmt_ts(bm.get("updated") if isinstance(bm, dict) else ""),
                fmt_ts(fw.get("ts")), fmt_ts(bv.get("updatedAt"))]
        ts = max([x for x in cand if x] or [now_bj()])
        lines.append(["CURRENT", PRIMARY, "mobile", "site-bundle.zip", h, rev, ts, "primary"])
        extra.append([PRIMARY, "mobile", "site-bundle.zip", h, rev, ts, "primary"])

    for site, (prefix, repo) in SITES.items():
        um = read_json(ROOT / prefix / "data/updates/manifest.json") or {}
        pkgs = um.get("packages") or []
        if pkgs:
            p = pkgs[0]
            rel = prefix + str(p.get("file") or "").lstrip("/")
            f = ROOT / rel
            if rel and f.is_file():
                h = sha12(f.read_bytes())
                rev = str(p.get("rev") or h[:12])[:12]
                ts = fmt_ts(p.get("to")) or fmt_ts(um.get("generated_at")) or now_bj()
                lines.append(["CURRENT", repo, site, rel, h, rev, ts, "mirror"])
                extra.append([repo, site, rel, h, rev, ts, "mirror"])
        hm = read_json(ROOT / prefix / "data/hpacks/manifest.json") or {}
        days = hm.get("days") or []
        if days:
            p = days[0]
            rel = prefix + str(p.get("file") or "").lstrip("/")
            f = ROOT / rel
            if rel and f.is_file():
                h = sha12(f.read_bytes())
                rev = str(p.get("hash") or h[:8])[:12]
                ts = fmt_ts(hm.get("version")) or fmt_ts(hm.get("cutoff")) or now_bj()
                extra.append([repo, site, rel, h, rev, ts, "hpacks"])
    return lines, extra


def read_peer_status():
    """读回四个加速仓的互认回执，作为五仓沟通的反向信道。"""
    peers = {}
    for site, (prefix, repo) in SITES.items():
        st = remote_json(repo, prefix + "peer-status.json")
        if isinstance(st, dict):
            peers[repo] = {
                "site": st.get("site") or site,
                "seen_ledger": st.get("seen_ledger") or "",
                "seen_mesh": st.get("seen_mesh") or "",
                "pack": st.get("pack") or "",
                "hash": st.get("hash") or "",
                "rev": st.get("rev") or "",
                "fingerprint": st.get("fingerprint") or "",
                "peers": st.get("peers") or {},
            }
        else:
            peers[repo] = {"site": site, "status": "awaiting-peer-status"}
    return peers


def parse_ledger(text):
    hist = []
    for line in text.splitlines():
        if line.startswith("HIST|"):
            parts = line.split("|")
            if len(parts) >= 8:
                hist.append("|".join(parts[1:]))
    return hist


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()

    cur, extra = current_entries()
    if len([x for x in cur if x[0] == "CURRENT"]) != 5:
        print("[stream-ledger] 五仓 CURRENT 条目不足 5 条，中止")
        return 2
    cur_body = "\n".join("|".join(x) for x in cur)
    ledger_rev = hashlib.sha256(cur_body.encode("utf-8")).hexdigest()[:12]
    peers = read_peer_status()

    mesh_lines = []
    for repo in [SITES[k][1] for k in ("mobile", "unicom", "telecom", "gb")]:
        p = peers.get(repo) or {}
        mesh_lines.append("MESH|%s|%s|%s|%s" % (
            repo, p.get("seen_ledger") or "-", p.get("hash") or "-",
            p.get("rev") or "-"))
    mesh_body = "\n".join(mesh_lines)

    old = LEDGER.read_text("utf-8") if LEDGER.is_file() else ""
    hist = parse_ledger(old)
    seen = set(hist)
    for e in extra:
        row = "|".join(e)
        if row not in seen:
            hist.append(row)
            seen.add(row)
    hist = hist[-600:]

    header = [
        "# tariff stream package hash ledger (v1)",
        "# CURRENT: 主站点 + 四个加速仓库当前分发的流式压缩包哈希（sha256 前 12 位）",
        "# MESH:    四仓互认回执；HISTORY: 追加式分发历史（仅哈希变化时新增）",
        "# ledger_rev=%s" % ledger_rev,
    ]
    text = "\n".join(header + ["|".join(x) for x in cur] + mesh_lines + ["HIST|" + h for h in hist]) + "\n"

    if a.check:
        cur_lines = [l for l in old.splitlines() if l.startswith("CURRENT|")]
        ok = cur_lines == ["|".join(x) for x in cur]
        print("[stream-ledger] --check:", "OK" if ok else "清单与当前包哈希不一致")
        if not ok:
            for l in cur_lines:
                print("  old:", l)
            for x in cur:
                print("  now:", "|".join(x))
        return 0 if ok else 1

    # 仅以稳定字段计算 mesh_rev，排除 fingerprint/seen_mesh/at，避免自引用导致闭环不收敛
    peer_sig = {k: {kk: v.get(kk) or "" for kk in ("seen_ledger", "hash", "rev", "pack")}
                for k, v in peers.items()}
    peer_rev = hashlib.sha256(
        json.dumps(peer_sig, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:12]
    mesh = {
        "v": 24,
        "updated": max((r[6] for r in cur), default=now_bj()),
        "ledger": "stream-hashes.txt",
        "ledger_rev": ledger_rev,
        "mesh_rev": peer_rev,
        "channels": ["main->mirror", "mirror->main(peer-status.json)", "mirror<->mirror(peer-mesh.json)"],
        "entries": {r[1]: {"repo": r[1], "site": r[2], "pack": r[3],
                           "hash": r[4], "rev": r[5], "updated": r[6], "role": r[7]}
                    for r in cur if r[0] == "CURRENT"},
        "peers": peers,
    }
    w1 = atomic_write(LEDGER, text)
    w2 = atomic_write(MESH, json.dumps(mesh, ensure_ascii=False, separators=(",", ":")) + "\n")
    print("[stream-ledger] ledger_rev=%s | CURRENT=%d | MESH=%d | HISTORY=%d | 写入=%s"
          % (ledger_rev, len(cur), len(mesh_lines), len(hist), ("stream-hashes.txt" if w1 else "无变化")
             + "," + ("peer-mesh.json" if w2 else "无变化")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
