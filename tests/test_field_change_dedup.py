#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""「同一上游字段改动只触发一次」回归测试（纯离线，不联网）。

覆盖 2026-12-20 修复：
  * 主站同名多版本业务被 `{name: item}` 覆盖 → 每轮随机 A→B 伪字段修改；
  * 记录层「一次性触发」去重（逐字段无向指纹 + 48 小时窗口）；
  * 新改动 / 反向回弹 / 窗口外 / 无明细 / 增删混合等边界；
  * 四站接入点（主站 build_site + 联通/电信/广电 apply_field_change_dedup）。

用法: python3 tests/test_field_change_dedup.py
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile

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


bs = load_mod("bs_dedup_test", "scripts/build_site.py")
import field_change_dedup as fcd        # noqa: E402
import pipeline_common as pc            # noqa: E402
import site_compact as sc               # noqa: E402

NOW = "2026-12-20 18:20:00"


def m_item(name, **fields):
    f = {"资费标准": "10元/月", "方案编号": "P001", "权益": "含10G流量",
         "适用范围": "全国", "上线日期": "2025年1月1日"}
    f.update(fields)
    return {"name": name, "fields": f}


def det(*rows):
    return [{"field": f, "from": a, "to": b} for f, a, b in rows]


def rec(ts, **blocks):
    return dict({"ts": ts}, **blocks)


# ── 1. 指纹：无向 + 值归一 ──
def test_fingerprint():
    a = fcd.fingerprint("gansu", "套餐A", "方案编号", "26GS201104", "26GS200701")
    b = fcd.fingerprint("gansu", "套餐A", "方案编号", "26GS200701", "26GS201104")
    check("指纹无向：A→B 与 B→A 相同", a == b)
    c = fcd.fingerprint("gansu", "套餐A", "方案编号", "<p>26GS201104</p>", " 26GS200701 ")
    check("指纹剥离 HTML/空白", a == c, (a, c))
    check("不同板块指纹不同", a != fcd.fingerprint("hubei", "套餐A", "方案编号", "26GS201104", "26GS200701"))
    check("不同业务指纹不同", a != fcd.fingerprint("gansu", "套餐B", "方案编号", "26GS201104", "26GS200701"))
    check("不同字段指纹不同", a != fcd.fingerprint("gansu", "套餐A", "资费类型", "26GS201104", "26GS200701"))
    fps = fcd.fingerprints_of("gansu", "套餐A", det(("方案编号", "A", "B"), ("资费类型", "X", "Y")))
    check("差异列表展开为 2 个指纹", len(fps) == 2)


# ── 2. 线上真实场景回放：甘肃 IPTV 包连续 4 轮重复 ──
# 用真实发布过的分片构造台账（11:57 湖北、12:35 甘肃），
# 验证后续 13:25 / 14:40 / 16:54 的同一改动全部被抑制。
GAN_DET = det(
    ("方案编号", "26GS201104", "26GS200701"),
    ("资费类型", "套餐", "加装包"),
    ("下线日期", "2027年12月31日", "2999年12月31日"),
)
HUB_DET = det(
    ("方案编号", "25HB200263", "24HB203190"),
    ("资费类型", "营销活动", "套餐"),
)


FIXTURE = os.path.join(ROOT, "tests", "fixtures", "field_change_dedup_shards.json")


