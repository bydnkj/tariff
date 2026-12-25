#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回归：抓取百分比必须为真实数据（__V29_REAL_PROGRESS），严禁时间估算。"""
import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ok = fail = 0


def check(cond, label):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL:", label)


def load_module(name, relpath):
    spec = importlib.util.spec_from_file_location(name, str(ROOT / relpath))
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def main():
    rep_mod = load_module("fetch_progress_reporter", "pipelines/fetch_progress_reporter.py")
    prog = load_module("build_fetch_progress", "scripts/build_fetch_progress.py")

    # 1) 上报器：只按真实完成板块计数，不产生任何时间估算
    old_env = {k: os.environ.get(k) for k in ("TARIFF_PROGRESS_SITE", "GITHUB_TOKEN", "GITHUB_RUN_ID")}
    orig_put = rep_mod.ProgressReporter._put
    puts = []

    def fake_put(self, done):
        payload = self._payload(done)
        self._last_sig = (payload["done"], payload["total"], payload["state"],
                          tuple(payload["done_sections"]))
        puts.append(payload)
        return payload

    rep_mod.ProgressReporter._put = fake_put
    try:
        for k in old_env:
            os.environ.pop(k, None)
        r = rep_mod.ProgressReporter("mobile", 32)
        check(not r.enabled, "无显式站点标识时禁用上报")
        check(r._payload(9)["pct"] == 28, "真实 9/32 = 28%")
        check(r._payload(32)["pct"] == 100, "真实 32/32 = 100%")
        check("elapsed" not in r._payload(9) and "avg" not in r._payload(9), "上报内容不含估算字段")

        os.environ["TARIFF_PROGRESS_SITE"] = "mobile"
        os.environ["GITHUB_TOKEN"] = "fake-token"
        os.environ["GITHUB_RUN_ID"] = "12345"
        r = rep_mod.ProgressReporter("mobile", 32)
        check(r.enabled, "显式注入站点/令牌/运行 ID 时启用上报")
        check(r.advance("quanguo") == 1, "真实完成第 1 个板块")
        check(r.advance("quanguo") == 1, "同板块重复调用不虚增")
        check(r.advance("beijing") == 2, "真实完成第 2 个板块")
        check(r._last_sig[0] == 2, "上报计数与真实板块数一致")
        r.finish()
        check(r.state == "finished" and r._payload(2)["done"] == 2,
              "收尾不把未完成板块伪造成 100%")
        check(all(x["pct"] == round(x["done"] * 100 / 32) for x in puts),
              "每次上报百分比均严格等于真实完成板块数/总数")
        # 网络异常绝不影响抓取主流程
        rep_mod.ProgressReporter._put = orig_put
        orig_urlopen = rep_mod.urllib.request.urlopen

        def boom(*a, **kw):
            raise RuntimeError("network down")

        rep_mod.urllib.request.urlopen = boom
        try:
            check(r._put(2) is not None, "上报网络异常被捕获，不影响抓取")
        finally:
            rep_mod.urllib.request.urlopen = orig_urlopen
    finally:
        rep_mod.ProgressReporter._put = orig_put
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # 2) 汇总器：所有百分比分支均为真实源；无真实数据必须 pct=None
    cs = prog.compute_site
    running = {"id": 777, "status": "in_progress"}
    completed = {"id": 777, "status": "completed", "conclusion": "success"}

    info, src = cs("mobile", "移动", running, [],
                   False, "rdtscx/tariff", "", "22:51:17", {})
    check(src == "unknown" and info["pct"] is None, "运行中无真实上报时 pct 为 null（不估算）")

    # 模拟匹配 run_id 的真实上报
    calls = {"report": {"site": "mobile", "run_id": "777", "done": 12, "total": 32}}
    real_report_of = prog.real_report_of
    prog.real_report_of = lambda *a, **kw: calls["report"]
    try:
        info, src = cs("mobile", "移动", running, [],
                       False, "rdtscx/tariff", "", "22:51:17", {})
        check(src == "report" and info["pct"] == 38 and info["done"] == 12,
              "运行中取真实上报 12/32 = 38%")
        calls["report"] = {"site": "mobile", "run_id": "999", "done": 30, "total": 32}
        info, src = cs("mobile", "移动", running, [],
                       False, "rdtscx/tariff", "", "22:51:17", {})
        check(src == "unknown" and info["pct"] is None, "旧 run 残留上报不得冒用")
    finally:
        prog.real_report_of = real_report_of

    info, src = cs("mobile", "移动", completed, [],
                   False, "rdtscx/tariff", "", "22:51:17", {})
    check(src == "workflow" and info["state"] == "done" and info["pct"] == 100,
          "主工作流真实完成后 100%")

    prov = [{"name": "分省抓取 · 移动 湖南", "status": "completed"},
            {"name": "分省抓取 · 移动 广东", "status": "completed"},
            {"name": "分省抓取 · 移动 北京", "status": "in_progress"}]
    info, src = cs("mobile", "移动", None, prov,
                   False, "rdtscx/tariff", "", "22:51:17", {})
    check(src == "prov" and info["state"] == "running" and info["pct"] == 6
          and info["done"] == 2, "分省链路取真实完成数 2/32 = 6%")

    # 3) 源码审计：彻底移除时间估算
    prog_src = (ROOT / "scripts/build_fetch_progress.py").read_text("utf-8")
    check("__V29_REAL_PROGRESS" in prog_src and '"real-data-only"' in prog_src, "汇总脚本真实数据标记")
    for bad in ("elapsed * 100", "max(avg, 120)", "main_wf_info", "avg = sum"):
        check(bad not in prog_src, "汇总脚本不含估算逻辑: %s" % bad)
    check("progress/%s.json" % "" in prog_src or '"progress/%s.json"' in prog_src,
          "汇总脚本读取管线真实上报")

    # 4) 四条管线与工作流接入
    for rel, site in (
        ("pipelines/mobile/fetcher.py", "mobile"),
        ("pipelines/unicom_pipeline.py", "unicom"),
        ("pipelines/telecom_pipeline.py", "telecom"),
        ("pipelines/gb_pipeline.py", "gb"),
    ):
        src = (ROOT / rel).read_text("utf-8")
        check("ProgressReporter" in src, "%s 接入真实上报" % rel)
    pc = (ROOT / "pipelines/parallel_common.py").read_text("utf-8")
    check("on_progress" in pc and 'st == "ok"' in pc, "小段并行回调仅计真实成功板块")
    for wf, site in (
        ("mobile-build.yml", "mobile"),
        ("unicom-build.yml", "unicom"),
        ("telecom-build.yml", "telecom"),
        ("gb-build.yml", "gb"),
    ):
        src = (ROOT / ".github/workflows" / wf).read_text("utf-8")
        check('TARIFF_PROGRESS_SITE: "%s"' % site in src and "GITHUB_TOKEN:" in src,
              "%s 注入真实上报凭据" % wf)
    hb = (ROOT / ".github/workflows/ops-heartbeat.yml").read_text("utf-8")
    check("SLEEP=$(( LEFT < 60 ? LEFT : 60 ))" in hb, "心跳 60 秒轮询真实进度")

    # 5) 前端：pct=null 不画假百分比
    html = (ROOT / "index.html").read_text("utf-8")
    check("__V29_REAL_PROGRESS" in html, "前端真实进度标记")
    check("stpgIndet" in html and ".st-pgf.indet" in html, "无真实数据时不确定态样式")
    check("正在抓取 · 进度采集中" in html, "无真实数据时文案")
    check("typeof p.pct === \"number\"" in html and "realPct === null" in html,
          "前端仅接受数字型真实百分比")

    # 6) 线上快照格式
    snap = json.loads((ROOT / "data/fetch_progress.json").read_text("utf-8"))
    check(snap.get("__V29_REAL_PROGRESS") is True and snap.get("policy") == "real-data-only",
          "进度快照声明真实数据策略")
    for key in ("mobile", "unicom", "telecom", "gb"):
        p = snap["sites"][key]
        check(p["source"] in ("prov", "report", "workflow", "unknown"), "%s 来源可审计" % key)
        check(p["pct"] is None or 0 <= p["pct"] <= 100, "%s 百分比合法或为 null" % key)
        if p["state"] == "running" and p["pct"] is not None:
            check(p["done"] is not None and p["total"] is not None
                  and p["pct"] == round(p["done"] * 100 / p["total"]),
                  "%s 运行中百分比等于真实完成数/总数" % key)

    print("RESULT %d/%d" % (ok, ok + fail))
    return 0 if not fail else 1


if __name__ == "__main__":
    sys.exit(main())
