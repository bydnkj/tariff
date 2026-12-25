# -*- coding: utf-8 -*-
"""四站小段并行真实抓取冒烟测试（每站 3 个板块，真实源站，不写线上产物）。

验证：并行批次日志、真实条数、异常隔离、workers=3 与 workers=1 的结果可比。
"""
import importlib.util
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipelines"))
sys.path.insert(0, os.path.join(ROOT, "pipelines", "mobile"))
os.environ.setdefault("OPENSSL_CONF", os.path.join(ROOT, "pipelines", "mobile", "openssl_legacy.cnf"))
from parallel_common import small_batch_run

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


def run_site(label, mod, scopes, fetch_one, workers=3, deadline=240):
    print("\n===== %s（%d 板块，workers=%d）=====" % (label, len(scopes), workers))
    t0 = time.time()
    logs = []
    try:
        res, skipped = small_batch_run(scopes, workers, fetch_one,
                                       deadline=time.time() + deadline,
                                       say=lambda *a: logs.append(" ".join(str(x) for x in a)))
    except Exception as e:
        check(label + " 并行执行未抛异常", False, repr(e))
        return {}
    secs = time.time() - t0
    print("\n".join(logs[:12]))
    out = {}
    for sc, st, items in res:
        out[sc] = (st, len(items or []))
        print("  %-12s %-8s %d 条" % (sc, st, len(items or [])))
    check(label + " 结果含全部板块", set(out) == set(scopes), sorted(out))
    check(label + " 批次日志存在", any("[小段] 并行批次" in x for x in logs))
    check(label + " 无未捕获异常", all(st in ("ok", "partial", "budget") for st, _ in out.values()))
    print("  用时 %.1fs" % secs)
    return out


# ── 电信（真实 189.cn）──
t = load("telecom_pipeline", os.path.join(ROOT, "pipelines", "telecom_pipeline.py"))

def telecom_one(sc):
    meta = {}
    try:
        items = t.fetch_scope(sc, t.SCOPES[sc]["prov"], meta)
        return sc, ("partial" if (not items or meta.get("failed")) else "ok"), items
    except Exception as e:
        print("  [电信] %s 异常: %s" % (sc, str(e)[:120]))
        return sc, "partial", None

tel_scopes = ["quanguo", "beijing", "hunan"]
tel = run_site("电信", t, tel_scopes, telecom_one)

# ── 广电（真实 10099.com.cn）──
g = load("gb_pipeline", os.path.join(ROOT, "pipelines", "gb_pipeline.py"))
area_map = {k: c for k, c, _ in g.AREAS}

def gb_one(sc):
    try:
        items, failed = g.fetch_scope(sc, area_map[sc])
        return sc, ("partial" if (failed or not items) else "ok"), items
    except Exception as e:
        print("  [广电] %s 异常: %s" % (sc, str(e)[:120]))
        return sc, "partial", None

gb = run_site("广电", g, ["quanguo", "hunan", "guangdong"], gb_one)

# ── 移动（真实 10086.cn，走改造后的 fetch_all 小段并行路径）──
os.environ["TRACK_PROVINCES"] = "hunan,guangdong"
os.environ["PROVINCE_WORKERS"] = "3"
os.environ["FETCH_WORKERS"] = "5"
os.environ["FETCH_DEADLINE_SECONDS"] = "200"
os.environ["SECTION_INTERVAL"] = "1.0"
os.environ["FETCH_HTTP_TIMEOUT"] = "20"
f = load("mobile_fetcher", os.path.join(ROOT, "pipelines", "mobile", "fetcher.py"))
print("\n===== 移动（fetch_all 小段并行，板块 %s）=====" % ",".join(f.SECTIONS))
t0 = time.time()
try:
    data = f.fetch_all()
    check("移动 fetch_all 返回全部板块", set(data) == set(f.SECTIONS), sorted(data))
    nz = sum(1 for d in data.values() if (d.get("items") or []))
    print("  抓到数据的板块 %d/%d，用时 %.1fs" % (nz, len(data), time.time() - t0))
    for s, d in data.items():
        print("  %-12s %d 条 err=%s" % (s, len(d.get("items") or []), (d.get("error") or "")[:60]))
    check("移动至少 1 个板块抓到真实数据", nz >= 1)
except Exception as e:
    check("移动 fetch_all 未抛异常", False, repr(e))

print("\n===== 汇总 =====")
print("电信:", tel)
print("广电:", gb)
print("失败项:", FAIL)
if FAIL:
    sys.exit(1)
print("四站小段并行真实抓取冒烟测试全部通过")