def _real_ledger():
    """用 tests/fixtures 里固定的真实分片快照回放（2026-12-20 的真实响应摘录）。

    不直接读 data/hist：历史分片会随历史小包轮更被清空/改写，仓库数据
    随时间变化会让回放测试失效。fixture 只保留 gansu / hubei 的
    modified_details，语义与真实分片一致（load_ledger 只读这个字段）。
    """
    history = [
        rec("2026-12-20 11:57:00"),
        rec("2026-12-20 12:35:35"),
        rec("2026-12-20 13:25:42"),
        rec("2026-12-20 14:40:16"),
        rec("2026-12-20 16:54:58"),
    ]
    tmp = tempfile.mkdtemp()
    try:
        with open(FIXTURE, encoding="utf-8") as f:
            shards = json.load(f)
        for fn, body in shards.items():
            with open(os.path.join(tmp, fn), "w", encoding="utf-8") as f:
                json.dump(body, f, ensure_ascii=False)
        return fcd.load_ledger(history, tmp, bs._hist_ts_file,
                               NOW, unpack=sc.unpack_shard)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_real_replay():
    ledger, scanned = _real_ledger()
    check("真实分片台账非空", len(ledger) > 0, len(ledger))
    check("参考历史窗口内 5 轮", scanned == 5, scanned)
    check("台账含甘肃 IPTV 方案编号指纹",
          fcd.fingerprint("gansu", "IPTV移动高清影视包（融合版）", "方案编号",
                          "26GS201104", "26GS200701") in ledger)
    check("台账含湖北送4800元话费指纹",
          fcd.fingerprint("hubei", "送4800元话费（200元24个月，保底399元）",
                          "方案编号", "25HB200263", "24HB203190") in ledger)
    # 本轮又抓到同一批改动（模拟 18:20 轮）
    cur = rec(NOW,
              gansu={"added": 0, "removed": 0, "modified": 1,
                     "modified_names": ["IPTV移动高清影视包（融合版）"],
                     "modified_details": {"IPTV移动高清影视包（融合版）": GAN_DET},
                     "modified_before": {"IPTV移动高清影视包（融合版）": {"方案编号": "26GS201104"}},
                     "modified_after": {"IPTV移动高清影视包（融合版）": {"方案编号": "26GS200701"}}},
              hubei={"added": 0, "removed": 0, "modified": 2,
                     "modified_names": ["送4800元话费（200元24个月，保底399元）",
                                        "送3600元话费（150元24个月，保底299元）"],
                     "modified_details": {
                         "送4800元话费（200元24个月，保底399元）": HUB_DET,
                         "送3600元话费（150元24个月，保底299元）": det(
                             ("方案编号", "25HB200272", "24HB203225"),
                             ("资费类型", "营销活动", "套餐"))}})
    out, sup, kept = fcd.filter_record(cur, ledger)
    check("真实场景抑制 3 条重复触发", sup == 3, (sup, kept))
    check("抑制后不再有实质变化", not fcd.has_change(out), out)
    check("抑制后板块不占位", "gansu" not in out and "hubei" not in out, list(out))


