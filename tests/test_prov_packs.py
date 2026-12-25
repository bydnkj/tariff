#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""省份包（一省一包 / 共享字典 / 历史驱动重压 / 全量加载）回归测试。"""
import gzip
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
V13 = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(V13, "scripts"))
spec = importlib.util.spec_from_file_location("bpp", os.path.join(V13, "scripts", "build_prov_packs.py"))
bp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bp)

PROVS = ["beijing", "guangdong", "hunan", "yunnan"]


def v3(items, fields, dicts=None, obj=False):
    keys = list(fields)
    out = []
    for it in items:
        row = [] if obj else [it["name"]]
        for k in keys:
            v = it.get("fields", {}).get(k, "")
            if dicts and k in dicts and isinstance(v, str) and v in dicts[k]:
                v = dicts[k].index(v)
            row.append(v)
        out.append(row)
    return {"v": 3, "m": "o" if obj else "f", "f": keys, "d": dicts or {}, "items": out}


def make_items(prefix, n, prov):
    out = []
    for i in range(n):
        out.append({
            "name": prefix + "业务" + str(i),
            "fields": {
                "方案编号": "26%s20%04d" % (prov[:2].upper(), i),
                "归属": "个人资费",
                "资费类型": "套餐",
                "资费标准": "99元/月",
                "适用地区": {"beijing": "北京", "guangdong": "广东",
                             "hunan": "湖南", "yunnan": "云南"}[prov],
                "上线日期": "2026年1月1日",
                "其他服务内容": "套餐内包含国内通用流量30GB，国内通话300分钟，超出后按标准资费计费。",
            },
        })
    return out


