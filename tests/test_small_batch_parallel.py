# -*- coding: utf-8 -*-
"""小段并行抓取公用执行器与四站接线的离线回归。

覆盖：分批 / 轮转 / 并发度 / 批间顺序 / 结果顺序 / 异常隔离 / 预算降级 /
失败门禁 / 跨轮状态闭环，以及三站（移动、电信、广电）按联通范式接线。
"""
import importlib.util
import os
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipelines"))
spec = importlib.util.spec_from_file_location(
    "parallel_common", os.path.join(ROOT, "pipelines", "parallel_common.py"))
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)

WF = os.path.join(ROOT, ".github", "workflows")
FAIL, TOTAL = [], 0


def check(name, cond, extra=""):
    global TOTAL
    TOTAL += 1
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(extra)) if not cond else ""))
    if not cond:
        FAIL.append(name)


def src(f):
    return open(os.path.join(WF, f), encoding="utf-8").read()


def psrc(f):
    return open(os.path.join(ROOT, "pipelines", f), encoding="utf-8").read()


# ── 分批与轮转 ──
S = ["quanguo"] + ["p%d" % i for i in range(1, 32)]
check("32 板块按 3 拆成 11 批", len(pc.chunk_scopes(S, 3)) == 11)
check("分批首尾不丢板块", [x for b in pc.chunk_scopes(S, 3) for x in b] == S)
check("workers=1 退回顺序", pc.chunk_scopes(S, 1) == [[x] for x in S])
check("workers 大于板块数", pc.chunk_scopes(["a", "b"], 8) == [["a", "b"]])
check("空列表不炸", pc.chunk_scopes([], 3) == [])
check("轮转未完成板块提前且 quanguo 恒首位",
      pc.rotate_scopes(S, ["p9", "p2", "quanguo"])[:4] == ["quanguo", "p9", "p2", "p1"])
check("轮转无历史时保持原序", pc.rotate_scopes(S, []) == S)
check("轮转忽略未知板块", pc.rotate_scopes(S, ["zzz"]) == S)
check("并行度环境变量钳制", pc.scope_workers("__TEST_W__", 3) == 3)
os.environ["__TEST_W__"] = "99"
check("并行度上限 8", pc.scope_workers("__TEST_W__", 3) == 8)
os.environ["__TEST_W__"] = "0"
check("并行度下限 1", pc.scope_workers("__TEST_W__", 3) == 1)
os.environ["__TEST_W__"] = "abc"
check("并行度非法值回默认", pc.scope_workers("__TEST_W__", 3) == 3)
del os.environ["__TEST_W__"]

# ── 并发度 / 批间顺序 / 结果顺序 ──
locks = {"lock": threading.Lock(), "cur": 0, "peak": 0, "order": []}


def fetch_ok(sc):
    with locks["lock"]:
        locks["cur"] += 1
        locks["peak"] = max(locks["peak"], locks["cur"])
        locks["order"].append(("start", sc))
    time.sleep(0.03)
    with locks["lock"]:
        locks["cur"] -= 1
        locks["order"].append(("done", sc))
    return sc, "ok", [sc]


logs = []
res, skipped = pc.small_batch_run(S, 3, fetch_ok, say=lambda *a: logs.append(" ".join(str(x) for x in a)))
check("结果顺序与输入一致", [r[0] for r in res] == S, [r[0] for r in res][:6])
check("全部成功", all(r[1] == "ok" for r in res))
check("并发峰值等于 workers", locks["peak"] == 3, locks["peak"])
check("无预算跳过", skipped == [])
# 批间顺序：第 4 个板块必须等首批 3 个全部 done 才 start
first_batch = set(S[:3])
pos = {("start", s): i for i, (k, s) in enumerate(locks["order"]) if k == "start"}
done_first = max(i for i, (k, s) in enumerate(locks["order"]) if k == "done" and s in first_batch)
check("批间顺序推进（首批完成才开第二批）", pos[("start", S[3])] > done_first,
      (pos[("start", S[3])], done_first))
check("日志含批次汇总", any("[小段] 批次" in x for x in logs))

# ── 异常隔离：单个板块抛异常不能毁掉整轮 ──
def fetch_boom(sc):
    if sc == "p2":
        raise RuntimeError("模拟单板块意外异常")
    return sc, "ok", [sc]


try:
    res2, _ = pc.small_batch_run(S[:6], 3, fetch_boom, say=lambda *a: None)
    check("异常板块降级为 partial", dict((r[0], r[1]) for r in res2)["p2"] == "partial",
          [(r[0], r[1]) for r in res2])
    check("异常不波及其他板块", sum(1 for r in res2 if r[1] == "ok") == 5,
          [(r[0], r[1]) for r in res2])
    check("异常后结果仍有序", [r[0] for r in res2] == S[:6])
except Exception as e:
    check("单个板块异常不应中断整轮", False, repr(e))
    check("异常板块降级为 partial", False)
    check("异常不波及其他板块", False)
    check("异常后结果仍有序", False)

