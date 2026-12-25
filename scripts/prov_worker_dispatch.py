#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""汇聚器「唤醒保底」：worker 的 schedule 被 GitHub 延迟/跳过时按产物补发。

背景：Province Commit Worker 是唯一写仓库的消费者，靠 */8 的 schedule 探测
待汇聚产物。实测 GitHub 在高负载账户下同样会跳过该 cron（18:00 轮次 129 个
分省任务全部成功，worker 却自 17:14 起静默，产物堆积 129 份），使「等齐全
部并行任务后再总结映射」名义上线、实际失效。

本脚本挂在主仓库更活跃的 auto-recover 自愈链上：跨仓库扫描 prov-* 产物，
若主仓库没有正在运行/排队的 worker 且有产物，则显式 dispatch 一次 worker。
worker 自身的 concurrency 组与「等齐本轮 + 保底超时」逻辑保证幂等 summarize，
schedule 正常时本脚本不做任何事。

用法（GitHub Actions）:
  GH_TOKEN=<跨仓库 PAT> python3 scripts/prov_worker_dispatch.py
"""
import json
import os
import sys
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, ".github", "autorecover", "prov-sources.json")
API = "https://api.github.com"
WF = "prov-commit-worker.yml"
ACTIVE = ("queued", "in_progress", "waiting", "requested", "pending")
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
MAIN = os.environ.get("GITHUB_REPOSITORY") or "rdtscx/tariff"


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    q = urllib.request.Request(API + "/repos/" + MAIN + path, data=data, method=method,
                               headers={"Authorization": "Bearer " + TOKEN,
                                        "Accept": "application/vnd.github+json",
                                        "Content-Type": "application/json",
                                        "User-Agent": "prov-worker-dispatch"})
    with urllib.request.urlopen(q, timeout=60) as r:
        b = r.read()
        return json.loads(b) if b else {}


def source_repos():
    out = [MAIN]
    try:
        with open(CONFIG, encoding="utf-8") as f:
            for r in (json.load(f) or {}).get("repos") or []:
                if isinstance(r, str) and r and r not in out:
                    out.append(r)
    except Exception:
        pass
    return out


def pending_count(repo):
    """逐仓库统计 prov-* 产物；API 出错时抛给调用方按仓库跳过。"""
    n, page = 0, 1
    while page <= 10:
        d = call_repo("GET", "/actions/artifacts?per_page=100&page=%d" % page, repo)
        arts = d.get("artifacts") or []
        n += sum(1 for a in arts if (a.get("name") or "").startswith("prov-")
                 and not a.get("expired"))
        if len(arts) < 100:
            break
        page += 1
    return n


def call_repo(method, path, repo):
    """跨仓库只读查询（artifact 列表在源仓库，dispatch 在主仓库）。"""
    q = urllib.request.Request(API + "/repos/" + repo + path, method=method,
                               headers={"Authorization": "Bearer " + TOKEN,
                                        "Accept": "application/vnd.github+json",
                                        "Content-Type": "application/json",
                                        "User-Agent": "prov-worker-dispatch"})
    with urllib.request.urlopen(q, timeout=60) as r:
        b = r.read()
        return json.loads(b) if b else {}


def worker_active():
    d = call("GET", "/actions/workflows/%s/runs?per_page=10" % WF)
    return any(r.get("status") in ACTIVE for r in (d.get("workflow_runs") or []))


def main():
    if not TOKEN:
        print("[汇聚器保底] 缺失令牌，跳过")
        return 0
    repos = source_repos()
    try:
        active = worker_active()
    except Exception as e:
        # 查不到 worker 状态时宁可不派发，避免与正在运行的汇聚器抢并发
        print("[汇聚器保底] worker 状态查询失败：%s，跳过" % str(e)[:160])
        return 0
    if active:
        print("[汇聚器保底] 已有 worker 运行/排队，无需唤醒")
        return 0
    total, bad = 0, 0
    for repo in repos:
        try:
            total += pending_count(repo)
        except Exception as e:
            bad += 1
            print("  [warn] %s 产物查询失败：%s" % (repo, str(e)[:160]))
    print("[汇聚器保底] 待汇聚 prov-* 产物 %d 份（%d 个源仓库查询失败）" % (total, bad))
    if not total:
        print("[汇聚器保底] 无待汇聚产物，无需唤醒")
        return 0
    try:
        call("POST", "/actions/workflows/%s/dispatches" % WF, {"ref": "main"})
        print("[汇聚器保底] 已唤醒 Province Commit Worker")
    except Exception as e:
        print("  [warn] 唤醒失败：%s" % str(e)[:160])
    return 0


if __name__ == "__main__":
    sys.exit(main())