class TestProvPacks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="ppack-test-")
        bp.ROOT = cls.tmp
        data = os.path.join(cls.tmp, "data")
        os.makedirs(data)
        # 主站四省快照 + 全网通用板块 + 全国索引 + 变化历史
        for prov in PROVS:
            items = make_items(prov, 12, prov)
            f = ["方案编号", "归属", "资费类型", "资费标准", "适用地区", "上线日期", "其他服务内容"]
            json.dump(v3(items, f), open(os.path.join(data, prov + ".json"), "w", encoding="utf-8"),
                      ensure_ascii=False)
        common = make_items("全网", 8, "beijing")
        for it in common:
            it["fields"]["适用地区"] = "000"
            it["fields"]["方案编号"] = "26JT20%04d" % (common.index(it),)
            it["fields"]["归属"] = "政企资费"
        json.dump(v3(common, list(common[0]["fields"])),
                  open(os.path.join(data, "quanguo.json"), "w", encoding="utf-8"), ensure_ascii=False)
        qrows = []
        for it in common + make_items("索引", 5, "hunan"):
            f = it["fields"]
            code = f["方案编号"]
            if it["name"].startswith("索引"):
                code = "26HU21%04d" % (int(code[-4:]),)
                f = dict(f)
                f["方案编号"] = code
            qrows.append([it["name"], code, f["归属"], f["资费类型"],
                          99.0, "2026-01-01", code, f])
        json.dump({"u": "2026-12-21 00:00:00", "n": len(qrows), "items": qrows},
                  open(os.path.join(data, "qindex.json"), "w", encoding="utf-8"), ensure_ascii=False)
        hist = [{"ts": "2026-12-21 00:00:00", "beijing": {"added": 2, "removed": 0, "modified": 1,
                                                           "cleared": 0, "added_names": ["x"]}}]
        json.dump(hist, open(os.path.join(data, "history.json"), "w", encoding="utf-8"),
                  ensure_ascii=False)
        bp.build_site(bp.SITES[0], force_all=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_01_dec_v3(self):
        j = {"v": 3, "f": ["a", "b"], "d": {"a": ["重复值"]},
             "items": [["名称", 0, "直接值"]]}
        out = bp.dec_v3(j)
        self.assertEqual(out[0]["name"], "名称")
        self.assertEqual(out[0]["fields"]["a"], "重复值")
        self.assertEqual(out[0]["fields"]["b"], "直接值")

    def test_02_norm_item(self):
        it = {"title": "联通套餐", "fee": "0",
              "detail": {"reportNo": "26JT300001", "feesStandard": "99",
                         "feeUnit": "元/月", "commonData": "30", "dataUnit": "GB",
                         "serviceContent": "含30GB流量"}}
        n = bp.norm_item(it, "unicom")
        self.assertEqual(n["name"], "联通套餐")
        self.assertEqual(n["fields"]["资费标准"], "99元/月")
        self.assertEqual(n["fields"]["国内通用流量"], "30GB")
        self.assertEqual(n["fields"]["方案编号"], "26JT300001")

    def test_03_region_provs(self):
        self.assertEqual(bp.region_provs({"适用地区": "广东"}, "26GD200001"), {"guangdong"})
        self.assertEqual(bp.region_provs({"适用地区": "安徽、北京、广东"}, "26JT200001"),
                         {"anhui", "beijing", "guangdong"})
        self.assertEqual(bp.region_provs({"适用地区": "000"}, "26JT200001"), set())
        self.assertEqual(bp.region_provs({"适用地区": "长沙、株洲"}, "26HN200001"), {"hunan"})

    def test_04_manifest_and_packs(self):
        p = os.path.join(self.tmp, "data", "ppacks")
        m = json.load(open(os.path.join(p, "manifest.json"), encoding="utf-8"))
        self.assertEqual(len(m["packs"]), 32)
        self.assertEqual(m["total"], 61)   # 4*12 专属 + 8 通用 + 5 索引专属
        self.assertEqual(m["common"], 8)
        for prov, meta in m["packs"].items():
            self.assertTrue(os.path.exists(os.path.join(p, prov + ".json.gz")))
            self.assertEqual(meta["bytes"], os.path.getsize(os.path.join(p, prov + ".json.gz")))
        self.assertTrue(os.path.exists(os.path.join(p, "_dict.json.gz")))

    def test_05_check_pass(self):
        errs, st = bp.check_site(bp.SITES[0])
        self.assertEqual(errs, [])
        self.assertEqual(st["packs"], 32)

    def test_06_shared_dict(self):
        p = os.path.join(self.tmp, "data", "ppacks")
        dic = json.loads(gzip.decompress(open(os.path.join(p, "_dict.json.gz"), "rb").read()))
        self.assertEqual(len(set(dic["dict"])), len(dic["dict"]), "字典值必须去重")
        self.assertIn("套餐内包含国内通用流量30GB，国内通话300分钟，超出后按标准资费计费。", dic["dict"])
        self.assertIn("99元/月", dic["dict"])
        # 每行业务只引用字典，不重复携带长文本
        txt = gzip.decompress(open(os.path.join(p, "beijing.json.gz"), "rb").read()).decode()
        self.assertNotIn("套餐内包含国内通用流量", txt)

    def test_07_full_load_no_hiding(self):
        """选全国：全部省包并集 == 唯一业务全集；选单省：该省包覆盖专属 + 全部通用。"""
        p = os.path.join(self.tmp, "data", "ppacks")
        m = json.load(open(os.path.join(p, "manifest.json"), encoding="utf-8"))
        dic = json.loads(gzip.decompress(open(os.path.join(p, "_dict.json.gz"), "rb").read()))
        def stem(r):
            return dic["dict"][r[6] - 1] if isinstance(r[6], int) else r[6]
        packs = {}
        for prov in m["packs"]:
            txt = gzip.decompress(open(os.path.join(p, prov + ".json.gz"), "rb").read()).decode()
            lines = [x for x in txt.split("\n") if x]
            packs[prov] = set(stem(json.loads(x)) for x in lines[1:])
        union = set()
        for s in packs.values():
            union |= s
        self.assertEqual(len(union), m["total"])
        common = packs["quanguo"]
        self.assertEqual(len(common), m["common"])
        for prov in PROVS:
            self.assertTrue(common.issubset(packs[prov]), prov + " 缺通用业务")
            self.assertTrue(len(packs[prov]) > len(common), prov + " 缺专属业务")
        # 单省包内无重复
        for prov, s in packs.items():
            txt = gzip.decompress(open(os.path.join(p, prov + ".json.gz"), "rb").read()).decode()
            lines = [x for x in txt.split("\n") if x][1:]
            self.assertEqual(len(s), len(lines), prov + " 包内出现重复业务")

    def test_08_decode_line_fields(self):
        """前端 decodeLine 的等价还原：字段全量、价格与日期正确。"""
        p = os.path.join(self.tmp, "data", "ppacks")
        dic = json.loads(gzip.decompress(open(os.path.join(p, "_dict.json.gz"), "rb").read()))
        txt = gzip.decompress(open(os.path.join(p, "hunan.json.gz"), "rb").read()).decode()
        r = json.loads([x for x in txt.split("\n") if x][1])
        def dec(v):
            return "" if v is None else (dic["dict"][v - 1] if isinstance(v, int) else v)
        fields = {"方案编号": dec(r[1]), "归属": dec(r[2]), "资费类型": dec(r[3])}
        for k, v in zip(dic["keys"], r[7]):
            if v is not None:
                fields[k] = dec(v)
        self.assertEqual(fields["方案编号"], r[1] if isinstance(r[1], str) else dic["dict"][r[1] - 1])
        self.assertIn("资费标准", fields)
        self.assertIn("其他服务内容", fields)
        self.assertEqual(r[4], 99.0)
        self.assertEqual(dec(r[5]), "2026-01-01")

    def test_09_history_driven_repack(self):
        """变化历史里 beijing 有更新 → 主动重压 beijing（含通用联动）。"""
        r = bp.build_site(bp.SITES[0])
        self.assertIn("beijing", r["stats"]["repacked"])
        self.assertIn("guangdong", r["stats"]["kept"])

    def test_10_idempotent(self):
        """无新变化、历史无 beijing 更新时不再重复重压（沿用旧包）。"""
        hp = os.path.join(self.tmp, "data", "history.json")
        json.dump([{"ts": "2026-12-21 02:00:00", "xizang": {"added": 0, "removed": 0,
                    "modified": 0, "cleared": 0}}], open(hp, "w", encoding="utf-8"),
                  ensure_ascii=False)
        r = bp.build_site(bp.SITES[0])
        self.assertEqual(r["stats"]["repacked"], [])

    def test_11_slim(self):
        """共享字典引用 + gzip 的省包，明显小于每行重复携带全文的等价 NDJSON 包。"""
        p = os.path.join(self.tmp, "data", "ppacks")
        dic = json.loads(gzip.decompress(open(os.path.join(p, "_dict.json.gz"), "rb").read()))
        fp = os.path.join(p, "hunan.json.gz")
        txt = gzip.decompress(open(fp, "rb").read()).decode()
        lines = [x for x in txt.split("\n") if x][1:]
        def dec(v):
            return "" if v is None else (dic["dict"][v - 1] if isinstance(v, int) else v)
        full = []
        for line in lines:
            r = json.loads(line)
            fields = {k: dec(v) for k, v in zip(dic["keys"], r[7]) if v is not None}
            fields["方案编号"] = dec(r[1])
            fields["归属"] = dec(r[2])
            fields["资费类型"] = dec(r[3])
            full.append(json.dumps({"name": dec(r[0]), "fields": fields,
                                    "price": r[4], "date": dec(r[5]), "stem": dec(r[6])},
                                   ensure_ascii=False, separators=(",", ":")))
        plain = gzip.compress(("\n".join(full) + "\n").encode("utf-8"), 9, mtime=0)
        self.assertLess(os.path.getsize(fp), len(plain))


if __name__ == "__main__":
    unittest.main(verbosity=2)
