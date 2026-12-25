#!/usr/bin/env python3
"""固定网址 · 零跳转 / 零整页重载回归测试（V25）"""
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ok = 0
bad = []


def check(cond, label):
    global ok
    if cond:
        ok += 1
        print("PASS", label)
    else:
        bad.append(label)
        print("FAIL", label)


SITES = ["index.html", "lt/index.html", "dx/index.html", "gd/index.html"]

# 1. 四站均最先加载固定网址守卫
for f in SITES:
    s = (ROOT / f).read_text("utf-8")
    src = "../url-lock.js" if "/" in f else "url-lock.js"
    check('<script src="%s"></script>' % src in s[:1200], "%s 顶部加载 url-lock.js" % f)
    check("多线路跳线守卫" not in s, "%s 已移除跳线守卫" % f)
    check("location.replace(" not in s, "%s 无 location.replace" % f)
    check('location.href = location.pathname + "?_="' not in s, "%s 无查询串硬刷新" % f)
    check("__tariffHotUpdate" in s, "%s 接入无刷新热更新" % f)

# 2. 全局无自动跳转（排除注释与 url-lock 自身的地址栏规整）
BAD_PATS = [
    (r"location\.replace\s*\(", "location.replace"),
    (r"location\.assign\s*\(", "location.assign"),
    (r"location\.reload\s*\(", "location.reload"),
    (r"location\.href\s*=", "location.href="),
    (r'http-equiv\s*=\s*"refresh"', "meta refresh"),
]
for p in sorted(ROOT.rglob("*")):
    if p.suffix not in (".html", ".js"):
        continue
    rel = p.relative_to(ROOT).as_posix()
    if rel.startswith("tests/") or rel == "url-lock.js":
        continue
    s = p.read_text("utf-8", "replace")
    code = "\n".join(line for line in s.splitlines()
                     if not line.lstrip().startswith(("/*", "*", "//")))
    for pat, name in BAD_PATS:
        check(not re.search(pat, code), "%s 无 %s" % (rel, name))

# 3. 刷新闸门改为热更新
gate = (ROOT / "refresh-gate.js").read_text("utf-8")
check("location.replace" not in gate, "refresh-gate 无 location.replace")
check("'hot-updated'" in gate, "refresh-gate 返回 hot-updated")
check("tariff-refresh-hot-updated" in gate, "refresh-gate 派发热更新完成事件")

# 4. url-lock 守卫能力
lock = (ROOT / "url-lock.js").read_text("utf-8")
for token in ("__TARIFF_URL_LOCK_V1", "CANONICAL", "history.replaceState",
              "__tariffHotUpdate", "__tariffSoftRefresh", "clean()"):
    check(token in lock, "url-lock 含 %s" % token)

# 5. 导航页与旧别名无自动跳转
for f in ("nav.html", "unicom/index.html", "telecom/index.html", "gb/index.html"):
    s = (ROOT / f).read_text("utf-8")
    check("location.replace(" not in s and 'http-equiv="refresh"' not in s
          and "location.href =" not in s, "%s 无自动跳转" % f)

# 6. 框架包与版本清单纳入 url-lock.js
for script in ("scripts/build_site_bundle.py", "scripts/gen_framework_hash.py"):
    check('"url-lock.js"' in (ROOT / script).read_text("utf-8"), "%s 纳入 url-lock.js" % script)
with zipfile.ZipFile(ROOT / "site-bundle.zip") as z:
    check("url-lock.js" in z.namelist(), "site-bundle.zip 含 url-lock.js")
fw = (ROOT / "framework.json").read_text("utf-8")
check('"url-lock.js"' not in fw, "framework.json 不含自身自引用")

print("\nTOTAL %d PASS / %d FAIL" % (ok, len(bad)))
if bad:
    print("FAILED:", ", ".join(bad))
