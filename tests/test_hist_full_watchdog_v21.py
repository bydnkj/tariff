# -*- coding: utf-8 -*-
"""V21 回归：抓取后自动压缩入全量包 + 看门狗防失效。

覆盖：
  1. 生成端：expected_payload 纯函数与四站落盘包逐字节一致、灯塔台账字段真实；
  2. 同步器：--check 幂等通过、build_all(apply=False) 不写、write_status 幂等；
  3. 看门狗：健康态零问题；注入「包落后 / 台账心跳停更」能被准确检出；
  4. 自动化链路：抓取汇聚器派发、同步工作流生成/自检/提交白名单、守护链互保；
  5. 前端缓存：四站 sw.js 让 hist_full.json 网络优先，且早于通用缓存分支。
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import build_history_full as bhf          # noqa: E402
import sync_history_full as sync          # noqa: E402
import watchdog_hist_full as wd           # noqa: E402
sys.path.insert(0, os.path.join(ROOT, "pipelines"))

FAIL, TOTAL = [], 0


def check(name, cond, extra=""):
    global TOTAL
    TOTAL += 1
    print(("PASS " if cond else "FAIL ") + name
          + ((" :: " + str(extra)[:300]) if not cond else ""))
    if not cond:
        FAIL.append(name)


def rd(p):
    return open(os.path.join(ROOT, p), encoding="utf-8").read()


print("\n=== ① 生成端与灯塔台账 ===")
snaps = sync.snapshots()
check("四站快照齐全", set(snaps) == {"mobile", "unicom", "telecom", "gb"}, list(snaps))
for site, s in snaps.items():
    check(site + " 期望内容可复算", bool(s["text"]) and bool(s["stat"]))
    check(site + " 落盘包与当前抓取产物逐字节一致", s["ok"], site)
    check(site + " 期望文本来自 SITES 同源口径",
          s["stat"]["site"] == site and s["stat"]["latest_ts"] != "")
led = json.load(open(sync.STATUS_PATH, encoding="utf-8"))
check("台账版本 v21", led.get("v") == sync.STATUS_V)
check("台账心跳格式", len(led.get("updated_at", "")) == 20 and led["updated_at"].endswith("Z"))
check("台账链路标识", led.get("chain") == "sync_history_full.py")
check("台账覆盖四站", set(led.get("sites") or {}) == set(snaps))
for site, s in snaps.items():
    g = led["sites"][site]
    check(site + " 台账 sha256 等于真实包 sha256", g["sha256"] == s["sha256"])
    check(site + " 台账源 ts 等于 history 最新 ts",
          g["latest_ts"] == s["stat"]["latest_ts"])
    check(site + " 台账源 ts 登记一致",
          led["source_latest_ts"][site] == s["stat"]["latest_ts"])
    check(site + " 台账条数与包一致",
          g["det"] == s["stat"]["det"] and g["cur"] == s["stat"]["cur"])

print("\n=== ② 同步器幂等 ===")
ok, bad = sync.check_all()
check("sync.check_all 通过", ok, bad)
r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts/sync_history_full.py"), "--check"],
                   capture_output=True, text=True)
check("sync --check 退出码 0", r.returncode == 0, (r.stdout + r.stderr)[-300:])
r = sync.build_all(apply=False)
check("build_all(apply=False) 不重建任何站点", r["rebuilt"] == [] and not r["status_changed"])
check("build_all(apply=False) 仍复算四站", len(r["sites"]) == 4)
check("write_status 幂等（内容不变不重写）", sync.write_status(sync.snapshots()) is False)
exp = sync.expected_status(snaps)
check("台账期望结构与落盘一致（除心跳）",
      all(exp["sites"][k] == led["sites"][k] for k in exp["sites"])
      and exp["source_latest_ts"] == led["source_latest_ts"])

print("\n=== ③ 看门狗巡检与故障注入 ===")
issues, report = wd.inspect()
check("健康态零问题", issues == [], issues)
check("巡检报告覆盖四站", set(report) == set(snaps))
check("巡检报告含一致性结论", all(r["ok"] for r in report.values()))
# 注入：全量包落后于抓取产物
orig = sync.snapshots
fake = dict(snaps)
fake["gb"] = dict(snaps["gb"], ok=False)
sync.snapshots = lambda: fake
try:
    bad_issues, _ = wd.inspect()
    check("注入包落后 → 检出 stale_pack",
          any(x["kind"] == "stale_pack" and x["site"] == "gb" for x in bad_issues),
          bad_issues)
    check("注入包落后 → 问题可本地自愈",
          all(x.get("local") for x in bad_issues))
finally:
    sync.snapshots = orig
# 注入：台账心跳停更
with tempfile.TemporaryDirectory() as td:
    p = os.path.join(td, "status.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(dict(led, updated_at="2020-01-01T00:00:00Z"), f)
    st_orig = sync.STATUS_PATH
    sync.STATUS_PATH = p
    try:
        bad_issues, _ = wd.inspect()
        check("注入台账停更 → 检出 ledger_old",
              any(x["kind"] == "ledger_old" for x in bad_issues), bad_issues)
    finally:
        sync.STATUS_PATH = st_orig
check("看门狗阈值合理", wd.LEDGER_MAX_AGE >= 3600 and wd.SYNC_MAX_AGE >= 3 * 3600
      and wd.DISPATCH_WINDOW >= 10 * 60)
check("看门狗交叉兜底目标", set(wd.CROSS_WF) == {"auto-recover.yml", "build-watchdog.yml"})

print("\n=== ④ 自动化链路与守护链互保 ===")
hps = rd(".github/workflows/history-pack-sync.yml")
check("同步工作流生成时刷新台账", "python3 scripts/sync_history_full.py --apply" in hps)
check("同步工作流自检台账", "python3 scripts/sync_history_full.py --check" in hps)
check("同步工作流提交清单含台账", hps.count("data/hist_full_status.json \\") >= 2)
check("同步工作流白名单放行台账", "hist_full_status\\.json" in hps)
check("同步工作流仍保留原生成脚本", hps.count("python3 scripts/build_history_full.py\n") == 2)
wf = rd(".github/workflows/hist-full-watchdog.yml")
check("看门狗工作流存在且定时", 'cron: "*/20 * * * *"' in wf)
check("看门狗被高频链路唤醒", all(x in wf for x in
      ["Province Commit Worker", "Fetch Status", "History Day Packs & Version Days"]))
check("看门狗支持显式派发", "repository_dispatch" in wf and "workflow_dispatch" in wf)
check("看门狗并发组隔离", "group: tariff-hist-full-watchdog" in wf)
check("看门狗执行自愈脚本", "python3 scripts/watchdog_hist_full.py --apply" in wf)
check("看门狗提交白名单", "grep -vE '^(((lt|dx|gd)/)?data/hist_full\\.json|data/hist_full_status\\.json)$'" in wf)
check("看门狗二次校验", "python3 scripts/sync_history_full.py --check" in wf)
check("看门狗失败交叉兜底", "auto-recover.yml build-watchdog.yml" in wf)
worker = rd(".github/workflows/prov-commit-worker.yml")
check("抓取汇聚器派发看门狗", "hist-full-watchdog.yml/dispatches" in worker
      and "steps.drain.outputs.merged != '0'" in worker)
bw = rd(".github/workflows/build-watchdog.yml")
check("Build Watchdog 自动启用新工作流", "hist-full-watchdog.yml; do" in bw)
check("Build Watchdog 检查台账心跳", "data/hist_full_status.json" in bw
      and "10800" in bw)
ar = rd("scripts/auto_recover.py")
check("Auto Recover 核心工作流含看门狗", '"hist-full-watchdog.yml"' in ar)
check("Auto Recover 基线含看门狗工作流", '".github/workflows/hist-full-watchdog.yml"' in ar)
check("Auto Recover 派发看门狗自愈", 'stale.append("hist-full-watchdog.yml")' in ar)
guard = rd("scripts/protect_history_assets.py")
check("历史资产闸门保护全量包", 'targets = [d + "/hist_full.json"]' in guard
      and "def full_ok(" in guard)
check("历史资产闸门保护台账", '"data/hist_full_status.json"' in guard)
check("调度归类含看门狗", '"hist-full-watchdog.yml"' in rd("scripts/check_schedule.py"))

print("\n=== ⑤ 前端缓存策略 ===")
for p in ["sw.js", "lt/sw.js", "dx/sw.js", "gd/sw.js"]:
    s = rd(p)
    m = "if (/\\/data\\/hist_full\\.json$/.test(url.pathname))" in s
    check(p + " 全量包网络优先分支", m)
    check(p + " 分支早于通用 data 缓存分支",
          s.find("hist_full\\.json") < s.find("/\\/data\\/[^/]+\\.json$/"))
    check(p + " 缓存版本未回退",
          "var VERSION = 'v32';" in s)

print("\n总计 %d 项，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项：" + "; ".join(FAIL[:20]))
    raise SystemExit(1)
