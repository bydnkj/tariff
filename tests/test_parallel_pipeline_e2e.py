# -*- coding: utf-8 -*-
"""改造后电信/广电线 main() 全流程离线模拟（真实管线逻辑，抓取函数打桩）。

覆盖：小段并行落盘 / diff / 失败板块保留旧数据 / 预算降级不被否决 /
跨轮未完成板块轮转 / 无竞态写入。
"""
import importlib.util
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipelines"))
FAIL = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(extra)) if not cond else ""))
    if not cond:
        FAIL.append(name)


def load(name, path):
    s = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def item(i, scope, tag="A"):
    return {"id": "%s-%s-%d" % (scope, tag, i),
            "title": "%s 在售套餐 %s%d" % (scope, tag, i),
            "fee": "%d元/月" % (10 + i),
            "firstLevel": "套餐", "secondLevel": "4G",
            "detail": {"name": "%s 在售套餐 %s%d" % (scope, tag, i),
                       "reportNo": "NO-%s-%s-%d" % (scope, tag, i),
                       "feesStandard": "%d元/月" % (10 + i), "onDate": "2026年12月1日"}}


def prepare(mod, d, scopes, n=4, tag="A"):
    prev = os.path.join(d, "prev")
    out = os.path.join(d, "out")
    os.makedirs(prev, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    for sc in scopes:
        mod.save(os.path.join(prev, sc + ".json"),
                 {"scope": sc, "timestamp": "2026-12-19 00:00:00",
                  "items": [item(i, sc, tag) for i in range(n)]})
    mod.save(os.path.join(prev, "history.json"), [])
    mod.save(os.path.join(prev, "_miss.json"), {})
    return prev, out


def run_main(mod, prev, out, extra=None):
    argv = ["x", "--prev-dir", prev, "--out-dir", out]
    old = sys.argv
    sys.argv = argv
    try:
        mod.main()
        return 0
    except SystemExit as e:
        return e.code or 0
    finally:
        sys.argv = old


# ══════════ 电信 ══════════
t = load("telecom_pipeline", os.path.join(ROOT, "pipelines", "telecom_pipeline.py"))
TS = ["quanguo", "beijing", "hunan", "guangdong", "sichuan", "jiangsu"]
t.SCOPES = {k: t.SCOPES[k] for k in TS}   # 缩小到 6 个板块，加速离线模拟
os.environ["TELECOM_SCOPE_WORKERS"] = "3"
os.environ["TELECOM_TOTAL_BUDGET"] = "600"

print("\n===== 电信：全量并行成功 =====")
with tempfile.TemporaryDirectory() as d:
    prev, out = prepare(t, d, TS)
    calls = []
    orig = t.fetch_scope

    def fake(sc, prov, meta=None):
        calls.append(sc)
        if meta is not None:
            meta["failed"] = 0
        return [item(i, sc, "B") for i in range(5)]

    t.fetch_scope = fake
    rc = run_main(t, prev, out)
    check("电信 main 正常结束", rc == 0, rc)
    check("电信 6 个板块全部抓取", set(calls) >= set(TS), calls)
    files = [f for f in os.listdir(out) if f.endswith(".json") and not f.startswith("_")
             and f not in ("history.json", "latest.json", "history_version.json")]
    check("电信 6 个板块全部落盘", len(files) == len(TS), files)
    cur = t.load(os.path.join(out, "beijing.json"))
    check("电信 落盘为真实新数据", len(cur["items"]) == 5 and cur["items"][0]["title"].endswith("B0"),
          cur["items"][0]["title"] if cur["items"] else None)
    hist = t.load(os.path.join(out, "history.json"))
    check("电信 变化历史已记录", isinstance(hist, list) and len(hist) >= 1, len(hist))
    check("电信 轮转状态为空（无失败）",
          json.load(open(os.path.join(out, "_parallel_state"), encoding="utf-8"))["partial"] == [])

print("\n===== 电信：单板块失败保留旧数据 =====")
with tempfile.TemporaryDirectory() as d:
    prev, out = prepare(t, d, TS)
    old_bytes = open(os.path.join(prev, "beijing.json"), "rb").read()
    # prev 与 out 同目录是线上形态；这里 out 独立，先复制上版进去模拟「不写空数据」
    import shutil
    shutil.copy(os.path.join(prev, "beijing.json"), os.path.join(out, "beijing.json"))

    def fake2(sc, prov, meta=None):
        if sc == "beijing":
            raise RuntimeError("模拟 WAF 拦截")
        if meta is not None:
            meta["failed"] = 0
        return [item(i, sc, "C") for i in range(5)]

    t.fetch_scope = fake2
    rc = run_main(t, prev, out)
    check("电信 单板块失败不整轮否决", rc == 0, rc)
    check("电信 失败板块保留上版字节不变", open(os.path.join(out, "beijing.json"), "rb").read() == old_bytes)
    check("电信 其余板块照常更新",
          len(t.load(os.path.join(out, "hunan.json"))["items"]) == 5)
    st = json.load(open(os.path.join(out, "_parallel_state"), encoding="utf-8"))
    check("电信 失败板块写入轮转状态", st["partial"] == ["beijing"], st)

print("\n===== 电信：预算到点降级不被否决 =====")
with tempfile.TemporaryDirectory() as d:
    prev, out = prepare(t, d, TS)
    t.fetch_scope = lambda sc, prov, meta=None: [item(0, sc, "D")]
    os.environ["TELECOM_TOTAL_BUDGET"] = "0"
    rc = run_main(t, prev, out)
    os.environ["TELECOM_TOTAL_BUDGET"] = "600"
    check("电信 预算降级不整轮失败", rc == 0, rc)
    st = json.load(open(os.path.join(out, "_parallel_state"), encoding="utf-8"))
    check("电信 预算跳过板块全部记入轮转", set(st["partial"]) == set(TS), st)
    files = [f for f in os.listdir(out) if f.endswith(".json") and not f.startswith("_")
             and f not in ("history.json", "latest.json", "history_version.json")]
    # 修复后的语义：降级板块显式回写上版数据（不是空/半成品），保证 latest 有基线
    check("电信 预算降级保留上版数据而非半成品",
          all(open(os.path.join(out, f), "rb").read() == open(os.path.join(prev, f), "rb").read()
              for f in files), files)
    check("电信 预算降级不产生新历史",
          len(t.load(os.path.join(out, "history.json"))) == 0)
    t.fetch_scope = orig

# ══════════ 广电 ══════════
g = load("gb_pipeline", os.path.join(ROOT, "pipelines", "gb_pipeline.py"))
GS = ["quanguo", "hunan", "guangdong", "beijing", "sichuan", "zhejiang"]
g.AREAS = [a for a in g.AREAS if a[0] in GS]
g.KEY2NAME = {k: n for k, _, n in g.AREAS}
os.environ["GB_SCOPE_WORKERS"] = "3"
os.environ["GB_TOTAL_BUDGET"] = "600"

print("\n===== 广电：全量并行成功 =====")
with tempfile.TemporaryDirectory() as d:
    prev, out = prepare(g, d, GS)
    calls = []
    gorig = g.fetch_scope

    def gfake(sc, area):
        calls.append(sc)
        return [item(i, sc, "B") for i in range(5)], 0

    g.fetch_scope = gfake
    rc = run_main(g, prev, out)
    check("广电 main 正常结束", rc == 0, rc)
    check("广电 6 个板块全部抓取", set(calls) >= set(GS), calls)
    files = [f for f in os.listdir(out) if f.endswith(".json") and not f.startswith("_")
             and f not in ("history.json", "latest.json", "history_version.json")]
    check("广电 6 个板块全部落盘", len(files) == len(GS), files)
    cur = g.load(os.path.join(out, "hunan.json"))
    check("广电 落盘为真实新数据", len(cur["items"]) == 5 and cur["items"][0]["title"].endswith("B0"))

print("\n===== 广电：单板块失败保留旧数据 =====")
with tempfile.TemporaryDirectory() as d:
    prev, out = prepare(g, d, GS)
    import shutil
    shutil.copy(os.path.join(prev, "beijing.json"), os.path.join(out, "beijing.json"))
    old_bytes = open(os.path.join(prev, "beijing.json"), "rb").read()

    def gfake2(sc, area):
        if sc == "beijing":
            return [], 3
        return [item(i, sc, "C") for i in range(5)], 0

    g.fetch_scope = gfake2
    rc = run_main(g, prev, out)
    check("广电 单板块失败不整轮否决", rc == 0, rc)
    check("广电 失败板块保留上版字节不变", open(os.path.join(out, "beijing.json"), "rb").read() == old_bytes)
    st = json.load(open(os.path.join(out, "_parallel_state"), encoding="utf-8"))
    check("广电 失败板块写入轮转状态", st["partial"] == ["beijing"], st)

print("\n===== 广电：预算到点降级不被否决 =====")
with tempfile.TemporaryDirectory() as d:
    prev, out = prepare(g, d, GS)
    g.fetch_scope = lambda sc, area: ([item(0, sc, "D")], 0)
    os.environ["GB_TOTAL_BUDGET"] = "0"
    rc = run_main(g, prev, out)
    os.environ["GB_TOTAL_BUDGET"] = "600"
    check("广电 预算降级不整轮失败", rc == 0, rc)
    st = json.load(open(os.path.join(out, "_parallel_state"), encoding="utf-8"))
    check("广电 预算跳过板块全部记入轮转", set(st["partial"]) == set(GS), st)

print("\n%d 项失败" % len(FAIL))
if FAIL:
    print("失败项: " + ", ".join(FAIL))
    sys.exit(1)
print("改造后管线全流程离线模拟测试全部通过")