# ── 3. 边界：新改动 / 反向 / 窗口外 / 混合 / 无明细 / 增删 ──
def test_boundaries():
    ledger = fcd.fingerprints_of("gansu", "套餐A", GAN_DET)

    # 3.1 完全相同 → 抑制
    cur = rec(NOW, gansu={"modified": 1, "modified_names": ["套餐A"],
                          "modified_details": {"套餐A": GAN_DET}})
    out, sup, _ = fcd.filter_record(cur, ledger)
    check("完全相同差异被抑制", sup == 1 and not fcd.has_change(out))

    # 3.2 反向回弹 B→A → 仍属同一处调整，抑制
    rev = det(("方案编号", "26GS200701", "26GS201104"),
              ("资费类型", "加装包", "套餐"),
              ("下线日期", "2999年12月31日", "2027年12月31日"))
    out, sup, _ = fcd.filter_record(
        rec(NOW, gansu={"modified": 1, "modified_details": {"套餐A": rev}}), ledger)
    check("反向回弹不重复触发", sup == 1, sup)

    # 3.3 出现新字段值 → 触发一次，完整明细保留
    new = GAN_DET + [{"field": "资费标准", "from": "15元/月", "to": "18元/月"}]
    out, sup, kept = fcd.filter_record(
        rec(NOW, gansu={"modified": 1, "modified_details": {"套餐A": new}}), ledger)
    check("含新指纹时触发一次", sup == 0 and kept == 1 and fcd.has_change(out))
    check("新改动完整明细保留", out["gansu"]["modified_details"]["套餐A"] == new)

    # 3.4 只有部分字段重复、另一字段是新的 → 不误抑制
    part = [GAN_DET[0], {"field": "资费标准", "from": "15元/月", "to": "18元/月"}]
    out, sup, _ = fcd.filter_record(
        rec(NOW, gansu={"modified": 1, "modified_details": {"套餐A": part}}), ledger)
    check("部分重复部分新：不抑制", sup == 0 and fcd.has_change(out))

    # 3.5 窗口外旧指纹不再抑制
    old_hist = [rec("2026-12-01 10:00:00",
                    gansu={"modified": 1, "modified_details": {"套餐A": GAN_DET}})]
    tmp = tempfile.mkdtemp()
    try:
        ledger_old, scanned = fcd.load_ledger(old_hist, tmp, bs._hist_ts_file, NOW,
                                              unpack=sc.unpack_shard)
        check("窗口外历史不进入台账", scanned == 0 and not ledger_old, (scanned, ledger_old))
        out, sup, _ = fcd.filter_record(
            rec(NOW, gansu={"modified": 1, "modified_details": {"套餐A": GAN_DET}}), ledger_old)
        check("窗口外同一改动可再次触发", sup == 0 and fcd.has_change(out))
    finally:
        shutil.rmtree(tmp)

    # 3.6 无明细（明细被限量截断）→ 不漏报
    out, sup, _ = fcd.filter_record(
        rec(NOW, gansu={"modified": 3, "modified_names": ["A", "B", "C"]}), ledger)
    check("无明细条目不抑制（不漏报）", sup == 0 and out["gansu"]["modified"] == 3)

    # 3.7 增删混合：重复字段改动被抑制，added/removed 保留
    cur = rec(NOW, gansu={"added": 2, "removed": 1, "modified": 1,
                          "added_names": ["新增1", "新增2"], "removed_names": ["下架1"],
                          "modified_names": ["套餐A"],
                          "modified_details": {"套餐A": GAN_DET},
                          "modified_before": {"套餐A": {"方案编号": "26GS201104"}},
                          "modified_after": {"套餐A": {"方案编号": "26GS200701"}},
                          "modified_list": [{"title": "套餐A"}]})
    out, sup, _ = fcd.filter_record(cur, ledger)
    g = out["gansu"]
    check("混合轮次仅抑制字段修改", sup == 1 and g["added"] == 2 and g["removed"] == 1, g)
    check("抑制后计数/名单/快照/list 同步清理",
          g["modified"] == 0 and not g["modified_names"] and
          not g["modified_details"] and not g["modified_before"] and
          not g["modified_after"] and not g["modified_list"], g)
    check("混合轮次仍有实质变化", fcd.has_change(out))


# ── 4. 主站根因：同名多版本一对一配对 ──
def test_main_same_name_versions():
    a = m_item("同名套餐", 方案编号="26GS201104", 资费类型="套餐", 下线日期="2027年12月31日")
    b = m_item("同名套餐", 方案编号="26GS200701", 资费类型="加装包", 下线日期="2999年12月31日")
    # 4.1 顺序稳定：两版都在，无任何变化
    r = bs.diff_items([a, b], [a, b])
    check("同名两版顺序稳定时零变化",
          len(r[0]) == 0 and len(r[1]) == 0 and len(r[2]) == 0, (r[0], r[1], r[2]))
    # 4.2 源站返回顺序抖动（旧实现会每轮产出 A→B / B→A 伪字段修改）
    r = bs.diff_items([a, b], [b, a])
    check("同名两版顺序抖动不产生伪字段修改",
          len(r[0]) == 0 and len(r[1]) == 0 and len(r[2]) == 0, (r[0], r[1], r[2]))
    # 4.3 其中一个版本真实改了字段：只报 1 条
    b2 = m_item("同名套餐", 方案编号="26GS200701", 资费类型="加装包",
                下线日期="2999年12月31日", 资费标准="18元/月")
    r = bs.diff_items([a, b], [a, b2])
    check("同名两版中真实改动仍被检出", len(r[2]) == 1 and bool(r[3]), (len(r[2]), r[3]))
    check("真实改动明细字段正确",
          any(x["field"] == "资费标准" and x["to"] == "18元/月"
              for x in r[3].get("同名套餐", [])), r[3])
    # 4.4 两版都改：明细合并不覆盖
    a2 = m_item("同名套餐", 方案编号="26GS201104", 资费类型="套餐",
                下线日期="2027年12月31日", 权益="含20G流量")
    r = bs.diff_items([a, b], [a2, b2])
    rows = r[3].get("同名套餐", [])
    check("同名两版同时改动：明细合并", len(r[2]) == 2 and len(rows) == 2, (len(r[2]), rows))
    # 4.5 新增一个同名第三版：只报新增，不把已有版本误判成修改
    c = m_item("同名套餐", 方案编号="26GS300001", 资费类型="套餐")
    r = bs.diff_items([a, b], [a, b, c])
    check("新增同名第三版记为新增而非字段修改",
          len(r[0]) == 1 and len(r[2]) == 0, (r[0], r[2]))


