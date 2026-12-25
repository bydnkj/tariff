# -*- coding: utf-8 -*-
"""__FS_SEARCH_V25 回归：全国/省份资费智能弹出搜索、相关度排序与分类胶囊。"""
import os, re, subprocess, tempfile, zipfile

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


print("=== 1) 四站结构与交互标记 ===")
for p in PAGES:
    s = rd(p)
    check(p + " 引入 __FS_SEARCH_V1", "__FS_SEARCH_V1" in s and "function fsFiltered(scope)" in s)
    check(p + " 两模块升级弹出搜索框",
          all(('id="fsInput%s"' % x) in s and ('id="fsPop%s"' % x) in s
              and ('id="fsList%s"' % x) in s and ('id="fsMeta%s"' % x) in s for x in ["Q", "P"])
          and s.count('data-fs-all="q"') == 1 and s.count('data-fs-all="p"') == 1)
    check(p + " 分类胶囊条替换归属/类型下拉",
          all(('id="catbar%s"' % x) in s for x in ["Q", "P"])
          and s.count('<button class="pick" data-pick="own"') == 2
          and s.count('<button class="pick" data-pick="type"') == 2
          and s.count('data-pick="own" data-scope="q" hidden') == 1
          and s.count('data-pick="own" data-scope="p" hidden') == 1
          and s.count('data-pick="type" data-scope="q" hidden') == 1
          and s.count('data-pick="type" data-scope="p" hidden') == 1)
    check(p + " 智能/相关度排序与零元快捷",
          s.count('data-s="smart"') == 2 and s.count('data-s="rel" hidden') == 2
          and 'data-cat="zero"' in s and "fsClear(sc3)" in s and "fsOnInput(sc, t.value)" in s
          and "fsSetSort(scope, sb.getAttribute(\"data-s\"))" in s)
    check(p + " 默认智能排序与动效",
          'q:{ search:"", own:"", type:"", sort:"smart"' in s
          and 'p:{ search:"", own:"", type:"", sort:"smart"' in s
          and ".fs-pop{" in s and ".cat-chip{" in s and "@keyframes hsPopIn" in s)

print("=== 2) 真实评分算法单元测试（node） ===")
src = rd("index.html")
m = re.search(r"(function fsNorm\(s\)\{.*?\nfunction fsScore\(it, q, qn, parts\)\{.*?\n\})\nfunction fsHi\(", src, re.S)
check("可抽取资费评分函数", bool(m))
if m:
    js = """
function dateKey(it){ return it.__d || ""; }
function f(it, k){ return (it.fields || {})[k] || ""; }
%s
function run(q, it){
  it.__fsh = fsNorm(it.name + "\\u0001" + Object.keys(it.fields).map(function(k){return k + "\\u0001" + it.fields[k];}).join("\\u0001"));
  it.__fn = fsNorm(it.name);
  it.__fc = fsNorm(it.fields["方案编号"] || "");
  var query = fsQuery(q);
  return fsScore(it, query.qn, query.qn, query.parts);
}
var A = {name:"全球通等级尊享宽带（两年）", __d:"2026-09-16", fields:{
  "方案编号":"26BJ201091","资费标准":"40元/月","资费类型":"套餐","归属":"个人资费",
  "其他服务内容":"合约期内取消交纳承诺合约款200元，需归还光猫、机顶盒、路由器等设备及配件，带宽提速至1000M"}};
var B = {name:"5G升级包29元10G（立即生效）", __d:"2024-06-01", fields:{
  "方案编号":"25BJ000123","资费标准":"29元/月","资费类型":"加装包","归属":"个人资费",
  "其他服务内容":"包含10GB国内通用流量，光猫设备不另行提供"}};
var r = {
  exact: run("全球通等级尊享宽带（两年）", A),
  contain: run("全球通等级尊享宽带", A),
  code: run("26BJ201091", A),
  field: run("承诺合约款200元", A),
  order1: run("光猫 宽带", A),
  order2: run("宽带 光猫", A),
  mixed1: run("1000M 光猫", A),
  mixed2: run("光猫 1000M", A),
  miss: run("宽带 热水器", A),
  miss2: run("10086热线 营业厅", A),
  bHit: run("5G升级包", B)
};
console.log(JSON.stringify(r));
""" % (m.group(1),)
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as f:
        f.write(js)
        fn = f.name
    try:
        out = subprocess.check_output(["node", fn], text=True).strip()
    finally:
        os.remove(fn)
    r = __import__("json").loads(out)
    check("完整精确命中最高分", r["exact"] > r["contain"] > r["field"], r)
    check("方案编号命中高分", r["code"] > r["field"], r["code"])
    check("词序无关评分一致", r["order1"] == r["order2"] and r["order1"] > 0, r)
    check("数字+中文词序无关", r["mixed1"] == r["mixed2"] and r["mixed1"] > 0, r)
    check("不丢词不误报", r["miss"] == 0 and r["miss2"] == 0, r)
    check("其他业务也可命中", r["bHit"] > 0, r["bHit"])

print("=== 3) 长效框架包一致性 ===")
bundle = os.path.join(ROOT, "site-bundle.zip")
check("site-bundle.zip 存在", os.path.exists(bundle))
if os.path.exists(bundle):
    with zipfile.ZipFile(bundle) as z:
        for p in PAGES:
            s = z.read(p).decode("utf-8", "replace")
            check("包内 " + p + " 含新搜索与分类", "__FS_SEARCH_V1" in s and 'id="catbarQ"' in s and 'id="fsPopP"' in s)

print("\nRESULT: %d/%d PASS" % (TOTAL - len(FAIL), TOTAL))
if FAIL:
    for f in FAIL:
        print(" -", f)
    raise SystemExit(1)
