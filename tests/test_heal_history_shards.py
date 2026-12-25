# -*- coding: utf-8 -*-
"""历史详情分片自愈脚本（scripts/heal_history_shards.py）回归测试（离线）。

覆盖：
  * 分片文件名的时区口径（主站原样、子站 +8h）；
  * 空占位 / 非空判定；
  * modified 轮次筛选；
  * 目标发现：空占位、板块覆盖不完整都算目标，完整分片不动；
  * 版本挑选（取内容最大的一份）；
  * 恢复写入与「不完整版本不覆盖」保护；
  * 与 site_compact 紧凑编码的兼容。

用法: python3 tests/test_heal_history_shards.py
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

FAIL, TOTAL = [], 0


def check(name, cond, extra=""):
    global TOTAL
    TOTAL += 1
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(extra)) if not cond else ""))
    if not cond:
        FAIL.append(name)


def load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


H = load_mod("heal_history_shards", "scripts/heal_history_shards.py")


# ── 1. 文件名时区口径 ──
def test_hist_name():
    check("主站分片名原样", H.hist_name("2026-12-20 11:57:00", 0) == "2026-12-20-11-57-00.json")
    check("子站分片名 +8h", H.hist_name("2026-12-20 03:01:53", 8) == "2026-12-20-11-01-53.json",
          H.hist_name("2026-12-20 03:01:53", 8))
    check("跨天进位正确", H.hist_name("2026-12-20 20:30:00", 8) == "2026-12-21-04-30-00.json",
          H.hist_name("2026-12-20 20:30:00", 8))


# ── 2. 占位判定 ──
def test_placeholder():
    for raw, want in [(b"", True), (b"{}", True), (b"{} ", True), (b"[]", True),
                      (b"null", True), (b'{}', True), (b'{"a":1}', False), (b"[]]", False)]:
        check("占位判定 %r -> %s" % (raw, want), H.is_placeholder_bytes(raw) == want,
              H.is_placeholder_bytes(raw))


# ── 3. 目标发现与覆盖度 ──
def test_find_targets():
    tmp = tempfile.mkdtemp()
    try:
        data = os.path.join(tmp, "data")
        hist = os.path.join(data, "hist")
        os.makedirs(hist)
        history = [
            {"ts": "2026-12-20 11:57:00", "hubei": {"modified": 1, "modified_names": ["A"]}},
            {"ts": "2026-12-20 12:35:35", "gansu": {"modified": 1, "modified_names": ["B"]}},
            {"ts": "2026-12-20 13:25:42", "gansu": {"modified": 1, "modified_names": ["C"]},
             "hubei": {"modified": 2, "modified_names": ["D", "E"]}},
            {"ts": "2026-12-20 14:40:16", "hubei": {"added": 2, "added_names": ["X"]}},
        ]
        with open(os.path.join(data, "history.json"), "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False)
        # 11:57 -> 空占位
        with open(os.path.join(hist, "2026-12-20-11-57-00.json"), "w", encoding="utf-8") as f:
            f.write("{}")
        # 12:35 -> 完整
        with open(os.path.join(hist, "2026-12-20-12-35-35.json"), "w", encoding="utf-8") as f:
            json.dump({"gansu": {"modified_details": [{"field": "x", "from": "1", "to": "2"}]}},
                      f, ensure_ascii=False)
        # 13:25 -> 只覆盖 gansu，缺 hubei
        with open(os.path.join(hist, "2026-12-20-13-25-42.json"), "w", encoding="utf-8") as f:
            json.dump({"gansu": {"modified_details": [{"field": "x", "from": "1", "to": "2"}]}},
                      f, ensure_ascii=False)
        # 14:40 无 modified 轮次，仅 added
        with open(os.path.join(hist, "2026-12-20-14-40-16.json"), "w", encoding="utf-8") as f:
            f.write("{}")

        targets = H.find_targets("mobile", root=tmp, only_modified=True)
        names = {t[0] for t in targets}
        check("空占位进入目标", "data/hist/2026-12-20-11-57-00.json" in names)
        check("覆盖不完整进入目标", "data/hist/2026-12-20-13-25-42.json" in names)
        check("完整分片不动", "data/hist/2026-12-20-12-35-35.json" not in names)
        check("无 modified 轮次不动", "data/hist/2026-12-20-14-40-16.json" not in names)
        need_by_name = dict((os.path.basename(p), n) for p, n in targets)
        check("目标携带需要覆盖的板块集合",
              need_by_name.get("2026-12-20-13-25-42.json") == {"gansu", "hubei"},
              need_by_name.get("2026-12-20-13-25-42.json"))
        check("only_modified=False 时含全部空占位",
              any(t[0].endswith("2026-12-20-14-40-16.json") for t in
                  H.find_targets("mobile", root=tmp, only_modified=False)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ── 4. 版本挑选 ──
def test_pick():
    v = [("aaa", 2), ("bbb", 1075), ("ccc", 4982), ("ddd", 10463), ("eee", 0)]
    check("取内容最大的非空版本", H.pick_best_version(v) == "ddd")
    check("全空返回 None", H.pick_best_version([("a", 2), ("b", 0)]) is None)
    check("空列表返回 None", H.pick_best_version([]) is None)


# ── 5. 恢复写入 + 残缺版本不覆盖保护 ──
class FakeApi:
    def __init__(self, versions, content):
        self._v = versions
        self._c = content

    def versions_of(self, path, per_page=30):
        return self._v

    def read_content(self, path, ref):
        return self._c.get(ref, b"")


def test_heal_one():
    tmp = tempfile.mkdtemp()
    try:
        rel = "data/hist/2026-12-20-13-25-42.json"
        p = os.path.join(tmp, rel)
        os.makedirs(os.path.dirname(p))
        with open(p, "w", encoding="utf-8") as f:
            f.write("{}")
        full = json.dumps({"gansu": {"modified_details": []},
                           "hubei": {"modified_details": []}}, ensure_ascii=False).encode()
        small = json.dumps({"gansu": {"modified_details": []}}, ensure_ascii=False).encode()
        api = FakeApi([("s1", 2), ("s2", len(small)), ("s3", len(full))],
                      {"s1": b"{}", "s2": small, "s3": full})
        # 先干跑：不写盘
        st = H.heal_one(rel, api=api, root=tmp, dry_run=True, need_sections={"gansu", "hubei"})
        check("dry-run 返回 would-heal", st == "would-heal", st)
        check("dry-run 不写盘", os.path.getsize(p) == 2)
        # 真写
        st = H.heal_one(rel, api=api, root=tmp, dry_run=False, need_sections={"gansu", "hubei"})
        check("apply 返回 healed", st == "healed", st)
        d = json.load(open(p, encoding="utf-8"))
        check("恢复了更完整的版本", set(d.keys()) == {"gansu", "hubei"}, list(d.keys()))
        # 再跑一次：应跳过（已非空且覆盖完整）
        st = H.heal_one(rel, api=api, root=tmp, dry_run=False, need_sections={"gansu", "hubei"})
        check("幂等：已完整不再处理", st == "skip-not-empty", st)

        # 占位分片：历史版本只覆盖部分板块也比空着强 -> 应恢复
        rel2 = "data/hist/2026-12-20-99-99-99.json"
        p2 = os.path.join(tmp, rel2)
        with open(p2, "w", encoding="utf-8") as f:
            f.write("{}")
        api2 = FakeApi([("s1", len(small))], {"s1": small})
        st = H.heal_one(rel2, api=api2, root=tmp, dry_run=False,
                        need_sections={"gansu", "hubei"})
        check("占位分片可先用部分恢复", st == "healed", st)
        check("部分恢复后覆盖到 gansu", "gansu" in json.load(open(p2, encoding="utf-8")))

        # 历史版本不比现状更完整时不覆盖
        rel3 = "data/hist/2026-12-20-88-88-88.json"
        p3 = os.path.join(tmp, rel3)
        with open(p3, "w", encoding="utf-8") as f:
            json.dump({"gansu": {"modified_details": []}}, f, ensure_ascii=False)
        st = H.heal_one(rel3, api=api2, root=tmp, dry_run=False,
                        need_sections={"gansu", "hubei"})
        check("不更完整的版本不覆盖", st == "skip-partial", st)
        check("不覆盖后原内容保持",
              json.load(open(p3, encoding="utf-8")) == {"gansu": {"modified_details": []}})

        # 历史里没有非空版本：占位分片保持不动
        rel4 = "data/hist/2026-12-20-77-77-77.json"
        p4 = os.path.join(tmp, rel4)
        with open(p4, "w", encoding="utf-8") as f:
            f.write("{}")
        st = H.heal_one(rel4, api=FakeApi([("s1", 2)], {"s1": b"{}"}), root=tmp,
                        dry_run=False, need_sections={"gansu"})
        check("无可用历史版本 -> skip-no-history", st == "skip-no-history", st)
        check("无历史版本时仍为占位", os.path.getsize(p4) == 2)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ── 6. 兼容 site_compact 紧凑编码 ──
def test_compact_sections():
    check("普通 JSON 解析板块", H.parse_shard_sections(
        b'{"gansu":{"modified_details":[]},"hubei":{}}') == {"gansu", "hubei"})
    check("空占位 -> 空集", H.parse_shard_sections(b"{}") == set())
    check("非法 JSON -> 空集", H.parse_shard_sections(b"not json") == set())


# ── 7. 静态接线 ──
def test_wiring():
    src = open(os.path.join(ROOT, "scripts", "heal_history_shards.py"), encoding="utf-8").read()
    check("支持 --dry-run / --apply", "--dry-run" in src and "--apply" in src)
    check("支持 --rebuild-packs", "rebuild-packs" in src and "build_history_packs.py" in src)
    check("默认值有界（limit）", "--limit" in src)


for fn in (test_hist_name, test_placeholder, test_find_targets, test_pick,
           test_heal_one, test_compact_sections, test_wiring):
    fn()

print("\n共 %d 项，失败 %d 项" % (TOTAL, len(FAIL)))
if FAIL:
    print("失败项: " + ", ".join(FAIL))
    sys.exit(1)
