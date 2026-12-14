#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GitHub Actions 日志文件检查与详细报表生成。

用途：按时间区间拉取 rdtscx/tariff 的全部工作流运行记录，下载失败/异常运行的
日志压缩包，提取日志中的主要内容与错误线索，规则化识别「错误逻辑 / bug」，
生成一份结构化 Markdown 报表（同时输出 JSON 摘要）。

供 .github/workflows/log-report.yml 定时调用，也可本地手动运行：
  python3 scripts/log_audit.py --since 2026-12-12T00:00:00Z \
      --until 2026-12-20T15:00:00Z --out reports/log-report-20261220.md
"""
import argparse
import datetime as dt
import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = os.environ.get("GITHUB_REPOSITORY", "rdtscx/tariff")
API = "https://api.github.com"

# 日志中需要重点摘录的「主要内容」关键字
MAIN_PATTERNS = [
    (re.compile(r"\[update-pack\]", re.I), "更新包生成"),
    (re.compile(r"\[pack-check\]", re.I), "更新包清单自检"),
    (re.compile(r"\[(移动|联通|电信|广电)\] updated", re.I), "抓取结果"),
    (re.compile(r"\[无数据\]|\[缺板块\]|failed_scopes|partial_scopes", re.I), "板块/省份失败"),
    (re.compile(r"RuntimeError|Traceback|sys\.exit\(1\)", re.I), "脚本异常"),
    (re.compile(r"::error::", re.I), "工作流标注错误"),
    (re.compile(r"chore\(status\)|fetch\+build|chore\(data\)|\[status\]", re.I), "提交/状态"),
    (re.compile(r"\[build\]|build_site|同步站点|semantic changes", re.I), "构建步骤"),
    (re.compile(r"\[watchdog\]|\[heartbeat\]|重新启用|取消僵尸|自愈", re.I), "兜底/心跳"),
    (re.compile(r"Process completed with exit code", re.I), "步骤退出码"),
    (re.compile(r"heartbeat|心跳|freshness|陈旧|闸门|重新触发|触发", re.I), "心跳/新鲜度闸门"),
    (re.compile(r"pages|deploy|artifact|jekyll|static|部署|上传", re.I), "Pages 部署"),
    (re.compile(r"^Run |^Starting|^Completed|Job is|Set up job|Post job", re.I), "步骤生命周期"),
    (re.compile(r"git (add|commit|push)|nothing to commit|chore\(|fetch\+build", re.I), "提交动作"),
]

# 规则化「错误逻辑 / bug」识别：命中即列为问题，并附已知修复状态
BUG_RULES = [
    {
        "id": "STRICT_GATE",
        "pattern": re.compile(r"移动全量抓取不完整|禁止半量提交|failed_cats", re.I),
        "title": "「任一省份/分类失败即整轮拒绝」闸门过严导致停更",
        "fix": "四管线改为容忍少量失败 + 定点重抓，仅大面积失败才整轮拒绝（MAX_SKIPPED_SECTIONS / MAX_FAILED_SCOPES）",
        "status": "已修复并上线 a2a422d7",
    },
    {
        "id": "PACK_STALE",
        "pattern": re.compile(r"\[update-pack\] \w+ semantic changes: 0, skip", re.I),
        "title": "无语义变化时跳过，导致更新包清单版本停滞于旧版本",
        "fix": "build_update_pack.py 每轮刷新清单，版本前进但无语义变化时生成只含 latest.json 的极小标记包",
        "status": "已修复并上线 a2a422d7",
    },
    {
        "id": "PACK_CHECK_FAIL",
        "pattern": re.compile(r"\[pack-check\] FAIL", re.I),
        "title": "更新包清单自检不通过（版本落后 / 坏包 / 缺包）",
        "fix": "check_update_pack.py 在四工作流提交前自检，失败打 ::error:: 但不阻断数据提交",
        "status": "已加自检；出现时按报表明细定位",
    },
    {
        "id": "GZIP_FAIL",
        "pattern": re.compile(r"gzip 压缩不可用|gzip 解压回环不一致", re.I),
        "title": "gzip 压缩/解压回环异常",
        "fix": "gzip_safe() 确定性 gzip(mtime=0) + 解压回环校验 + level 6→1 降级",
        "status": "已修复并上线 a2a422d7",
    },
    {
        "id": "TIMEOUT",
        "pattern": re.compile(r"TimeoutError|超时|timed out|AbortSignal|8s", re.I),
        "title": "请求/线路超时",
        "fix": "line-router.js 8s 超时换线 + 连续 3 次失败择优备用线路；update-client.js 45s 包超时",
        "status": "已上线容灾；持续观察",
    },
    {
        "id": "HTTP_ERR",
        "pattern": re.compile(r"HTTP [45]\d\d|429 Too Many|源站限流|IP\+UA 限流|rate limit", re.I),
        "title": "源站/接口返回错误或限流",
        "fix": "管线重试 + 保留旧快照；备用数据线路 jsDelivr / raw.githubusercontent",
        "status": "已有容灾；持续观察",
    },
    {
        "id": "STEP_FAIL",
        "pattern": re.compile(r"Process completed with exit code 1", re.I),
        "title": "工作流步骤以非零退出码结束",
        "fix": "按报表中「失败运行明细」定位到具体 step 后处理",
        "status": "需结合明细判断",
    },
]


def iso(s):
    return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def http_json(path, token, params=None):
    url = API + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    ctx = ssl.create_default_context()
    ca = os.environ.get("REQUESTS_CA_BUNDLE")
    if ca:
        try:
            ctx.load_verify_locations(cafile=ca)
        except Exception:
            pass
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "tariff-log-audit"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, headers=headers)
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx))
    with opener.open(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_runs(token, since, until):
    out, page = [], 1
    while page <= 20:
        data = http_json("/repos/%s/actions/runs" % REPO, token,
                         {"per_page": 100, "page": page})
        runs = data.get("workflow_runs") or []
        if not runs:
            break
        out.extend(runs)
        if iso(runs[-1]["created_at"]) < since:
            break
        page += 1
    return [r for r in out if since <= iso(r["created_at"]) <= until]


def download_logs(run_id, token, workdir):
    """下载并解压某个 run 的日志，返回 {文件名: 文本}。失败返回 {}。"""
    zpath = workdir / ("%s.zip" % run_id)
    cmd = ["curl", "-sL", "--max-time", "90", "-o", str(zpath),
           "-H", "Accept: application/vnd.github+json"]
    if token:
        cmd += ["-H", "Authorization: Bearer " + token]
    cmd.append(API + "/repos/%s/actions/runs/%s/logs" % (REPO, run_id))
    try:
        subprocess.run(cmd, check=False, timeout=110, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        if not zpath.is_file() or zpath.stat().st_size < 100:
            return {}
        texts = {}
        with zipfile.ZipFile(zpath) as z:
            for n in z.namelist():
                if not n.endswith(".txt"):
                    continue
                try:
                    texts[n] = z.read(n).decode("utf-8", "replace")
                except Exception:
                    pass
        return texts
    except Exception:
        return {}
    finally:
        try:
            zpath.unlink()
        except Exception:
            pass


def strip_ts(line):
    return re.sub(r"^\d{4}-\d{2}-\d{2}T[\d:.]+Z\s*", "", line).rstrip()


def digest(text, limit=26):
    """从一份日志里抽取『主要内容』：命中关键模式的行 + 通用兜底行。"""
    hits, seen, fallback = [], set(), []
    for ln in text.splitlines():
        s = strip_ts(ln)
        if not s or len(s) > 400:
            continue
        if s.startswith("##[command]") or s.startswith("##[group]") or s.startswith("##[endgroup]"):
            continue
        matched = None
        for pat, tag in MAIN_PATTERNS:
            if pat.search(s):
                matched = tag
                break
        if matched:
            key = s[:160]
            if key not in seen:
                seen.add(key)
                hits.append((matched, s[:260]))
        elif len(s) > 12 and len(fallback) < 10:
            fallback.append(("日志正文", s[:260]))
    if len(hits) < 6:
        joins = [x for x in fallback if x[1][:160] not in seen][:6 - len(hits)]
        hits.extend(joins)
    return hits[:limit]


def scan_bugs(texts):
    found = defaultdict(list)
    for name, text in texts.items():
        for rule in BUG_RULES:
            for m in rule["pattern"].finditer(text):
                ln = text.count("\n", 0, m.start())
                lines = text.splitlines()
                ctx = strip_ts(lines[ln])[:260] if ln < len(lines) else ""
                if ctx and ctx not in found[rule["id"]]:
                    found[rule["id"]].append(ctx)
                break
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2026-12-12T00:00:00Z")
    ap.add_argument("--until", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--json-out", default="")
    ap.add_argument("--max-logs", type=int, default=20)
    ap.add_argument("--token", default=os.environ.get("GITHUB_TOKEN", ""))
    args = ap.parse_args()

    since = iso(args.since)
    until = iso(args.until) if args.until else dt.datetime.now(dt.timezone.utc)
    out = Path(args.out) if args.out else ROOT / ("reports/log-report-%s.md" % until.strftime("%Y%m%d"))
    out.parent.mkdir(parents=True, exist_ok=True)

    runs = fetch_runs(args.token, since, until)
    print("[log-audit] 区间 %s ~ %s，运行记录 %d 条" % (since.isoformat(), until.isoformat(), len(runs)))

    by_name = Counter(r["name"] for r in runs)
    by_conclusion = Counter(str(r["conclusion"]) for r in runs)
    by_event = Counter(r["event"] for r in runs)
    by_day = Counter(iso(r["created_at"]).strftime("%Y-%m-%d") for r in runs)
    durations = []
    for r in runs:
        try:
            durations.append((iso(r["updated_at"]) - iso(r["run_started_at"])).total_seconds())
        except Exception:
            pass

    # 需要下载日志的运行：失败/超时优先且最新优先，再补抓取/构建/心跳类取消运行。
    # 早期版本按时间正序取前 N 个，导致关键的失败运行（如 15:08 移动抓取失败）被漏检。
    failed = [r for r in runs if r["conclusion"] in ("failure", "timed_out", "action_required")]
    cancelled = [r for r in runs if r["conclusion"] == "cancelled"
                 and re.search(r"Fetch|Build|Watchdog|Heartbeat", r["name"], re.I)]
    # 成功抓取运行也要抽查：更新包生成、清单自检、[移动] updated 等「主要内容」只在成功日志里。
    succeeded = [r for r in runs if r["conclusion"] == "success"
                 and re.search(r"Fetch & Build", r["name"], re.I)]
    targets = sorted(failed, key=lambda r: r["created_at"], reverse=True)
    targets += sorted(succeeded, key=lambda r: r["created_at"], reverse=True)[:10]
    targets += sorted(cancelled, key=lambda r: r["created_at"], reverse=True)
    targets = targets[:args.max_logs]
    print("[log-audit] 待检查日志运行 %d 个" % len(targets))

    workdir = Path(tempfile.mkdtemp(prefix="tariff-log-"))
    details, bugs = [], defaultdict(list)
    for r in targets:
        texts = download_logs(r["id"], args.token, workdir)
        main_lines = []
        for name, text in sorted(texts.items()):
            main_lines.extend(digest(text, 18))
        for rule_id, lines in scan_bugs(texts).items():
            for ln in lines[:4]:
                if ln not in bugs[rule_id]:
                    bugs[rule_id].append(ln)
        details.append({
            "id": r["id"], "name": r["name"], "conclusion": r["conclusion"],
            "event": r["event"], "created_at": r["created_at"],
            "head_sha": (r.get("head_sha") or "")[:9],
            "html_url": r.get("html_url", ""),
            "log_files": sorted(texts.keys()),
            "main": [{"tag": t, "line": l} for t, l in main_lines[:22]],
        })

    # ---- 生成报表 ----
    L = []
    L.append("# 日志文件检查报表 · tariff 站点")
    L.append("")
    L.append("> 检查区间：**%s ~ %s**（UTC）  " % (since.strftime("%Y-%m-%d %H:%M:%S"),
                                                until.strftime("%Y-%m-%d %H:%M:%S")))
    L.append("> 生成时间：%s  " % dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"))
    L.append("> 数据来源：GitHub Actions 运行记录与运行日志（`/repos/%s/actions/runs`）  " % REPO)
    L.append("> 覆盖工作流运行 **%d** 次，下载检查日志包 **%d** 个" % (len(runs), len(targets)))
    L.append("")
    L.append("## 一、运行记录总览")
    L.append("")
    L.append("| 指标 | 数值 |")
    L.append("| --- | --- |")
    L.append("| 运行总数 | %d |" % len(runs))
    L.append("| 成功 | %d |" % by_conclusion.get("success", 0))
    L.append("| 失败 | %d |" % by_conclusion.get("failure", 0))
    L.append("| 取消 | %d |" % by_conclusion.get("cancelled", 0))
    L.append("| 运行中 | %d |" % by_conclusion.get("None", 0))
    L.append("| 平均单次耗时 | %.1f 分钟 |" % (sum(durations) / len(durations) / 60 if durations else 0))
    L.append("| 最长单次耗时 | %.1f 分钟 |" % (max(durations) / 60 if durations else 0))
    L.append("")
    L.append("### 按工作流")
    L.append("")
    L.append("| 工作流 | 次数 |")
    L.append("| --- | ---: |")
    for k, v in by_name.most_common():
        L.append("| %s | %d |" % (k, v))
    L.append("")
    L.append("### 按触发方式 / 按日期")
    L.append("")
    L.append("| 触发方式 | 次数 |")
    L.append("| --- | ---: |")
    for k, v in by_event.most_common():
        L.append("| %s | %d |" % (k, v))
    L.append("")
    L.append("| 日期(UTC) | 运行次数 |")
    L.append("| --- | ---: |")
    for k in sorted(by_day):
        L.append("| %s | %d |" % (k, by_day[k]))
    L.append("")
    L.append("说明：`pages build and deployment` 的 cancelled 多为同并发组新构建覆盖旧构建，"
             "`Fetch Status` / `Mobile Heartbeat` 的 cancelled 多为 `workflow_run` 并发组互斥，均属预期行为。")
    L.append("")
    L.append("## 二、错误逻辑 / Bug 检查")
    L.append("")
    if not bugs:
        L.append("本区间日志中**未发现**规则库内的错误逻辑或 bug 特征。")
    else:
        L.append("| 编号 | 问题 | 命中日志行(节选) | 修复措施 | 状态 |")
        L.append("| --- | --- | --- | --- | --- |")
        for rule in BUG_RULES:
            if rule["id"] not in bugs:
                continue
            ctx = "；".join("`%s`" % x[:120] for x in bugs[rule["id"]][:2])
            L.append("| %s | %s | %s | %s | %s |" %
                     (rule["id"], rule["title"], ctx.replace("|", "\\|"),
                      rule["fix"], rule["status"]))
    L.append("")
    L.append("### 已修复项（本次上线）")
    L.append("")
    L.append("1. **四站停更根因**：提交 `403019c4` 引入的「禁止半量提交」把任一省份/分类失败写成整轮 "
             "`RuntimeError`，与源站按 IP+UA 限流冲突；现改为容忍少量失败、定点重抓、大面积故障才拒绝。")
    L.append("2. **广电站更新包清单停更**：`[update-pack] gb semantic changes: 0, skip` 使清单停在 "
             "`2026-12-11 10:59:12` 而 `latest.json` 已到次日；现每轮刷新清单并生成极小标记包。")
    L.append("3. **自动压缩可用性**：确定性 gzip + 解压回环校验 + 失败降级，新增 `check_update_pack.py` 清单自检。")
    L.append("4. **增量客户端**：流式解压、最新优先、首包先展示、单包超时、部分成功安全推进版本、"
             "不支持流式解压时回落普通载入。")
    L.append("5. **线路择优**：`line-router.js` 8s 超时换线、连续 3 次失败 10 分钟内择优备用线路。")
    L.append("")
    L.append("## 三、失败 / 异常运行明细与日志主要内容")
    L.append("")
    if not details:
        L.append("本区间无需下载日志的失败/异常运行。")
    for d in details:
        L.append("### %s · `%s` · %s" % (d["name"], d["id"], d["conclusion"]))
        L.append("")
        L.append("- 时间：%s；触发：%s；提交：`%s`" % (d["created_at"], d["event"], d["head_sha"]))
        L.append("- 日志文件：%s" % (", ".join("`%s`" % f for f in d["log_files"]) or "（日志已过期或不可下载）"))
        if d["main"]:
            L.append("")
            L.append("| 类别 | 日志主要内容 |")
            L.append("| --- | --- |")
            for x in d["main"]:
                L.append("| %s | %s |" % (x["tag"], x["line"].replace("|", "\\|")[:240]))
        L.append("")
    L.append("## 四、结论与后续")
    L.append("")
    L.append("- 区间内真实失败运行 **%d** 次；取消运行以 Pages 构建并发覆盖与心跳/workflow_run 互斥为主，非故障。" %
             by_conclusion.get("failure", 0))
    L.append("- 已识别并修复的错误逻辑见第二节；剩余 `HTTP_ERR` / `TIMEOUT` 类由线路容灾与重试兜底，持续观察。")
    L.append("- 报表由 `scripts/log_audit.py` 生成，可由 `.github/workflows/log-report.yml` 定时重跑。")
    L.append("")

    out.write_text("\n".join(L), encoding="utf-8")
    print("[log-audit] 报表已写入", out, out.stat().st_size, "bytes")

    summary = {
        "repo": REPO, "since": since.isoformat(), "until": until.isoformat(),
        "runs": len(runs), "by_name": dict(by_name), "by_conclusion": dict(by_conclusion),
        "bugs": {k: v[:4] for k, v in bugs.items()},
        "details": [{"id": d["id"], "name": d["name"], "conclusion": d["conclusion"],
                     "created_at": d["created_at"], "main_count": len(d["main"])} for d in details],
        "report": str(out),
    }
    if args.json_out:
        jp = Path(args.json_out)
        jp.parent.mkdir(parents=True, exist_ok=True)
        jp.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print("[log-audit] JSON 摘要已写入", jp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
