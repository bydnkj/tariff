#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自动恢复脚本回归测试：契约、决策、冷却、重定向、离线端到端还原。

全程离线，不访问 GitHub / 线上站点；用 LocalRepo 模拟 Git 对象库，
真实跑 observe → decide → apply → update_ledger 全链路。
"""
import base64
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import auto_recover as ar  # noqa: E402


def gsha(b):
    return hashlib.sha1(b).hexdigest()


def fixture():
    """构造满足全部 CRITICAL 契约的「健康站点」文件集。"""
    scopes = ["quanguo"] + ["p%02d" % i for i in range(1, 33)]   # 33 个板块（广电含深圳）
    def latest(n):
        return json.dumps({
            "updated": "2026-12-21 21:00:00", "default": "beijing",
            "sections": [{"section": s, "name": s, "total": 100} for s in scopes[:n]],
            "quanguo_total": 3000, "prov_total": 40000,
            "prov_stats": {s: {"total": 100} for s in scopes[:n]},
            "dist": {}, "def_dist": {},
        }, ensure_ascii=False).encode()
    hist = json.dumps([{"ts": "2026-12-%02d 00:00:00" % (i % 28 + 1),
                        "beijing": {"added": 1, "removed": 0, "modified": 0}}
                       for i in range(60)]).encode()
    html = (b"<html>" + b"data-fw-hash __ensureQuan ppack-client.js " +
            b"x" * 6000 + b"</html>")
    sw = (b"/* CACHE ppacks tariff-site-v22 */\n" + b"x" * 3000)
    yml = (b"name: Test\non:\n  schedule:\n    - cron: \"*/10 * * * *\"\n"
           b"jobs:\n  heal:\n    runs-on: ubuntu-latest\n" + b"# pad\n" * 60)
    f = {
        "data/latest.json": latest(32),
        "lt/data/latest.json": latest(32),
        "dx/data/latest.json": latest(32),
        "gd/data/latest.json": latest(33),
        "data/history.json": hist, "lt/data/history.json": hist,
        "dx/data/history.json": hist, "gd/data/history.json": hist,
        "data/qindex.json": json.dumps({"items": [{"t": i} for i in range(200)]}).encode(),
        "data/new_online.json": json.dumps({"items": [{"t": i} for i in range(200)],
                                           "stats": {}}).encode(),
        "data/ppacks/manifest.json": json.dumps(
            {"site": "mobile", "packs": {s: {"v": "1"} for s in scopes},
             "dict": {"v": "1"}, "total": 40000}).encode(),
        "data/hpacks/manifest.json": json.dumps(
            {"site": "mobile", "count": 240,
             "days": [{"day": "20261222", "count": 10}]}).encode(),
        "data/updates/manifest.json": json.dumps({"packages": [{"v": 1}] * 20}).encode(),
        "framework.json": json.dumps({"hash": "abc", "sites": {}, "ver": "1"}).encode(),
        "version.json": json.dumps({"ver": "v1", "html": "abc", "ts": "x"}).encode(),
    }
    for p in ar.CRITICAL:
        if p.endswith("index.html"):
            f[p] = html
        elif p.endswith("sw.js"):
            f[p] = sw
        elif p.endswith(".yml"):
            f[p] = yml
    return f


class LocalRepo:
    """模拟 GitHub 仓库 + Git 对象库：blob 一旦产生就永久可引用。"""

    def __init__(self, files):
        self.files = dict(files)
        self.blobs = {gsha(b): b for b in files.values()}
        self.commits = []
        self.actions = []
        self.version_ok = True

    def blob(self, path, with_content=True):
        if path not in self.files:
            return None
        b = self.files[path]
        return {"sha": gsha(b), "size": len(b), "raw": b if with_content else None}

    def head(self):
        return "HEAD%d" % len(self.commits)

    def paged(self, path, pages=3, per_page=100):
        if "/actions/workflows" in path and "/runs" not in path:
            ws = [{"id": 1000 + i, "name": "分省抓取 · 任务%d" % i,
                   "path": ".github/workflows/prov-mobile-p%02d.yml" % i,
                   "state": "active"} for i in range(129)]
            ws += [{"id": 2000 + i, "name": wf, "path": ".github/workflows/" + wf,
                    "state": "active"} for i, wf in enumerate(ar.CORE_WORKFLOWS)]
            return ws
        return []

    def call(self, method, path, body=None, binary=False, retry=4, timeout=90):
        if path.startswith("/pages/builds/latest"):
            return {"status": "built", "created_at": ar.iso()}
        if path.startswith("/actions/workflows/") and path.endswith("/runs?per_page=5"):
            return {"workflow_runs": []}
        if path.startswith("/commits?"):
            return []
        return {}

    def site_version(self):
        return {"ver": "v1", "html": "abc"} if self.version_ok else {}

    def put(self, blobs=None, shas=None, message=""):
        entries = dict(shas or {})
        for p, s in entries.items():
            if s not in self.blobs:
                raise RuntimeError("未知 blob 对象 %s" % s)
            self.files[p] = self.blobs[s]
        for p, b in (blobs or {}).items():
            self.blobs[gsha(b)] = b
            self.files[p] = b
        self.commits.append((message, dict(entries)))
        return "commit%d" % len(self.commits)

    def enable(self, wid):
        self.actions.append(("enable", wid))

    def dispatch(self, wf, inputs=None):
        self.actions.append(("dispatch", wf))

    def cancel(self, rid):
        self.actions.append(("cancel", rid))

    def rebuild_pages(self):
        self.actions.append(("rebuild_pages", "pages"))


def blank_obs(files, now=None):
    now = now or time.time()
    return {"now": now,
            "files": {p: {"ok": True, "reason": "ok", "sha": "good-" + p,
                          "size": 10000,
                          "metrics": {"sections": 32, "prov_total": 40000,
                                      "size": 10000}} for p in files},
            "workflows": {"total": 152, "prov": 129, "inactive": [], "missing": [],
                          "prov_inactive": [], "byfile": {}},
            "runs": {"count": 200, "zombies": [], "failures": [],
                     "prov_recent_success": 129, "worker_running": 0,
                     "worker_last": now, "watchdog_last": now,
                     "running_by_wf": {}, "watchdog_silence": False},
            "artifacts": {"pending": 0, "oldest_age": 0},
            "pages": {"ok": True, "reason": "ok"},
            "freshness": {"ages": {}, "worst_age": 600, "worst_site": "data"},
            "beat": {"in_window": True, "since": 100},
            "errors": [], "stale_sync": [], "deep": True, "head": "HEAD"}


class TestContracts(unittest.TestCase):
    def test_01_all_fixtures_valid(self):
        f = fixture()
        self.assertEqual(set(f), set(ar.CRITICAL))
        for p, raw in f.items():
            ok, reason, m = ar.validate(p, ar.CRITICAL[p], raw)
            self.assertTrue(ok, (p, reason))
            self.assertIn("size", m)

    def test_02_broken_samples(self):
        cases = [
            (b"{bad json", "data/latest.json"),
            (json.dumps({"sections": [], "prov_stats": {}, "updated": "x"}).encode(),
             "data/latest.json"),
            (b"<html></html>", "index.html"),
            (b"/* x */", "sw.js"),
            (b"name: x\n", ".github/workflows/auto-recover.yml"),
            (b"", "data/new_online.json"),
            (json.dumps({"days": [], "count": 0}).encode(), "data/hpacks/manifest.json"),
        ]
        for raw, p in cases:
            self.assertFalse(ar.validate(p, ar.CRITICAL[p], raw)[0], p)
        self.assertFalse(ar.validate("index.html", ar.CRITICAL["index.html"], None)[0])

    def test_03_shrink_vs_baseline(self):
        f = fixture()
        good, _, m = ar.validate("data/latest.json", ar.CRITICAL["data/latest.json"],
                                 f["data/latest.json"])
        self.assertTrue(good)
        base = {"metrics": m}
        shrunk = json.loads(f["data/latest.json"])
        shrunk["prov_total"] = 100
        ok, reason, _ = ar.validate("data/latest.json", ar.CRITICAL["data/latest.json"],
                                    json.dumps(shrunk).encode(), base)
        self.assertFalse(ok)
        self.assertIn("骤降", reason)
        # 板块数轻微变化（正常更新）不应误判
        shrunk2 = json.loads(f["data/latest.json"])
        shrunk2["prov_total"] = 39000
        self.assertTrue(ar.validate("data/latest.json", ar.CRITICAL["data/latest.json"],
                                    json.dumps(shrunk2).encode(), base)[0])

    def test_04_parse_updated_dual_tz(self):
        now = time.time()
        for s in ("2026-12-21 21:00:00", "2026-12-22 05:00:00"):
            ts = ar.parse_updated(s)
            self.assertIsNotNone(ts)
            self.assertLess(abs(now - ts), 4000000000)
        self.assertIsNone(ar.parse_updated("not-a-date"))


class TestDecide(unittest.TestCase):
    def setUp(self):
        self.now = time.time()
        self.ledger = {"version": 1, "files": {
            p: {"sha": "good-" + p, "size": 10000, "commit": "HEAD",
                "metrics": {"sections": 32, "prov_total": 40000, "size": 10000},
                "at": ar.iso(self.now)} for p in ar.CRITICAL}}

    def plan(self, obs, status=None):
        return ar.decide(obs, self.ledger, status or {"cooldowns": {}}, self.now)

    def test_01_healthy_no_action(self):
        a, u, _ = self.plan(blank_obs(ar.CRITICAL, self.now))
        self.assertEqual((a, u), ([], []))

    def test_02_file_damage_repairs_from_ledger(self):
        o = blank_obs(ar.CRITICAL, self.now)
        o["files"]["data/latest.json"] = {"ok": False, "reason": "结构校验失败",
                                           "sha": "bad", "size": 9, "metrics": {}}
        a, u, _ = self.plan(o)
        self.assertTrue(any(x["kind"] == "repair" and
                            x["target"] == "data/latest.json" for x in a))
        self.assertFalse(u)

    def test_03_missing_file_repair(self):
        o = blank_obs(ar.CRITICAL, self.now)
        o["files"]["gd/data/history.json"] = {"ok": False, "reason": "文件缺失",
                                               "sha": None, "size": 0, "metrics": {}}
        a, u, _ = self.plan(o)
        self.assertTrue(any(x["target"] == "gd/data/history.json" for x in a))

    def test_04_no_ledger_reports_unresolved(self):
        o = blank_obs(ar.CRITICAL, self.now)
        o["files"]["sw.js"] = {"ok": False, "reason": "被截断", "sha": "bad",
                               "size": 10, "metrics": {}}
        a, u, _ = ar.decide(o, {"files": {}}, {"cooldowns": {}}, self.now)
        self.assertTrue(any("sw.js" in x for x in u))

    def test_05_cooldown_is_idempotent(self):
        o = blank_obs(ar.CRITICAL, self.now)
        o["files"]["sw.js"] = {"ok": False, "reason": "被截断", "sha": "bad",
                               "size": 10, "metrics": {}}
        st = {"cooldowns": {"repair:sw.js": self.now - 60}}
        self.assertEqual(self.plan(o, st)[0], [])
        self.assertEqual(len(self.plan(o)[0]), 1)

    def test_06_action_budget(self):
        o = blank_obs(ar.CRITICAL, self.now)
        for p in list(ar.CRITICAL)[:20]:
            o["files"][p] = {"ok": False, "reason": "损坏", "sha": "bad",
                             "size": 1, "metrics": {}}
        o["workflows"]["inactive"] = [("build-watchdog.yml", 42)]
        a, _, _ = self.plan(o)
        self.assertLessEqual(len(a), ar.MAX_ACTIONS)
        self.assertLessEqual(sum(1 for x in a if x["kind"] == "repair"), ar.MAX_REPAIRS)

    def test_07_stuck_artifacts_dispatch_worker(self):
        o = blank_obs(ar.CRITICAL, self.now)
        o["artifacts"] = {"pending": 40, "oldest_age": 1800}
        a, _, _ = self.plan(o)
        self.assertTrue(any(x["target"] == "prov-commit-worker.yml" for x in a))
        o["runs"]["worker_running"] = 1
        self.assertFalse(any(x["target"] == "prov-commit-worker.yml"
                             for x in self.plan(o)[0]))

    def test_08_inactive_and_zombies(self):
        o = blank_obs(ar.CRITICAL, self.now)
        o["workflows"]["inactive"] = [("build-watchdog.yml", 42),
                                      ("prov-commit-worker.yml", 43)]
        o["runs"]["zombies"] = [(1, "分省抓取 · 联通 北京"), (2, "分省抓取 · 移动 湖南")]
        a, _, _ = self.plan(o)
        self.assertEqual(sum(1 for x in a if x["kind"] == "enable"), 2)
        self.assertEqual(sum(1 for x in a if x["kind"] == "cancel"), 2)

    def test_09_stale_data_only_in_beat_window(self):
        o = blank_obs(ar.CRITICAL, self.now)
        o["runs"]["prov_recent_success"] = 0
        o["freshness"] = {"ages": {}, "worst_age": 8 * 3600, "worst_site": "gd"}
        a, _, _ = self.plan(o)
        self.assertTrue(any(x["target"] == "gb-build.yml" for x in a))
        o["beat"]["in_window"] = False
        self.assertFalse(any(x["target"] == "gb-build.yml" for x in self.plan(o)[0]))
        o["beat"]["in_window"] = True
        o["runs"]["prov_recent_success"] = 129
        self.assertFalse(any(x["target"] == "gb-build.yml" for x in self.plan(o)[0]))

    def test_10_pages_and_watchdog(self):
        o = blank_obs(ar.CRITICAL, self.now)
        o["pages"] = {"ok": False, "reason": "version.json 不可读"}
        o["runs"]["watchdog_silence"] = True
        a, _, _ = self.plan(o)
        self.assertTrue(any(x["kind"] == "rebuild_pages" for x in a))
        self.assertTrue(any(x["target"] == "build-watchdog.yml" for x in a))

    def test_12_prov_failure_redispatch(self):
        """分省抓取失败后自动补抓，去重 + 冷却，不误派非分省链路。"""
        o = blank_obs(ar.CRITICAL, self.now)
        o["workflows"]["byfile"] = {"prov-unicom-jilin.yml":
                                    {"name": "分省抓取 · 联通 吉林（jilin）", "state": "active"}}
        o["runs"]["failures"] = [("分省抓取 · 联通 吉林（jilin）", "failure", 1),
                                 ("分省抓取 · 联通 吉林（jilin）", "failure", 2),
                                 ("Fetch Status", "failure", 3)]
        a, _, _ = self.plan(o)
        self.assertEqual(sum(1 for x in a if x["kind"] == "dispatch" and
                             x["target"] == "prov-unicom-jilin.yml"), 1)
        self.assertFalse(any(x["target"] == "fetch-status.yml" for x in a))
        a2, _, sk = ar.decide(o, self.ledger,
                              {"cooldowns": {"dispatch:prov-unicom-jilin.yml": self.now - 60}},
                              self.now)
        self.assertFalse(any(x["target"] == "prov-unicom-jilin.yml" for x in a2))
        self.assertTrue(any(x["target"] == "prov-unicom-jilin.yml" for x in sk))
        o["runs"]["running_by_wf"]["prov-unicom-jilin.yml"] = 1
        a3, _, _ = self.plan(o)
        self.assertFalse(any(x["target"] == "prov-unicom-jilin.yml" for x in a3))
        # 并发巡检时状态冷却会互相覆盖：以近 20 分钟真实派发为事实去重
        o2 = blank_obs(ar.CRITICAL, self.now)
        o2["workflows"]["byfile"] = dict(o["workflows"]["byfile"])
        o2["runs"]["failures"] = [("分省抓取 · 联通 吉林（jilin）", "failure", 9)]
        o2["runs"]["recent_dispatch_by_wf"] = {"prov-unicom-jilin.yml": self.now - 60}
        a4, _, _ = self.plan(o2)
        self.assertFalse(any(x["target"] == "prov-unicom-jilin.yml" for x in a4))

    def test_11_missing_workflow_file_repaired(self):
        o = blank_obs(ar.CRITICAL, self.now)
        p = ".github/workflows/auto-recover.yml"
        o["files"][p] = {"ok": False, "reason": "文件缺失", "sha": None,
                         "size": 0, "metrics": {}}
        o["workflows"]["missing"] = ["auto-recover.yml"]
        a, u, _ = self.plan(o)
        self.assertTrue(any(x["kind"] == "repair" and x["target"] == p for x in a))
        self.assertFalse(u)


class TestApiLayer(unittest.TestCase):
    def test_01_redirect_strips_authorization(self):
        h = ar.StripAuthOnRedirect()
        req = urllib.request.Request("https://api.github.com/repos/x/actions/artifacts/1/zip")
        req.add_header("Authorization", "Bearer secret")
        new = h.redirect_request(req, None, 302, "Found", {},
                                 "https://blob.core.windows.net/x?sig=abc")
        self.assertIsNotNone(new)
        self.assertNotIn("Authorization", new.headers)
        self.assertNotIn("Authorization", new.unredirected_hdrs)

    def test_02_large_blob_uses_git_blobs_api(self):
        seen = []
        raw = b"[" + b"x" * 2000 + b"]"

        def fake_call(method, path, body=None, binary=False, retry=4, timeout=90):
            seen.append(path)
            if path.startswith("/contents/"):
                return {"sha": "blobsha", "size": len(raw),
                        "encoding": "none", "content": ""}
            if path.startswith("/git/blobs/"):
                return {"content": base64.b64encode(raw).decode()}
            return {}

        a = ar.Api(token="x")
        a.call = fake_call
        m = a.blob("data/history.json")
        self.assertEqual(m["raw"], raw)
        self.assertTrue(any("/git/blobs/blobsha" in p for p in seen))

    def test_03_self_test_passes(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ar.self_test(), 0)


class TestOfflineEndToEnd(unittest.TestCase):
    """注入真实损坏 → 自动从基线还原，且不碰其它文件。"""

    def test_01_repair_cycle(self):
        original = fixture()
        repo = LocalRepo(original)
        now = time.time()
        status = {"cooldowns": {}, "last_deep": now}

        # 第一轮：健康态，建立已知良好基线
        obs = ar.observe(repo, {"files": {}}, status, now, deep=True)
        self.assertFalse({p: s["reason"] for p, s in obs["files"].items()
                          if not s["ok"]})
        ledger = {"version": 1, "files": {}, "head": repo.head()}
        ar.update_ledger(ledger, obs, now, repo.head())
        self.assertEqual(set(ledger["files"]), set(ar.CRITICAL))
        good_sha = {p: gsha(b) for p, b in original.items()}

        # 注入三类「不可挽回」故障
        repo.files["data/latest.json"] = b"{corrupted json"
        del repo.files["sw.js"]
        repo.files["gd/data/history.json"] = b""
        repo.blobs[gsha(b"{corrupted json")] = b"{corrupted json"
        repo.blobs[gsha(b"")] = b""

        obs2 = ar.observe(repo, ledger, status, now + 60, deep=True)
        bad = {p: s["reason"] for p, s in obs2["files"].items() if not s.get("ok")}
        self.assertEqual(set(bad), {"data/latest.json", "sw.js",
                                    "gd/data/history.json"})
        actions, unresolved, _ = ar.decide(obs2, ledger, status, now + 60)
        self.assertFalse(unresolved)
        self.assertEqual(sum(1 for a in actions if a["kind"] == "repair"), 3)
        results, cool = ar.apply(repo, actions, obs2, ledger, now + 60)
        self.assertTrue(all(r["ok"] for r in results), results)
        self.assertEqual(repo.files["data/latest.json"], original["data/latest.json"])
        self.assertEqual(repo.files["sw.js"], original["sw.js"])
        self.assertEqual(repo.files["gd/data/history.json"],
                         original["gd/data/history.json"])
        # 其它 27 个文件一字未动，且只产生 1 次合并提交
        for p, b in original.items():
            if p not in bad:
                self.assertEqual(repo.files[p], b, p)
        self.assertEqual(len(repo.commits), 1)
        self.assertEqual(set(repo.commits[0][1]), set(bad))
        for p, s in repo.commits[0][1].items():
            self.assertEqual(s, good_sha[p])
        # 冷却写入后，同轮重复决策不再产生动作
        st2 = {"cooldowns": cool}
        self.assertFalse(any(a["kind"] == "repair" for a in
                             ar.decide(obs2, ledger, st2, now + 60)[0]))

    def test_04_history_round_collapse_not_treated_as_damage(self):
        """历史收敛后体积骤降，不得被 lazy 校验误判损坏并还原旧版本。"""
        f = fixture()
        repo = LocalRepo(f)
        now = time.time()
        status = {"cooldowns": {}, "last_deep": now}
        ledger = {"version": 1, "files": {}, "head": repo.head()}
        for p, b in f.items():
            ledger["files"][p] = {"sha": gsha(b), "size": len(b)}
        # 模拟旧台账记录的是收敛前 10 倍体积的历史（真实为 10MB → 2MB）
        big = len(f["data/history.json"]) * 10
        ledger["files"]["data/history.json"]["size"] = big
        self.assertGreater(big * 0.4, len(f["data/history.json"]))  # 旧系数会误判
        obs = ar.observe(repo, ledger, status, now, deep=False)
        self.assertTrue(obs["files"]["data/history.json"]["ok"],
                        obs["files"]["data/history.json"]["reason"])
        self.assertTrue(obs["files"]["data/history.json"]["shallow"])
        actions, _, _ = ar.decide(obs, ledger, status, now)
        self.assertFalse([a for a in actions
                          if a["kind"] == "repair" and a["target"] == "data/history.json"])
        # 其它 lazy 文件仍保留 0.4 的体积骤降保护
        self.assertNotEqual(
            ar.CRITICAL["data/qindex.json"].get("kind"), "jsonlist")

    def test_02_observe_isolated_on_api_errors(self):
        class Broken(LocalRepo):
            def paged(self, path, pages=3, per_page=100):
                raise RuntimeError("模拟 API 抖动")
        repo = Broken(fixture())
        obs = ar.observe(repo, {"files": {}}, {"cooldowns": {}, "last_deep": 0},
                         time.time(), deep=True)
        self.assertTrue(obs["errors"])
        self.assertTrue(all(s.get("ok") for s in obs["files"].values()))

    def test_03_ledger_fallback_to_backup(self):
        class L(LocalRepo):
            def blob(self, path, with_content=True):
                if path == ar.LEDGER:
                    return None
                if path == ar.LEDGER_BAK:
                    b = json.dumps({"version": 1, "files": {"x": {"sha": "s"}}}).encode()
                    return {"sha": gsha(b), "size": len(b), "raw": b}
                return super().blob(path, with_content)
        repo = L(fixture())
        d, src = ar.load_ledger(repo)
        self.assertEqual(src, ar.LEDGER_BAK)
        self.assertIn("x", d["files"])


class TestRepoConsistency(unittest.TestCase):
    def test_01_schedule_check(self):
        r = subprocess.run([sys.executable, "scripts/check_schedule.py", "--strict"],
                           cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, (r.stdout[-2000:], r.stderr[-800:]))

    def test_02_generator_check(self):
        r = subprocess.run([sys.executable, "scripts/gen_prov_workflows.py", "--check"],
                           cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout[-800:])

    def test_03_workflow_files(self):
        p = os.path.join(ROOT, ".github", "workflows", "auto-recover.yml")
        self.assertTrue(os.path.isfile(p))
        def rd(q):
            with open(q, encoding="utf-8") as f:
                return f.read()
        s = rd(p)
        for t in ("tariff-auto-recover", "auto_recover.py", "*/10 * * * *",
                  "cancel-in-progress: false", "if: failure()",
                  "build-watchdog.yml", "actions: write", "pages: write"):
            self.assertIn(t, s, t)
        wd = rd(os.path.join(ROOT, ".github", "workflows", "build-watchdog.yml"))
        self.assertIn("auto-recover.yml", wd)
        self.assertIn('.name == "Auto Recover"', wd)
        cs = rd(os.path.join(ROOT, "scripts", "check_schedule.py"))
        self.assertIn('"auto-recover.yml"', cs)

    def test_06_multichannel_wakeup_no_cycle(self):
        import yaml
        def on_of(q):
            with open(q, encoding="utf-8") as f:
                d = yaml.safe_load(f) or {}
            return d.get("on", d.get(True)) or {}
        arw = os.path.join(ROOT, ".github", "workflows", "auto-recover.yml")
        wdw = os.path.join(ROOT, ".github", "workflows", "build-watchdog.yml")
        a_on, w_on = on_of(arw), on_of(wdw)
        a_ws = (a_on.get("workflow_run") or {}).get("workflows") or []
        w_ws = (w_on.get("workflow_run") or {}).get("workflows") or []
        self.assertIn("Province Commit Worker", a_ws)
        self.assertIn("Ops Heartbeat", a_ws)
        self.assertIn("Province Commit Worker", w_ws)
        # 两条守护链不能互相 workflow_run 触发，否则形成无限循环
        self.assertNotIn("Build Watchdog", a_ws)
        self.assertNotIn("Auto Recover", a_ws)
        self.assertNotIn("Auto Recover", w_ws)
        self.assertEqual((a_on.get("schedule") or [{}])[0].get("cron"), "*/10 * * * *")

    def test_05_drill_mode(self):
        with open(os.path.join(ROOT, "scripts", "auto_recover.py"),
                  encoding="utf-8") as f:
            s = f.read()
        for t in ('"--drill"', "DRILL 模拟文件被写坏", "只读演练",
                  "cooldowns\": {}", "StripAuthOnRedirect", "def rebuild_ledger",
                  "need_write", "每小时一次心跳", "status=failure&per_page=100",
                  "分省抓取近 90 分钟失败，自动补抓",
                  "event=workflow_dispatch&per_page=100", "recent_dispatch_by_wf"):
            self.assertIn(t, s, t)

    def test_04_actionlint(self):
        if not os.path.isfile("/tmp/actionlint"):
            self.skipTest("actionlint 未安装")
        r = subprocess.run(["/tmp/actionlint",
                            os.path.join(ROOT, ".github", "workflows", "auto-recover.yml"),
                            os.path.join(ROOT, ".github", "workflows", "build-watchdog.yml")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, (r.stdout[-1200:], r.stderr[-400:]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