# ── 5. 子站统一入口 apply_field_change_dedup ──
def test_subsite_entry():
    tmp = tempfile.mkdtemp()
    try:
        hd = os.path.join(tmp, "hist")
        os.makedirs(hd)
        # 子站分片名 = ts + 8 小时
        fn = pc._hist_ts_file("2026-12-20 09:00:00", 8)
        det_lt = det(("saleChnl", "线下", "线上"),
                     ("offDate", "2027-01-01", "2028-01-01"))
        with open(os.path.join(hd, fn), "w", encoding="utf-8") as f:
            json.dump({"fujian": {"modified_details": {"流量王10元（福建）": det_lt}}},
                      f, ensure_ascii=False)
        history = [{"ts": "2026-12-20 09:00:00", "fujian": {"modified": 1}}]
        changes = {"fujian": {"added": 0, "removed": 0, "modified": 1,
                              "modified_names": ["流量王10元（福建）"],
                              "modified_details": {"流量王10元（福建）": det(
                                  ("saleChnl", "线下", "线上"),
                                  ("offDate", "2027-01-01", "2028-01-01"))}}}
        out = pc.apply_field_change_dedup(changes, history, tmp, "2026-12-20 10:00:00")
        check("子站分片台账抑制重复字段修改", out == {}, out)
        # 新改动仍触发
        changes2 = {"fujian": {"added": 0, "removed": 0, "modified": 1,
                               "modified_names": ["流量王10元（福建）"],
                               "modified_details": {"流量王10元（福建）": det(
                                   ("saleChnl", "线上", "全渠道"))}}}
        out2 = pc.apply_field_change_dedup(changes2, history, tmp, "2026-12-20 10:00:00")
        check("子站新字段值仍触发一次", out2.get("fujian", {}).get("modified") == 1, out2)
    finally:
        shutil.rmtree(tmp)


# ── 6. 四站接入点静态检查 ──
def test_wiring():
    def src(p):
        with open(os.path.join(ROOT, p), encoding="utf-8") as f:
            return f.read()
    main = src("scripts/build_site.py")
    check("主站导入一次性触发去重模块", "from field_change_dedup import" in main)
    check("主站在写历史前调用 filter_record", "rec, _sup, _kept = filter_record(rec, _ledger)" in main)
    check("主站过滤后重算 has_change", "has_change = _record_has_change(rec)" in main)
    for p in ("pipelines/unicom_pipeline.py", "pipelines/telecom_pipeline.py",
              "pipelines/gb_pipeline.py"):
        s = src(p)
        check("子站接入 apply_field_change_dedup / " + p.split("/")[-1],
              "apply_field_change_dedup" in s and
              "changes = apply_field_change_dedup(changes, history, out_dir, now)" in s)
    common = src("pipelines/pipeline_common.py")
    check("通用管线提供子站统一入口", "def apply_field_change_dedup(" in common)
    check("去重窗口可通过环境变量配置", "FIELD_CHANGE_DEDUP_HOURS" in src("pipelines/field_change_dedup.py"))


for fn in (test_fingerprint, test_real_replay, test_boundaries,
           test_main_same_name_versions, test_subsite_entry, test_wiring):
    fn()

print("\n共 %d 项，失败 %d 项" % (CHECKS, len(FAIL)))
if FAIL:
    print("失败项: " + ", ".join(FAIL))
    sys.exit(1)
