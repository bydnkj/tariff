#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线端到端：模拟「上游 indexData 整体超时」验证四层韧性，全程不触碰线上。

覆盖：内置索引兜底 → 重试韧性 → 单板块干净降级（不写旧数据/不推进时间戳）
      → 工作流跳过产物上传 → 自动恢复器补抓动作。
"""
import contextlib
import copy
import io
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "pipelines"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import unicom_pipeline as up
import auto_recover as ar
import gen_prov_workflows as gen

OK = []


def check(cond, name):
    assert cond, "失败: " + name
    OK.append(name)
    print("  ✓ " + name)


# ── 1) 内置索引兜底：真实 indexData 结构等价（31 省 + 22 分类） ──
print("[1] 内置索引兜底")
d = {"data": up.FALLBACK_INDEX}
check(up.valid_index(d), "内置兜底索引结构合法")
jobs = up.build_jobs(d)
cats = up.build_categories(d)
check(len(jobs) == 32 and "quanguo" in jobs and "jilin" in jobs, "省份表 31 省 + 全网")
check(len(cats) == 22, "分类枚举 22 个")
check(not up.valid_index({"data": {"provinceList": [], "levelList": []}}), "残缺索引被拒绝")
check(up.is_network_error(TimeoutError("The read operation timed out")), "超时判为网络故障")
check(not up.is_network_error(KeyError("missing_field")), "代码缺陷不判为网络故障")


# ── 2) load_index 降级：api 连续超时后退到内置兜底 ──
print("[2] indexData 整体超时时的索引降级")
tmp = tempfile.mkdtemp(prefix="up_idx_")
orig_api = up.api
up.api = lambda *a, **k: (_ for _ in ()).throw(TimeoutError("The read operation timed out"))
up.INDEX_DEGRADED = False
try:
    got = up.load_index(tmp)
finally:
    up.api = orig_api
check(up.INDEX_DEGRADED, "标记索引降级")
check(up.valid_index(got) and len(up.build_jobs(got)) == 32, "降级仍能构造完整省份表")
check(not os.path.isfile(os.path.join(tmp, up.INDEX_CACHE)), "上游失败时不写缓存")
shutil.rmtree(tmp, ignore_errors=True)


# ── 3) 完整 main()：两类上游故障 → 干净降级，不改任何展示数据 ──
print("[3] 完整管线故障演练（模拟 2026-12-22 10:01 场景）")


def boom(*a, **k):
    raise TimeoutError("The read operation timed out")


def scenario(index_ok):
    """index_ok=True：indexData 正常但业务接口被限流；False：上游整体超时。"""
    tmp = tempfile.mkdtemp(prefix="up_main_")
    items = [{"id": "BIZ-1", "title": "存量业务", "firstLevel": "套餐",
              "detail": {"price": "99"}}]
    for name, obj in (
            ("jilin.json", {"scope": "jilin", "items": items,
                            "timestamp": "2026-12-22 00:01:35"}),
            ("latest.json", {"sections": [{"section": "jilin", "total": 1,
                                           "updated": "2026-12-22 00:01:35"}],
                             "updated": "2026-12-22 00:01:35"}),
            ("history.json", [{"ts": "2026-12-22 00:01:35", "jilin": {"added": 1}}])):
        up.save(os.path.join(tmp, name), obj)
    watched = ("jilin.json", "latest.json", "history.json")
    before = {f: open(os.path.join(tmp, f), "rb").read() for f in watched}
    for f in watched:
        os.utime(os.path.join(tmp, f), (time.time() - 7200, time.time() - 7200))
    mtime_before = {f: os.stat(os.path.join(tmp, f)).st_mtime for f in watched}

    if os.path.isfile("/tmp/prov_degraded"):
        os.remove("/tmp/prov_degraded")
    orig = (up.api, up._get, up._post, up.time.sleep, sys.argv)
    up.api = (lambda path, q="", retries=None: json.load(open("/tmp/idx.json"))) \
        if index_ok else boom
    up._get = boom          # 采集阶段断网，避免演练真的去抓上游
    up._post = boom
    up.time.sleep = lambda *a: None
    up.INDEX_DEGRADED = False
    up.NETWORK_FAILURES.clear()
    sys.argv = ["unicom_pipeline.py", "--prev-dir", tmp, "--out-dir", tmp,
                "--scopes", "jilin"]
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = up.main()
        out = buf.getvalue()
    finally:
        up.api, up._get, up._post, up.time.sleep, sys.argv = orig
    res = {"rc": rc, "out": out, "idx": up.INDEX_DEGRADED,
           "net": list(up.NETWORK_FAILURES), "flag": os.path.isfile("/tmp/prov_degraded"),
           "tmp": tmp, "before": before, "mtime": mtime_before, "watched": watched}
    return res


for label, index_ok in (("上游整体超时", False), ("indexData 正常但业务接口限流", True)):
    print("  -- 场景: " + label)
    r = scenario(index_ok)
    check(r["rc"] is None, label + "：main 正常返回，不产生 run failure")
    check(r["idx"] == (not index_ok), label + "：索引降级判定正确")
    check(bool(r["net"]), label + "：采集阶段网络异常被识别")
    check(r["flag"], label + "：写入工作流可读的降级标记")
    check("::warning::[降级]" in r["out"], label + "：日志 warning 明确可见")
    for f in r["watched"]:
        p = os.path.join(r["tmp"], f)
        check(open(p, "rb").read() == r["before"][f] and
              os.stat(p).st_mtime == r["mtime"][f],
              label + "：展示数据未被重写 " + f)
    if not index_ok:
        check(not os.path.isfile(os.path.join(r["tmp"], up.INDEX_CACHE)),
              "上游整体故障时未写出索引缓存")
    else:
        check(os.path.isfile(os.path.join(r["tmp"], up.INDEX_CACHE)),
              "索引正常时写出本轮缓存供降级复用")
    shutil.rmtree(r["tmp"], ignore_errors=True)
    os.remove("/tmp/prov_degraded")


# ── 4) 工作流侧：抖动、降级探测、打包条件 ──
print("[4] 129 个工作流韧性步骤")
wf = gen.expected()
check(len(wf) == 129, "129 个分省任务齐全")
check(all("抓取错峰抖动" in t and "$GITHUB_RUN_ID % 41" in t for t in wf.values()),
      "全部任务含 0~40s run_id 错峰抖动")
check(all("上游降级探测" in t and "id: degraded" in t for t in wf.values()),
      "全部任务含降级探测")
check(all(t.count("steps.degraded.outputs.skip != '1'") == 2 for t in wf.values()),
      "打包与上传均受降级标记控制")
uni = wf["prov-unicom-jilin.yml"]
check("unicom_pipeline.py --prev-dir ../lt/data" in uni, "沿用现有联通管线与参数")


# ── 5) 自动恢复器：分省失败自动补抓 ──
print("[5] 自动恢复器补抓决策")
now = time.time()
files = {p: {"ok": True, "reason": "ok", "sha": "g-" + p, "size": 10000,
             "metrics": {"sections": 32, "prov_total": 40000, "size": 10000}}
         for p in ar.CRITICAL}
base = {"now": now, "files": files,
        "workflows": {"total": 152, "prov": 129, "inactive": [], "missing": [],
                      "prov_inactive": [],
                      "byfile": {"prov-unicom-jilin.yml": {"name": "分省抓取 · 联通 吉林（jilin）",
                                                            "state": "active"}}},
        "runs": {"count": 200, "zombies": [], "failures": [],
                 "prov_recent_success": 129, "worker_running": 0, "worker_last": now,
                 "watchdog_last": now, "running_by_wf": {}, "watchdog_silence": False},
        "artifacts": {"pending": 0, "oldest_age": 0},
        "pages": {"ok": True, "reason": "ok"},
        "freshness": {"ages": {}, "worst_age": 600, "worst_site": "data"},
        "beat": {"in_window": True, "since": 100},
        "errors": [], "stale_sync": [], "deep": True, "head": "HEAD"}
a0, u0, _ = ar.decide(base, {"files": {}}, {"cooldowns": {}}, now)
check(not a0 and not u0, "健康态零动作")
bad = copy.deepcopy(base)
bad["runs"]["failures"] = [("分省抓取 · 联通 吉林（jilin）", "failure", 50950058136),
                           ("分省抓取 · 联通 吉林（jilin）", "failure", 50950058137),
                           ("Fetch Status", "failure", 1)]
a1, u1, _ = ar.decide(bad, {"files": {}}, {"cooldowns": {}}, now)
disp = [x for x in a1 if x["kind"] == "dispatch" and
        x["target"] == "prov-unicom-jilin.yml"]
check(len(disp) == 1, "同一失败板块只重派一次（去重）")
check(not any(x["target"] == "fetch-status.yml" for x in a1), "非分省失败不误派")
cool = {"cooldowns": {"dispatch:prov-unicom-jilin.yml": now - 60}}
a2, _, sk = ar.decide(bad, {"files": {}}, cool, now)
check(not any(x["target"] == "prov-unicom-jilin.yml" for x in a2) and
      any(x["target"] == "prov-unicom-jilin.yml" for x in sk), "冷却期内不重复重派")
run = copy.deepcopy(bad)
run["runs"]["running_by_wf"]["prov-unicom-jilin.yml"] = 1
a3, _, _ = ar.decide(run, {"files": {}}, {"cooldowns": {}}, now)
check(not any(x["target"] == "prov-unicom-jilin.yml" for x in a3), "已有运行中任务不重复重派")

print("\n全部通过：%d 项断言" % len(OK))
