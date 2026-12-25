#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全国性业务跨省重复收敛：识别 / 聚合 / 分省合并 / 前端展示回归。"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipelines"))

from national_items import (  # noqa: E402
    is_national_item, national_names_from_items, route_national_record,
)


class TestNationalIdentify(unittest.TestCase):
    def test_mobile_jt_and_area(self):
        self.assertTrue(is_national_item(
            {"name": "互娱0.50元", "fields": {"方案编号": "26JT201895", "适用地区": "北京"}}))
        self.assertTrue(is_national_item(
            {"name": "全国通用", "fields": {"方案编号": "X1", "适用地区": "000"}}))
        self.assertFalse(is_national_item(
            {"name": "北京专属", "fields": {"方案编号": "B100", "适用地区": "北京、天津"}}))
        # 适用地区是数字区域代码（限定到省内片区）不得误判为全国通用
        self.assertFalse(is_national_item(
            {"name": "新疆会员包", "fields": {"方案编号": "26XJ203679",
                                          "适用地区": "9910、9900、9950、9020"}}))

    def test_subsites_report_no(self):
        self.assertTrue(is_national_item(
            {"title": "集团套餐", "detail": {"reportNo": "26JT300927"}}))
        self.assertFalse(is_national_item(
            {"title": "本省套餐", "detail": {"reportNo": "26A300927"}}))

    def test_catalog_names(self):
        names = national_names_from_items([
            {"name": "A", "fields": {"方案编号": "26JT1"}},
            {"name": "B", "fields": {"方案编号": "11", "适用地区": "湖南"}},
        ])
        self.assertEqual(names, {"A"})


class TestRouteRecord(unittest.TestCase):
    def test_province_duplicates_collapse_to_quanguo(self):
        rec = {
            "ts": "2026-12-22 12:26:31",
            "anhui": {"removed": 1, "added": 0, "modified": 0, "restored": 0,
                      "removed_names": ["互娱0.50元"],
                      "removed_details": {"互娱0.50元": {"方案编号": "26JT201895"}}},
            "hunan": {"removed": 1, "added": 0, "modified": 0, "restored": 0,
                      "removed_names": ["互娱0.50元"],
                      "removed_details": {"互娱0.50元": {"方案编号": "26JT201895"}}},
            "hainan": {"removed": 1, "added": 0, "modified": 0, "restored": 0,
                       "removed_names": ["本省专属"]},
            "quanguo": {"removed": 0, "added": 0, "modified": 0, "restored": 0,
                        "removed_names": []},
        }
        out, st = route_national_record(rec, {"互娱0.50元"})
        self.assertNotIn("anhui", out)
        self.assertNotIn("hunan", out)
        self.assertIn("hainan", out)
        self.assertEqual(out["hainan"]["removed_names"], ["本省专属"])
        q = out["quanguo"]
        self.assertEqual(q["removed_names"], ["互娱0.50元"])
        self.assertEqual(q["removed"], 1)
        self.assertEqual(sorted(q["removed_provs"]["互娱0.50元"]), ["anhui", "hunan"])
        self.assertIn("互娱0.50元", q["removed_details"])
        self.assertGreaterEqual(st["provs"], 2)

    def test_artifact_bulk_restore_dropped_not_moved(self):
        names = ["全国业务%d" % i for i in range(250)]
        rec = {
            "ts": "2026-12-10 00:00:00",
            "beijing": {"restored": 250, "added": 0, "removed": 0, "modified": 0,
                        "restored_names": names,
                        "note": "structure_upgraded"},
            "shanghai": {"restored": 1, "added": 0, "removed": 0, "modified": 0,
                         "restored_names": ["真实恢复"],
                         "note": "structure_upgraded"},
        }
        out, st = route_national_record(rec, set(names) | {"真实恢复"})
        self.assertNotIn("beijing", out)
        self.assertEqual(out.get("quanguo", {}).get("restored", 0), 1)
        self.assertEqual(out["quanguo"]["restored_names"], ["真实恢复"])
        self.assertGreaterEqual(st["dropped_artifact"], 250)
        self.assertNotIn("shanghai", out)  # 省份全国项被收走后空壳移除


