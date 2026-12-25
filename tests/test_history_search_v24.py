# -*- coding: utf-8 -*-
"""__HS_SEARCH_V24 回归：变化历史「全部展开」→ 动效搜索弹出 + 全量业务条例模糊搜索。"""
import os, re, subprocess, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ["index.html", "lt/index.html", "dx/index.html", "gd/index.html"]
FAIL, TOTAL = [], 0


def check(name, cond, extra=""):
    global TOTAL
    TOTAL += 1
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(extra)) if not cond else ""))
    if not cond:
        FAIL.append(name)


def rd(p):
    return open(os.path.join(ROOT, p), encoding="utf-8").read()


print("=== 1) 四站移除「全部展开」，改为精细动效搜索弹出 ===")
for p in PAGES:
    s = rd(p)
    check(p + " 无 hTogAll 按钮与 histToggleAll 函数",
          'id="hTogAll"' not in s and "function histToggleAll" not in s and "histToggleAll()" not in s)
    check(p + " 搜索按钮与弹出面板",
          'id="hSearchBtn"' in s and 'id="hsPanel"' in s and 'id="hsInput"' in s
          and 'id="hsList"' in s and 'id="hsMeta"' in s and "搜索变化" in s)
    check(p + " 弹出动效与无障碍",
          "__HS_SEARCH_V1" in s and "@keyframes hsPopIn" in s and "@keyframes hsItemIn" in s
          and 'aria-expanded="false"' in s and "prefers-reduced-motion" in s)
    check(p + " 索引覆盖全部历史变化业务条例",
          "function hsEntry(hi, ci, type, name, bi, c, h)" in s
          and "KIND_ORDER.forEach(function(t)" in s
          and "histCurrentFull(name, c, af)" in s
          and "modified_before" in s and "modified_after" in s and "modified_details" in s
          and "removed_details" in s and "added_details" in s and "restored_details" in s)
    check(p + " 模糊匹配：完整串 / 多词 AND / n-gram 乱序",
          "function hsNorm(s)" in s and "function hsGrams(s, n)" in s
          and "function hsScore(e, q, qn, parts)" in s
          and "hsPartHit" in s and "r >= 0.65" in s)
    check(p + " 点击命中直接复用原业务详情弹窗",
          "openHistDetail(parseInt(hsIt.getAttribute(\"data-hi\"), 10)" in s
          and 'class="hs-item"' in s and "hsHi(" in s and "<mark>" in s)

print("=== 2) 模糊评分真实逻辑单元测试（node） ===")
src = rd("index.html")
m = re.search(r"(function hsNorm\(s\)\{.*?\nfunction hsScore\(e, q, qn, parts\)\{.*?\n\})\nfunction hsHi\(", src, re.S)
check("可抽取评分函数", bool(m))
if m:
    js = """
%s
function run(q){
  var qn = hsNorm(q);
  var parts = q.toLowerCase().split(/[\\s,，、;；|/]+/).map(hsNorm).filter(Boolean);
  return hsScore({hay: HAY, nhay: NHAY, t:"mod", hi:0}, q, qn, parts);
}
var HAY = hsNorm("全球通等级尊享宽带（两年） 北京 2026-12-24 16:40:33 字段修改 下线日期 2026年12月31日 ↓ 2027年1月31日 退订方式 营业厅、10086热线；如涉及爱家光网设备归还需到厅办理 ↓ 营业厅、10086热线 违约责任 合约期内取消交纳承诺合约款200元。取消需归还北京移动提供使用的光猫、机顶盒、路由器等设备及配件 ①合约期内如变更/退订/销户/转户/换代付/携转需承担违约责任，交纳承诺合约款200元。带宽提速至1000M");
var NHAY = hsNorm("全球通等级尊享宽带（两年） 北京");
var cases = [
  ["全球通等级尊享宽带（两年）", true],
  ["光猫 宽带", true],
  ["宽带 光猫", true],
  ["200元 光猫", true],
  ["10086热线 营业厅", true],
  ["营业厅、10086热线", true],
  ["宽带光猫", true],
  ["违约责任 承诺合约款", true],
  ["1000M 热水器", false],
  ["完全不存在的词条XYZ", false]
];
var bad = [];
cases.forEach(function(c){ var s = run(c[0]); if((s > 0) !== c[1]) bad.push(c[0] + "=" + s); });
console.log(JSON.stringify({bad:bad, total:cases.length}));
""" % (m.group(1),)
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(js)
        fn = f.name
    try:
        r = subprocess.run(["node", fn], capture_output=True, text=True, timeout=20)
        check("node 执行无异常", r.returncode == 0, r.stderr[:300])
        if r.returncode == 0:
            import json
            data = json.loads(r.stdout.strip())
            check("10 组模糊/乱序/负例全部符合预期", len(data["bad"]) == 0, data["bad"])
    finally:
        os.unlink(fn)

print("=== 3) 长效框架包包含新搜索代码 ===")
import zipfile, hashlib
z = zipfile.ZipFile(os.path.join(ROOT, "site-bundle.zip"))
for p in PAGES:
    raw = z.read(p).decode("utf-8", "replace")
    check("site-bundle.zip/" + p + " 含新搜索模块", "__HS_SEARCH_V1" in raw and 'id="hSearchBtn"' in raw)

print("TOTAL %d | FAIL %d" % (TOTAL, len(FAIL)))
raise SystemExit(1 if FAIL else 0)
