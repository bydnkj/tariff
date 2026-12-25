# -*- coding: utf-8 -*-
"""联通「整轮预算 → 大面积板块未完成」停更死循环的回归测试（离线）。

复现 2026-12-20 故障：85 分钟预算到点后末尾板块被跳过，与真·采集失败
混在一起计数，4/32 > MAX_FAILED_SCOPES(3) 触发整轮 sys.exit(1)，
已完成板块不提交、累积池缓存不保存，连续 5 轮白跑、整站停更近 10 小时。
"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipelines"))
spec = importlib.util.spec_from_file_location(
    "unicom_pipeline", os.path.join(ROOT, "pipelines", "unicom_pipeline.py"))
u = importlib.util.module_from_spec(spec)
spec.loader.exec_module(u)

FAIL = []
TOTAL = 0


def check(name, cond, extra=""):
    global TOTAL
    TOTAL += 1
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(extra)) if not cond else ""))
    if not cond:
        FAIL.append(name)


SCOPES = ["quanguo", "beijing", "tianjin", "hebei", "gansu", "qinghai", "ningxia", "xinjiang"]

# ── 轮转：上轮未完成板块本轮优先，quanguo 恒首位 ──
check("无历史时顺序不变", u.rotate_scopes(SCOPES, []) == SCOPES)
check("未知板块被忽略", u.rotate_scopes(SCOPES, ["nope"]) == SCOPES)
r = u.rotate_scopes(SCOPES, ["gansu", "qinghai", "ningxia", "xinjiang"])
check("quanguo 仍首位", r[0] == "quanguo", r)
check("上轮未完成板块提前", r[1:5] == ["gansu", "qinghai", "ningxia", "xinjiang"], r)
check("其余板块不丢失且顺序不变",
      r[5:] == ["beijing", "tianjin", "hebei"] and len(r) == len(SCOPES), r)
check("轮转幂等（已提前时不变）", u.rotate_scopes(r, ["gansu", "qinghai", "ningxia", "xinjiang"]) == r)
check("quanguo 出现在 last_partial 也不动首位",
      u.rotate_scopes(SCOPES, ["quanguo", "xinjiang"])[0] == "quanguo")
check("空 scopes 不炸", u.rotate_scopes([], ["gansu"]) == [])

# ── 门禁：预算跳过不计入失败 ──
check("4 预算跳过 + 1 真失败 → 放行（故障场景）",
      u.reject_partial({"gansu"}, {"qinghai", "ningxia", "xinjiang", "shanxi"}, 3) is False)
check("8 预算跳过 + 0 真失败 → 放行",
      u.reject_partial(set(), {"s%d" % i for i in range(8)}, 3) is False)
check("4 真失败 → 仍整轮拒绝（保护未削弱）",
      u.reject_partial({"a", "b", "c", "d"}, set(), 3) is True)
check("3 真失败 → 放行（阈值边界）",
      u.reject_partial({"a", "b", "c"}, set(), 3) is False)
check("24 真失败 → 拒绝（旧故障 24/32）",
      u.reject_partial({"s%d" % i for i in range(24)}, set(), 3) is True)
check("阈值可通过 env 覆盖", u.reject_partial({"a", "b"}, set(), 1) is True)
check("阈值 8 时 4 真失败放行", u.reject_partial({"a", "b", "c", "d"}, set(), 8) is False)
os.environ["MAX_FAILED_SCOPES"] = "5"
check("env MAX_FAILED_SCOPES 生效", u.reject_partial({"a", "b", "c", "d", "e", "f"}, set()) is True)
del os.environ["MAX_FAILED_SCOPES"]

# ── 主流程接线静态校验 ──
src = open(os.path.join(ROOT, "pipelines", "unicom_pipeline.py"), encoding="utf-8").read()
ymlf = open(os.path.join(ROOT, ".github", "workflows", "unicom-build.yml"), encoding="utf-8").read()
check("主流程门禁调用 reject_partial", "if reject_partial(partial_scopes, budget_skipped, max_failed):" in src)
check("预算跳过单独记入 budget_skipped", "budget_skipped.add(sc)" in src)
check("真失败仍记入 partial_scopes", "partial_scopes.add(sc)" in src)
check("下轮优先列表含两类板块", '"_partial_last"] = sorted(partial_scopes | budget_skipped)' in src)
check("轮转函数被主流程调用", "scopes = rotate_scopes(scopes, _last_partial)" in src)
check("diff 跳过未采集板块", "if sc in partial_scopes or sc not in cur_data:" in src)
check("yml 预算 5700s（95 分钟）", 'UNICOM_TOTAL_BUDGET: "5700"' in ymlf)
check("yml 预算小于 110 分钟 timeout", 5700 < 110 * 60)
check("yml timeout 仍为 110 分钟", "timeout-minutes: 110" in ymlf)

print("\n%d 项检查，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项: " + ", ".join(FAIL))
    sys.exit(1)
print("联通预算门禁/轮转回归测试全部通过")
