#!/usr/bin/env python3
"""四站全量抓取幂等派发守卫。

背景：GitHub concurrency 组只保留「最新一个排队运行」，当系统 schedule 或
watchdog 在本轮派发后入组，会把本轮 pending 的 dispatch 运行替换成 cancelled，
导致「四站各自实际触发一次全量抓取」出现缺口。

用法: python3 scripts/dispatch_full.py --wait
  --wait  等待四站全部 success；期间若本轮运行被 cancelled/failure 则自动重派。
不带 --wait 时仅派发并打印 run id。

环境变量 GITHUB_TOKEN（或 GH_TOKEN）需具备 actions:write。
"""
import json, os, sys, time, urllib.request, urllib.error

REPO = os.environ.get("GITHUB_REPO", "rdtscx/tariff")
TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
API = "https://api.github.com/repos/" + REPO
WF = {"Mobile": "mobile-build.yml", "Unicom": "unicom-build.yml",
      "Telecom": "telecom-build.yml", "GB": "gb-build.yml"}
INPUTS = {"Mobile": {"ref": "main", "inputs": {"mode": "full", "force": "true"}},
          "Unicom": {"ref": "main", "inputs": {"force": "true"}},
          "Telecom": {"ref": "main", "inputs": {"force": "true"}},
          "GB": {"ref": "main", "inputs": {"force": "true"}}}
MAX_RETRY = 3

def req(path, method="GET", data=None):
    body = json.dumps(data).encode() if data is not None else None
    r = urllib.request.Request(API + path, data=body, method=method,
        headers={"Authorization": "token " + TOKEN,
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json", "User-Agent": "dispatch-full"})
    with urllib.request.urlopen(r, timeout=40) as f:
        raw = f.read()
    return json.loads(raw) if raw else {}

def dispatch(name):
    """派发后返回新建的 workflow_dispatch run id（取最新未完成者）。"""
    req("/actions/workflows/%s/dispatches" % WF[name], "POST", INPUTS[name])
    time.sleep(14)
    rs = req("/actions/workflows/%s/runs?per_page=6" % WF[name]).get("workflow_runs", [])
    cand = [r for r in rs if r["event"] == "workflow_dispatch" and r["status"] != "completed"]
    return cand[0]["id"] if cand else None

def main():
    if not TOKEN:
        print("::error::需要 GITHUB_TOKEN / GH_TOKEN", file=sys.stderr)
        return 2
    wait = "--wait" in sys.argv
    runs, retry, done = {}, {k: 0 for k in WF}, {}
    # 先派三家子站再派主站，避免主站 subsites 作业重复派发
    for name in ["Unicom", "Telecom", "GB", "Mobile"]:
        rid = dispatch(name)
        if rid:
            runs[name] = rid
            print("DISPATCH %-8s run=%d" % (name, rid), flush=True)
        else:
            print("::warning:: %s 派发后未找到运行" % name, flush=True)
    if not wait:
        print(json.dumps(runs))
        return 0
    t0 = time.time()
    while time.time() - t0 < 20000:
        for name in list(runs):
            if name in done:
                continue
            try:
                r = req("/actions/runs/%d" % runs[name])
            except Exception as e:
                print("[warn]", name, str(e)[:80], flush=True)
                continue
            if r.get("status") != "completed":
                continue
            c = r.get("conclusion")
            if c == "success":
                done[name] = {"run": runs[name], "sha": r["head_sha"][:8], "at": r["updated_at"]}
                print("DONE %-8s %s run=%d sha=%s" % (name, c, runs[name], r["head_sha"][:8]), flush=True)
            else:
                print("NOT_SUCCESS %-8s %s run=%d retry=%d" % (name, c, runs[name], retry[name]), flush=True)
                if retry[name] < MAX_RETRY:
                    retry[name] += 1
                    try:
                        nid = dispatch(name)
                        if nid:
                            runs[name] = nid
                            print("REDISPATCH %-8s run=%d" % (name, nid), flush=True)
                    except Exception as e:
                        print("[warn] 重派失败", str(e)[:80], flush=True)
        if len(done) == len(runs):
            print("ALL_FOUR_DONE " + json.dumps(done), flush=True)
            return 0
        print("... %d/%d success, 已等待 %ds" % (len(done), len(runs), int(time.time() - t0)), flush=True)
        time.sleep(40)
    print("::error::等待超时", file=sys.stderr)
    return 1

if __name__ == "__main__":
    sys.exit(main())