# ── 预算降级 ──
res3, skipped3 = pc.small_batch_run(S, 3, fetch_ok, deadline=time.time() - 1,
                                    say=lambda *a: None)
check("预算到点全部标 budget", all(r[1] == "budget" for r in res3))
check("预算跳过清单完整", skipped3 == S)
check("预算跳过不触发拒绝门槛", pc.reject_partial([], skipped3, 3) is False)
check("真失败超过门槛才拒绝", pc.reject_partial(["a", "b", "c", "d"], [], 3) is True)

# ── 跨轮状态闭环 ──
import tempfile
with tempfile.TemporaryDirectory() as d:
    check("无状态文件返回空", pc.load_parallel_state(d) == [])
    pc.save_parallel_state(d, ["p3", "p1"], ["p9"])
    st = pc.load_parallel_state(d)
    check("状态含失败与预算跳过板块", set(st) == {"p1", "p3", "p9"}, st)
    check("状态文件无 .json 扩展名（不进更新包清单）",
          os.path.isfile(os.path.join(d, pc.STATE_FILE)) and not pc.STATE_FILE.endswith(".json"))
    check("轮转读取真实状态", pc.rotate_scopes(S, st)[:2] == ["quanguo", "p1"])

# ── 三站按联通范式接线 ──
for f, env in [("telecom_pipeline.py", "TELECOM_SCOPE_WORKERS"),
               ("gb_pipeline.py", "GB_SCOPE_WORKERS")]:
    s = psrc(f)
    check(f + " 接入公共执行器", "from parallel_common import" in s and "small_batch_run(" in s)
    check(f + " 并行度从环境变量读", "scope_workers(\"%s\", 3)" % env in s)
    check(f + " 有整轮预算", "TOTAL_BUDGET" in s and "run_deadline" in s)
    check(f + " 上轮未完成轮转", "rotate_scopes(scopes, _last)" in s)
    check(f + " 失败/预算分轨", "partial_scopes" in s and "budget_skipped" in s)
    check(f + " 预算跳过不算失败", "reject_partial(partial_scopes, budget_skipped)" in s)
    check(f + " 保存下轮轮转状态", "save_parallel_state(out_dir" in s)
    check(f + " 主线程汇总落盘（无竞态）", "for " in s and "results" in s and "save(os.path.join(out_dir" in s)

mf = psrc("mobile/fetcher.py")
check("移动接入 chunk_scopes", "from parallel_common import chunk_scopes" in mf)
check("移动按批次 ex.map 有序汇总", "for s, d in ex.map(one, batch)" in mf)
check("移动批间降温", "_deadline_sleep(SECTION_INTERVAL)" in mf)
check("移动不再用 as_completed/wait 收口", "concurrent.futures.as_completed(" not in mf and "concurrent.futures.wait(" not in mf)
check("移动不再 fut.cancel() 残留线程", "fut.cancel()" not in mf)
check("移动 shutdown 等待收口", "ex.shutdown(wait=True, cancel_futures=False)" in mf)
check("移动未抓板块填空包保留旧快照", "整轮硬截止收口，本板块未抓完" in mf)

for f, envv in [("telecom-build.yml", "TELECOM_SCOPE_WORKERS"),
                ("gb-build.yml", "GB_SCOPE_WORKERS")]:
    s = src(f)
    check(f + " 配置小段并行度", '%s: "3"' % envv in s)
    check(f + " 配置整轮预算", 'TOTAL_BUDGET:' in s)
    check(f + " 不再接 tail 缓冲", "| tail -120" not in s)
check("联通范式保持不变", "UNICOM_SCOPE_WORKERS: \"3\"" in src("unicom-build.yml"))
check("联通仍用 ex.map + collect_batch",
      "batches = chunk_scopes(scopes, SCOPE_WORKERS)" in psrc("unicom_pipeline.py"))

# ── 三站管线可导入（依赖齐全） ──
for mod, path in [("telecom_pipeline", "pipelines/telecom_pipeline.py"),
                  ("gb_pipeline", "pipelines/gb_pipeline.py"),
                  ("mobile_fetcher", "pipelines/mobile/fetcher.py")]:
    r = subprocess.run([sys.executable, "-c",
                        "import sys; sys.path.insert(0, %r); sys.path.insert(0, %r); import importlib.util as u; "
                        "s=u.spec_from_file_location(%r, %r); m=u.module_from_spec(s); s.loader.exec_module(m); print('OK')"
                        % (os.path.join(ROOT, "pipelines"), os.path.join(ROOT, "pipelines", "mobile"),
                           mod, os.path.join(ROOT, path))],
                       capture_output=True, text=True, cwd=ROOT)
    check(mod + " 可导入", r.returncode == 0 and "OK" in r.stdout,
          (r.stdout + r.stderr)[-300:])

print("\n%d 项检查，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项: " + ", ".join(FAIL))
    sys.exit(1)
print("小段并行执行器与四站接线回归测试全部通过")
