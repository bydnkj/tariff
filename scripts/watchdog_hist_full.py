#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V21 全量包看门狗：防止「抓取 → 压缩入 hist_full.json」自动化链路失效。

巡检（纯本地、逐字节、不依赖线上服务）：
  A. 包体：四站 <site>/data/hist_full.json 存在、JSON 合法、v/site 正确；
  B. 一致性：用 build_history_full.expected_payload() 重算「当前抓取产物应有
     的包内容」，与落盘包逐字节比对 —— 抓取后漏压、包被覆写、分片补齐后
     没重打，都会在这里被发现；
  C. 灯塔：data/hist_full_status.json 的 sha256 / source_latest_ts / updated_at
     心跳，用于发现「包没变但同步链已停更」；
  D. 链路：history-pack-sync.yml 是否被 GitHub 停用、最近一次成功运行时间。

自愈（--apply）：
  - A/B/C 任一异常 → 调 sync_history_full.build_all() 重建四站包 + 刷新台账；
  - 同步工作流被停用 → API enable；
  - 曾重建 / 同步链停更 / 台账心跳过期 → 派发 history-pack-sync.yml（20 分钟
    去重窗口，避免与汇聚器、Build Watchdog 重复派发形成触发环）；
  - 仍有未解决项 → 交叉唤醒 Auto Recover 与 Build Watchdog，并 ::error:: 退出。

所有 API 动作逐项隔离：GitHub API 抽风只降级为警告，不影响本地重建这条
自愈主路径。用法：
    python3 scripts/watchdog_hist_full.py            # 只巡检
    python3 scripts/watchdog_hist_full.py --apply --summary "$GITHUB_STEP_SUMMARY" --json /tmp/hfw.json
