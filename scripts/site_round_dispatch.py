#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""四站点加速仓库「轮次启动保底」。

背景：四个仓库各自用 schedule 定时启动分省管线（按实测耗时降序错峰）。但
GitHub 在高负载账户下会延迟甚至跳过 scheduled workflows，实测新仓库首个
节拍的 129 个 cron 全部未触发，导致「各自定时启动」名义上线、实际不抓取。

本脚本由主仓库汇聚器每次运行时调用，用跨仓库 PAT 检查本轮（UTC 2 小时桶）
四个仓库各自应启动的分省任务是否已存在运行；只在十二回节拍窗口内按缺失
补发，且以「本轮已存在运行」为幂等依据，不制造额外轮次、不与 schedule
重复触发。schedule 正常时本脚本不做任何事。

用法（GitHub Actions）:
  GH_TOKEN=<跨仓库 PAT> python3 scripts/site_round_dispatch.py
"""
import datetime
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, ".github", "autorecover", "prov-sources.json")
API = "https://api.github.com"
ROUND_SECONDS = 7200
WINDOW_SECONDS = 5400  # 十二回节拍窗口 90 分钟
PROV = re.compile(r"^prov-(mobile|unicom|telecom|gb)-[a-z]+\.yml$")
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""


def call(method, path, repo, body=None):
    data = json.dumps(body).encode() if body is not None else None
    q = urllib.request.Request(API + "/repos/" + repo + path, data=data, method=method,
                               headers={"Authorization": "Bearer " + TOKEN,
                                        "Accept": "application/vnd.github+json",
                                        "Content-Type": "application/json",
                                        "User-Agent": "site-round-dispatch"})
    with urllib.request.urlopen(q, timeout=60) as r:
        b = r.read()
        return json.loads(b) if b else {}


def configs():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            return (json.load(f) or {}).get("repos") or []
    except Exception:
        return []


def workflows(repo):
    d = call("GET", "/actions/workflows?per_page=100", repo)
    return [os.path.basename(w["path"]) for w in (d.get("workflows") or [])
            if PROV.search(os.path.basename(w["path"]))]


def runs_since(repo, since):
    q = urllib.parse.quote(">=%s" % since, safe="")
    out = []
    for page in range(1, 5):
        d = call("GET", "/actions/runs?created=%s&per_page=100&page=%d" % (q, page), repo)
        b = d.get("workflow_runs") or []
        out += b
        if len(b) < 100:
            break
    return {os.path.basename(r.get("path") or "")
            for r in out if PROV.search(os.path.basename(r.get("path") or ""))}


def main():
    repos = configs()
    if not repos or not TOKEN:
        print("[四仓库保底] 未配置源仓库或缺失令牌，跳过")
        return 0
    now = time.time()
    start = int(now // ROUND_SECONDS) * ROUND_SECONDS
    elapsed = now - start
    if elapsed > WINDOW_SECONDS:
        print("[四仓库保底] 距轮次起点 %.1f 分钟，超出 90 分钟节拍窗口，不补发"
              % (elapsed / 60))
        return 0
    since = datetime.datetime.fromtimestamp(start, datetime.timezone.utc) \
        .strftime("%Y-%m-%dT%H:%M:%SZ")
    print("[四仓库保底] 轮次 %s，窗口内 %.1f 分钟" % (since, elapsed / 60))
    total = 0
    for repo in repos:
        try:
            want = workflows(repo)
            have = runs_since(repo, since)
            missing = [w for w in want if w not in have]
            if not missing:
                print("  %s：%d 个任务本轮已启动，无需补发" % (repo, len(want)))
                continue
            print("  %s：本轮缺 %d/%d 个任务，按耗时降序定义补发"
                  % (repo, len(missing), len(want)))
            ok = 0
            for wf in missing:
                try:
                    call("POST", "/actions/workflows/%s/dispatches" % wf, repo,
                         {"ref": "main", "inputs": {"force": "true"}})
                    ok += 1
                except Exception as e:
                    print("    [warn] %s 补发失败：%s" % (wf, str(e)[:120]))
                time.sleep(0.05)
            total += ok
            print("  %s：已补发 %d 个" % (repo, ok))
        except Exception as e:
            print("  [warn] %s 巡检失败：%s" % (repo, str(e)[:160]))
    print("[四仓库保底] 合计补发 %d 个分省任务" % total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
