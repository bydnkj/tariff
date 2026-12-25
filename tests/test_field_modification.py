#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""「字段修改」判定能力回归测试（纯离线，不联网）。

覆盖 2026-12-20 修复的四类漏报 / 展示 bug：
  1. 移动主站：compact 基线丢空字段 → _structure_upgraded 恒 True →
     pair_renamed_only 绕过字段比对，变化历史里「字段修改」彻底消失。
  2. 联通站：完整目录精确差分把 modified 硬编码为 0。
  3. pipeline_common.item_fields 只固定取 4 个顶层键，其它字段改动被忽略。
  4. site_compact.pack_shard 把整个板块块删掉，modified_details 在分片里丢失。

用法: python3 tests/test_field_modification.py
"""
import importlib.util
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipelines"))

FAIL = []
CHECKS = 0


def check(name, cond, extra=""):
    global CHECKS
    CHECKS += 1
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(extra)) if not cond else ""))
    if not cond:
        FAIL.append(name)


def load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


bs = load_mod("bs_test", "scripts/build_site.py")
import site_compact as sc           # noqa: E402
import pipeline_common as pc       # noqa: E402
import unicom_pipeline as up       # noqa: E402


def m_item(name, **fields):
    f = {"资费标准": "10元/月", "方案编号": "P001", "权益": "含10G流量",
         "适用范围": "全国", "上线日期": "2025年1月1日", "下线日期": ""}
    f.update(fields)
    return {"name": name, "fields": f}


# ── 1. 移动主站：任意字段改动都触发 modified ──
def test_main_any_field():
    cases = [
        ("资费标准", {"资费标准": "12元/月"}),
        ("权益", {"权益": "含20G流量"}),
        ("适用范围", {"适用范围": "仅限北京"}),
        ("方案编号", {"方案编号": "P002"}),
        ("新增说明字段", {"其他说明": "新增说明内容"}),
        ("上下线日期", {"下线日期": "2027年12月31日"}),
    ]
    for label, diff in cases:
        old, new = m_item("算力套餐-5.9元"), m_item("算力套餐-5.9元", **diff)
        a, r, m, md, mb, ma = bs.diff_items([old], [new])
        ok = len(a) == 0 and len(r) == 0 and len(m) == 1 and bool(md) and bool(mb) and bool(ma)
        check("主站任意字段改动触发字段修改 / " + label, ok, (len(a), len(r), len(m), md))
        if md:
            fields = [x["field"] for x in md["算力套餐-5.9元"]]
            check("主站字段明细含改动字段 / " + label,
                  list(diff.keys())[0] in fields, fields)


def test_main_noise_not_reported():
    old = m_item("X")
    new = m_item("X")
    # 空值字段、纯 HTML 标签、多余空白都不是业务内容改动
    new["fields"]["国内通用流量"] = ""
    new["fields"]["其他说明"] = "<p> </p>"
    new["fields"]["权益"] = " 含10G流量 "
    a, r, m, md, _, _ = bs.diff_items([old], [new])
    check("主站空字段/HTML/空白噪音不误报", len(a) == 0 and len(r) == 0 and len(m) == 0, (a, r, m))


def test_structure_upgrade_not_false_positive():
    # compact 基线：unpack_obj 丢弃空值字段；原始快照：保留空字符串字段
    old = [m_item("A")]
    new = [m_item("A")]
    for extra in ("国内通用流量", "短信", "定向流量", "宽带", "其他说明"):
        new[0]["fields"][extra] = ""
    compact_base = sc.unpack_obj(sc.pack_obj({"timestamp": "t", "items": old}))
    ok, nk = bs._field_keys(compact_base["items"]), bs._field_keys(new)
    check("非空字段键集口径一致", ok == nk, (ok, nk))
    check("compact 基线 vs 原始快照不误判结构升级",
          not bs._structure_upgraded(compact_base["items"], new))
    a, r, m, md, _, _ = bs.diff_items(compact_base["items"], new)
    check("compact 基线 vs 原始快照不产生假修改", len(m) == 0, (a, r, m))


def test_clean_shell_keeps_names():
    hist = [{"ts": "2026-12-20 10:00:00",
             "beijing": {"added": 0, "removed": 0, "modified": 2,
                         "modified_names": ["套餐A", "套餐B"]}}]
    out = bs.clean_shell_modified_records(hist)
    check("有 modified_names 时不被误归零", out[0]["beijing"]["modified"] == 2, out)


def test_reverse_guard_keeps_modified():
    a = {"ts": "t1", "beijing": {"added": 5, "removed": 0, "modified": 0}}
    b = {"ts": "t2", "beijing": {"added": 0, "removed": 5, "modified": 3}}
    check("板块有字段修改时不判整体回弹", not bs.is_reverse_change(a, b))


def test_shard_keeps_modified_details():
    det = {"quanguo": {
        "modified_details": {"套餐A": [{"field": "资费标准", "from": "10元/月", "to": "12元/月"}]},
        "modified_before": {"套餐A": {"资费标准": "10元/月", "权益": "含10G"}},
        "modified_after": {"套餐A": {"资费标准": "12元/月", "权益": "含10G"}},
    }}
    packed = sc.pack_shard(det)
    back = sc.unpack_shard(json.loads(json.dumps(packed, ensure_ascii=False)))
    q = back.get("quanguo") or {}
    check("分片保留 modified_details", bool(q.get("modified_details")), list(q.keys()))
    check("分片保留 modified_before/after",
          bool(q.get("modified_before")) and bool(q.get("modified_after")))
    check("分片逐字段明细内容正确",
          q.get("modified_details", {}).get("套餐A", [{}])[0].get("to") == "12元/月",
          q.get("modified_details"))


# ── 2. pipeline_common：四站通用字段比对 ──
def u_item(title="联通畅享套餐", **detail):
    d = {"name": title, "reportNo": "26JT300169", "codeType": "套餐",
         "feesStandard": "29", "feeUnit": "元/月", "commonData": "20",
         "serviceContent": "含20G流量"}
    d.update(detail)
    return {"id": "cucc_26JT300169", "title": title, "fee": "29",
            "firstLevel": "套餐", "secondLevel": "其他",
            "reportNo": "26JT300169", "source_id": "s1", "detail": d}


def test_common_any_field():
    cases = [
        ("detail 服务内容", {"serviceContent": "含30G流量"}),
        ("detail 资费标准", {"feesStandard": "39"}),
        ("detail 权益/其它说明", {"otherNotes": "新增说明"}),
    ]
    for label, diff in cases:
        old, new = u_item(), u_item(**diff)
        d = pc.field_diff_items(old, new)
        check("通用字段改动检出 / " + label, bool(d), d)
        r = pc.diff_items([old], [new])
        check("通用 diff_items 落到 modified / " + label,
              len(r["modified_items"]) == 1 and bool(r["modified_details"]), r)

    # 顶层业务字段（非固定 4 键）改动也要触发
    old, new = u_item(), u_item()
    new["reportNo"] = "26JT300170"
    check("顶层 reportNo 改动触发字段修改", bool(pc.field_diff_items(old, new)),
          pc.field_diff_items(old, new))
    # 内部标识不触发
    old, new = u_item(), u_item()
    new["source_id"] = "s2"
    check("内部 source_id 改动不误报", not pc.field_diff_items(old, new))


def test_slim_and_noise_keep_modified():
    r = {"added": 100, "removed": 100, "modified": 45,
         "added_names": ["a"] * 100, "removed_names": ["r"] * 100,
         "modified_names": ["m%d" % i for i in range(45)],
         "modified_details": {"m%d" % i: [{"field": "资费标准", "from": "1", "to": "2"}]
                              for i in range(45)}}
    s = pc.slim_change(r)
    check("瘦身保留 modified 计数", s["modified"] == 45, s.get("modified"))
    check("瘦身不截断 modified_names", len(s["modified_names"]) == 45, len(s["modified_names"]))
    check("瘦身不截断 modified_details", len(s["modified_details"]) == 45)
    n = pc.mark_noise(r, 200)
    check("噪声护栏保留 modified", n["modified"] == 45 and len(n["modified_names"]) == 45,
          n.get("modified"))
    check("has_real_change 认字段修改", pc.has_real_change({"added": 0, "removed": 0, "modified": 1}))


# ── 3. 联通完整目录精确差分 ──
def test_unicom_exact_update():
    pool = {"quanguo": {}}
    base = u_item()
    a, r, mp, mig = up.exact_scope_update("quanguo", [base], pool)
    check("联通首轮建池不报修改", len(a) == 1 and len(mp) == 0, (len(a), len(mp)))
    changed = u_item(serviceContent="含30G流量")
    a, r, mp, mig = up.exact_scope_update("quanguo", [changed], pool)
    check("联通同 ID 内容改动触发字段修改", len(mp) == 1, (len(a), len(r), len(mp)))
    if mp:
        o, n, d = mp[0]
        check("联通字段明细正确", d[0]["field"] == "serviceContent" and d[0]["to"] == "含30G流量", d)
        check("联通修改前快照含全字段", "serviceContent" in up.field_snapshot_all(o))
        check("联通修改后快照含全字段", "serviceContent" in up.field_snapshot_all(n))
    # 顶层字段改动也能触发
    changed2 = u_item()
    changed2["fee"] = "39"
    a, r, mp, mig = up.exact_scope_update("quanguo", [changed2], pool)
    check("联通顶层 fee 改动触发字段修改", len(mp) == 1, (len(a), len(r), len(mp)))


if __name__ == "__main__":
    test_main_any_field()
    test_main_noise_not_reported()
    test_structure_upgrade_not_false_positive()
    test_clean_shell_keeps_names()
    test_reverse_guard_keeps_modified()
    test_shard_keeps_modified_details()
    test_common_any_field()
    test_slim_and_noise_keep_modified()
    test_unicom_exact_update()
    print("\n%d 项检查，失败 %d 项" % (CHECKS, len(FAIL)))
    if FAIL:
        print("失败项: " + ", ".join(FAIL))
        sys.exit(1)
    print("字段修改判定能力回归测试全部通过")