"""
import argparse
import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_history_full as bhf          # noqa: E402
import sync_history_full as sync          # noqa: E402

REPO = os.environ.get("GITHUB_REPOSITORY", "rdtscx/tariff")
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
API = "https://api.github.com/repos/" + REPO
SYNC_WF = "history-pack-sync.yml"
SELF_WF = "hist-full-watchdog.yml"
CROSS_WF = ("auto-recover.yml", "build-watchdog.yml")
# 抓取 2 小时一轮；3 轮没有成功同步即视为链路停更
SYNC_MAX_AGE = 6 * 3600
LEDGER_MAX_AGE = 3 * 3600
DISPATCH_WINDOW = 20 * 60


def utcnow():
    return time.time()


def iso(epoch):
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s):
    try:
        return datetime.datetime.strptime(str(s)[:19].replace("T", " "),
                                          "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=datetime.timezone.utc).timestamp()
    except Exception:
        return 0.0


def api(method, path, data=None, timeout=25):
    """极简 GitHub API 客户端；无令牌或网络异常时抛错，由调用方隔离。"""
    if not TOKEN:
        raise RuntimeError("缺少 GH_TOKEN / GITHUB_TOKEN")
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(API + path, data=body, method=method, headers={
        "Authorization": "Bearer " + TOKEN,
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": "tariff-hist-full-watchdog",
    })
    with urllib.request.urlopen(req, timeout=timeout) as f:
        raw = f.read()
    return json.loads(raw) if raw else {}


class Chain:
    """链路状态与自愈动作，逐项容错。"""

    def __init__(self):
        self.actions = []
        self.errors = []
        self.state = "unknown"
        self.last_success = 0.0
        self.pending = False

    def _act(self, kind, target, detail=""):
        self.actions.append({"kind": kind, "target": target, "detail": detail})

    def probe(self):
        try:
            info = api("GET", "/actions/workflows/" + SYNC_WF)
            self.state = info.get("state", "unknown")
        except Exception as e:
            self.errors.append("同步工作流状态读取失败: %s" % str(e)[:120])
        try:
            runs = api("GET", "/actions/workflows/%s/runs?per_page=30" % SYNC_WF)
            now = utcnow()
            for r in runs.get("workflow_runs", []):
                if r.get("status") in ("in_progress", "queued", "waiting"):
                    self.pending = True
                if r.get("status") == "completed" and r.get("conclusion") == "success":
                    self.last_success = max(self.last_success, parse_iso(r.get("updated_at")))
                # 20 分钟内已有手动派发 → 去重窗口内不再派发
                if (r.get("event") == "workflow_dispatch" and
                        now - parse_iso(r.get("created_at")) < DISPATCH_WINDOW):
                    self.pending = True
        except Exception as e:
            self.errors.append("同步工作流运行记录读取失败: %s" % str(e)[:120])
        return self

    def enable(self):
        if self.state == "active":
            return
        try:
            api("PUT", "/actions/workflows/%s/enable" % SYNC_WF)
            self._act("enable", SYNC_WF, "恢复被停用的同步工作流")
            self.state = "active"
        except Exception as e:
            self.errors.append("启用同步工作流失败: %s" % str(e)[:120])

    def dispatch(self, wf, why):
        try:
            api("POST", "/actions/workflows/%s/dispatches" % wf, {"ref": "main"})
            self._act("dispatch", wf, why)
        except Exception as e:
            self.errors.append("派发 %s 失败: %s" % (wf, str(e)[:120]))


def inspect():
    """返回 (issues, sites_report)。issues 每项含 kind/site/detail/local。"""
    issues, report = [], {}
    snaps = sync.snapshots()
    for site, s in snaps.items():
        st = s["stat"] or {}
        row = {"ok": s["ok"], "det": st.get("det", 0), "cur": st.get("cur", 0),
               "bytes": st.get("bytes", 0), "coverage": st.get("coverage", 0),
               "latest_ts": st.get("latest_ts", ""), "sha256": s["sha256"][:12]}
        report[site] = row
        if not st:
            issues.append({"kind": "source", "site": site,
                           "detail": "history.json 不可读", "local": False})
            continue
        if not s["exists"]:
            issues.append({"kind": "missing", "site": site,
                           "detail": "hist_full.json 缺失", "local": True})
        elif not s["ok"]:
            issues.append({"kind": "stale_pack", "site": site,
                           "detail": "全量包落后于当前抓取产物", "local": True})
        else:
            # 包体自身契约（读落盘实际内容，不读期望文本）
            try:
                with open(s["path"], encoding="utf-8") as f:
                    j = json.load(f)
            except Exception:
                j = None
            if not isinstance(j, dict) or j.get("v") != 20 or j.get("site") != site \
                    or not isinstance(j.get("det"), dict) or not isinstance(j.get("cur"), dict):
                issues.append({"kind": "contract", "site": site,
                               "detail": "包体字段契约异常", "local": True})
    # 灯塔台账
    try:
        with open(sync.STATUS_PATH, encoding="utf-8") as f:
            led = json.load(f)
    except Exception as e:
        led = None
        issues.append({"kind": "ledger_missing", "site": "-",
                       "detail": "hist_full_status.json 不可读: %s" % str(e)[:80],
                       "local": True})
    if isinstance(led, dict):
        exp = sync.expected_status(snaps)
        for site, e in exp["sites"].items():
            g = (led.get("sites") or {}).get(site) or {}
            if g.get("sha256") != e["sha256"]:
                issues.append({"kind": "ledger_sha", "site": site,
                               "detail": "台账 sha256 与全量包不一致", "local": True})
        if (led.get("source_latest_ts") or {}) != exp["source_latest_ts"]:
            issues.append({"kind": "ledger_ts", "site": "-",
                           "detail": "台账源 ts 落后于 history.json", "local": True})
        age = utcnow() - parse_iso(led.get("updated_at", ""))
        if age > LEDGER_MAX_AGE:
            issues.append({"kind": "ledger_old", "site": "-",
                           "detail": "台账心跳停更 %.1f 小时" % (age / 3600), "local": True})
    return issues, report


def heal(chain, first_issues, first_report):
    """执行自愈，返回 (最终 issues, actions)。"""
    actions = []
    local_fix = [x for x in first_issues if x.get("local")]
    if local_fix:
        r = sync.build_all(apply=True)
        actions.append({"kind": "rebuild", "target": "四站 hist_full.json + 灯塔台账",
                        "detail": "重建 %s，台账刷新 %s" % (r["rebuilt"] or "无变化",
                                                          r["status_changed"])})
    chain.probe()
    chain.enable()
    # 曾重建、台账停更、同步链长期无成功运行 → 让整条派生链重跑一次（去重防环）
    age = utcnow() - chain.last_success if chain.last_success else 1e9
    needs_dispatch = bool(local_fix) or age > SYNC_MAX_AGE or chain.state != "active"
    if needs_dispatch and not chain.pending:
        chain.dispatch(SYNC_WF, "全量包自愈后重跑派生同步（去重窗口 %d 分钟）" % (DISPATCH_WINDOW // 60))
    actions.extend(chain.actions)
    issues, report = inspect()
    return issues, actions, report


def write_summary(path, first, final, actions, errors, report, apply_mode):
    if not path:
        return
    lines = ["## 全量包看门狗巡检", "",
             "- 模式：`%s`" % ("自动自愈" if apply_mode else "只读巡检"),
             "- 时间：%s (UTC)" % iso(utcnow()), "",
             "| 站点 | 与抓取产物一致 | det | cur | 覆盖率 | 源最新 ts | 包指纹 |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for site, r in report.items():
        lines.append("| %s | %s | %d | %d | %.2f%% | %s | `%s` |" %
                     (site, "✅" if r["ok"] else "❌", r["det"], r["cur"],
                      r["coverage"], r["latest_ts"], r["sha256"]))
    lines += ["", "### 发现的问题", ""]
    if first:
        for x in first:
            lines.append("- `%s` / %s：%s" % (x["kind"], x["site"], x["detail"]))
    else:
        lines.append("- 无，四站全量包与当前抓取产物逐字节一致，灯塔心跳正常。")
    lines += ["", "### 自愈动作", ""]
    if actions:
        for a in actions:
            lines.append("- `%s` → %s：%s" % (a["kind"], a["target"], a["detail"]))
    else:
        lines.append("- 无需动作。")
    lines += ["", "### 最终结果", "",
              "- 未解决问题：**%d** 项%s" % (len(final), "" if not final else "：" +
                                        "；".join(x["detail"] for x in final[:5]))]
    if errors:
        lines += ["", "### API 降级告警", ""] + ["- " + e for e in errors]
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception as e:
        print("[hist-full-watchdog] summary 写入失败:", e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--summary", default="")
    ap.add_argument("--json", default="")
    a = ap.parse_args()
    first, report = inspect()
    print("[hist-full-watchdog] 巡检发现 %d 项问题" % len(first))
    for x in first:
        print("  -", x["kind"], x["site"], x["detail"])
    chain = Chain()
    if a.apply and first:
        final, actions, report = heal(chain, first, report)
    else:
        chain.probe()
        final, actions = first, []
    errors = chain.errors
    ok = not final
    write_summary(a.summary, first, final, actions, errors, report, a.apply)
    out = {"ok": ok, "apply": a.apply, "issues": first, "unresolved": final,
           "actions": actions, "api_errors": errors, "chain": {
               "sync_state": chain.state,
               "sync_last_success": iso(chain.last_success) if chain.last_success else "",
               "sync_pending_or_dispatched": chain.pending},
           "sites": report}
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps({k: out[k] for k in ("ok", "apply", "actions", "api_errors")},
                     ensure_ascii=False))
    if not ok:
        print("::error::[hist-full-watchdog] 仍有 %d 项未解决，唤醒交叉守护链" % len(final))
        for wf in CROSS_WF:
            chain.dispatch(wf, "全量包自愈未收敛，交叉兜底")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