class TestMergeAfterRoute(unittest.TestCase):
    def test_cleanup_idempotent_on_record(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import cleanup_national_duplicates as cnd
        rec = {
            "ts": "2026-12-22 12:26:31",
            "anhui": {"removed": 1, "removed_names": ["互娱0.50元"]},
            "hunan": {"removed": 1, "removed_names": ["互娱0.50元"]},
        }
        shard = {}
        r2, s2, st, ch = cnd.process_record(json.loads(json.dumps(rec)), shard,
                                            {"互娱0.50元"})
        self.assertTrue(ch)
        self.assertEqual(r2["quanguo"]["removed"], 1)
        self.assertEqual(sorted(r2["quanguo"]["removed_provs"]["互娱0.50元"]),
                         ["anhui", "hunan"])
        _, _, _, ch2 = cnd.process_record(r2, s2, {"互娱0.50元"})
        self.assertFalse(ch2)

    def test_merge_prov_commit_coalesces_national_records(self):
        spec = importlib.util.spec_from_file_location(
            "merge_prov_commit_t", os.path.join(ROOT, "scripts", "merge_prov_commit.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)

        tmp = tempfile.mkdtemp(prefix="natmerge_")
        d = os.path.join(tmp, "lt", "data")
        art = os.path.join(tmp, "art")
        os.makedirs(d)
        os.makedirs(art)
        saved = (m.ROOT, m.ART, m.git_show, m.read_json)
        try:
            with open(os.path.join(d, "history.json"), "w", encoding="utf-8") as f:
                json.dump([], f)
            q1 = {"removed": 1, "removed_names": ["互娱0.50元"],
                  "removed_provs": {"互娱0.50元": ["anhui"]}}
            q2 = {"removed": 1, "removed_names": ["互娱0.50元"],
                  "removed_provs": {"互娱0.50元": ["hunan"]}}
            built = [
                {"ts": "2026-12-22 12:00:00", "quanguo": q1},
                {"ts": "2026-12-22 12:05:00", "quanguo": q2},
            ]
            with open(os.path.join(art, "history.json"), "w", encoding="utf-8") as f:
                json.dump(built, f)
            m.ROOT, m.ART = tmp, art
            m.git_show = lambda rel: []
            added, total = m.merge_history(d)
            self.assertEqual((added, total), (1, 1))
            with open(os.path.join(d, "history.json"), encoding="utf-8") as f:
                h = json.load(f)
            self.assertEqual(len(h), 1)
            self.assertEqual(sorted(h[0]["quanguo"]["removed_provs"]["互娱0.50元"]),
                             ["anhui", "hunan"])
            self.assertIn("2026-12-22-12-05-00.json", m._SKIP_SHARDS)
        finally:
            m.ROOT, m.ART, m.git_show, m.read_json = saved
            shutil.rmtree(tmp, ignore_errors=True)


class TestFrontendProvs(unittest.TestCase):
    def test_four_pages_render_sync_provs(self):
        """V17：无逐条 pvline 黑字，标签右侧只留「涉及省份[N]」灰框。"""
        for rel in ("index.html", "lt/index.html", "dx/index.html", "gd/index.html"):
            s = open(os.path.join(ROOT, rel), encoding="utf-8").read()
            self.assertIn("_provs", s, rel)
            self.assertNotIn('<div class="pvline">', s, rel)
            self.assertNotIn("同步 ' + pvs.length + ' 省", s, rel)
            self.assertIn("__TREND_V16_NATIONAL", s, rel)
            self.assertIn("__TREND_V17_NAT_OVERVIEW", s, rel)
            self.assertIn(">涉及省份[' + names.length + ']</button>", s, rel)
            self.assertIn('pills += histNatSummary(c, {src:"hist", a:hi, b:ci});', s, rel)
            self.assertIn('title="同步省份：', s, rel)


if __name__ == "__main__":
    unittest.main(verbosity=2)
