"""小段并行抓取公用执行器（与联通 unicom_pipeline.py 同一范式）。

每批 workers 个板块并发，批与批之间顺序推进；用 ThreadPoolExecutor.map 按输入
顺序返回结果，汇总一律在调用方主线程完成，不共享可变状态、无竞态。整轮预算
到点的批次按预期降级跳过（status=budget，保留旧数据），与真·采集失败
（status=partial）分开计数，避免「预算耗尽 → 整轮否决 → 缓存不保存」死循环。

用法：
    from parallel_common import (scope_workers, chunk_scopes, rotate_scopes,
                                 small_batch_run, load_parallel_state,
                                 save_parallel_state, reject_partial)
    workers = scope_workers("XXX_SCOPE_WORKERS", 3)
    def fetch_one(scope):
        return scope, "ok", items      # 或 "partial" / "budget"
    results, budget_skipped = small_batch_run(scopes, workers, fetch_one,
                                              deadline=time.time()+BUDGET)
"""
import concurrent.futures
import json
import os
import threading
import time


def scope_workers(env_name, default=3, cap=8):
    """繁重大任务的小段并行度：每批 N 个板块并发，1 = 退回顺序抓取。"""
    try:
        return max(1, min(cap, int(os.getenv(env_name) or str(default))))
    except (TypeError, ValueError):
        return default


def chunk_scopes(scopes, workers):
    """把板块列表拆成每批 workers 个的小段（繁重大任务并行化）。"""
    scopes = list(scopes or [])
    w = max(1, int(workers))
    return [scopes[i:i + w] for i in range(0, len(scopes), w)]


def rotate_scopes(scopes, last_partial, head_first="quanguo"):
    """把上轮未完成的板块提到本轮前面；head_first 恒首位，其余相对顺序不变。"""
    scopes = list(dict.fromkeys(scopes or []))
    front = [s for s in (last_partial or []) if s in scopes and s != head_first]
    if not front:
        return scopes
    head = [head_first] if head_first in scopes else []
    return head + front + [s for s in scopes if s not in head and s not in front]


def small_batch_run(scopes, workers, fetch_one, deadline=None, say=print,
                    on_progress=None):
    """按小段并行抓取全部板块，返回 (results, budget_skipped)。

    results: [(scope, status, payload)]，status ∈ ok / partial / budget，
             顺序与输入 scopes 一致（ex.map 保证）。
    budget_skipped: 整轮预算到点被跳过的板块列表。
    """
    batches = chunk_scopes(scopes, workers)
    results, budget_skipped = [], []
    _lock = threading.Lock()

    def log(*a):
        with _lock:
            say(*a)

    def safe_fetch(sc):
        """单板块的意外异常降级为 partial，绝不让一个板块毁掉整轮并行。"""
        try:
            return fetch_one(sc)
        except Exception as e:
            log("  !! %s 抓取线程异常，按采集不完整处理: %s" % (sc, str(e)[:160]))
            return sc, "partial", None

    log("== 小段并行：批次大小 %d，共 %d 个板块 / %d 批 =="
        % (workers, len(scopes), len(batches)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as _ex:
        for bi, batch in enumerate(batches, 1):
            if deadline and time.time() > deadline:
                for rest in batches[bi - 1:]:
                    for sc in rest:
                        log("  !! 整轮预算已用完，跳过剩余板块 %s，保留旧数据" % sc)
                        results.append((sc, "budget", None))
                        budget_skipped.append(sc)
                break
            log("[小段] 并行批次 %d/%d: %s" % (bi, len(batches), ",".join(batch)))
            # ex.map 按输入顺序返回结果，汇总在主线程完成，无竞态
            batch_res = list(_ex.map(safe_fetch, batch))
            results.extend(batch_res)
            n = {"ok": 0, "partial": 0, "budget": 0}
            for _sc, st, _payload in batch_res:
                n[st] = n.get(st, 0) + 1
            log("[小段] 批次 %d 汇总: 成功 %d / 不完整 %d / 预算跳过 %d"
                % (bi, n["ok"], n["partial"], n["budget"]))
            # __V29_REAL_PROGRESS：回调只接收真实已成功完成的板块数
            if on_progress is not None:
                try:
                    on_progress(sum(1 for _sc, st, _p in results if st == "ok"),
                                len(scopes))
                except Exception as e:
                    log("  !! 进度上报回调异常（不影响抓取）: %s" % str(e)[:120])
    return results, budget_skipped


STATE_FILE = "_parallel_state"


def load_parallel_state(out_dir):
    """读取上轮未完成板块（随数据目录一起提交，不进更新包清单）。"""
    try:
        with open(os.path.join(out_dir, STATE_FILE), encoding="utf-8") as f:
            d = json.load(f)
        v = d.get("partial") or []
        return [str(x) for x in v] if isinstance(v, list) else []
    except Exception:
        return []


def save_parallel_state(out_dir, partial, budget):
    """保存本轮未完成板块，供下轮优先补抓；无扩展名，避免被更新包脚本收集。"""
    try:
        p = os.path.join(out_dir, STATE_FILE)
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"partial": sorted(set(list(partial) + list(budget))),
                       "ts": time.strftime("%Y-%m-%d %H:%M:%S")}, f,
                      ensure_ascii=False, separators=(",", ":"))
    except Exception as e:
        print("[小段并行] 轮转状态写入失败（不影响抓取）: %s" % e)


def reject_partial(partial, budget, max_failed=None):
    """仅「真·采集失败」计入整轮拒绝门槛；预算到点的降级跳过不算失败。"""
    if max_failed is None:
        max_failed = int(os.getenv("MAX_FAILED_SCOPES", "3") or 3)
    return len(partial) > max_failed
