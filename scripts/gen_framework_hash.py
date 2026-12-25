#!/usr/bin/env python3
"""计算「当前哈希值」，取前 8 位作为框架版本号，并写入主站关于页。

参考 tc 站点二级设置页的哈希计算与补齐方式（scripts/gen-hash.js）：
  - 对有序的「相对路径 + 内容 SHA-256」序列再算一次 SHA-256，取 hex 前 8 位；
  - 自引用补齐：计算前把四页 HTML 里的版本号位置统一替换为固定占位符
    __FRAMEWORK_HASH__，因此「回填哈希」不改变参与计算的内容，脚本可重复
    运行且结果幂等（补齐 8 位、不足补零，避免出现空版本号）。

产物：
  framework.json               云端版本号文件（前端守卫据此比对主动刷新）
  index.html 关于页下方        版本号：xxxxxxxx
  四页 <html data-fw-hash=>     本地框架版本指纹

用法：
    python3 scripts/gen_framework_hash.py
    python3 scripts/gen_framework_hash.py --check   # 只校验不写入
"""
import argparse
import datetime
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLACEHOLDER = "__FRAMEWORK_HASH__"

# 参与哈希的框架文件（有序，缺文件跳过但不改变其它文件顺序）
FRAMEWORK_FILES = [
    "index.html", "sw.js", "line-router.js", "update-client.js", "ppack-client.js",
    "content-cache.js", "html-setters-polyfill.js", "template-for-polyfill.js", "partial-stream.js",
    "prefetch.js", "framework-guard.js", "history-pack-client.js", "refresh-gate.js",
    "url-lock.js", "stream-hash-client.js", "manifest.json", "version.json",
    "nav.html", "push-center.html",
    "lt/index.html", "lt/sw.js", "lt/version.json",
    "dx/index.html", "dx/sw.js", "dx/version.json",
    "gd/index.html", "gd/sw.js", "gd/version.json",
]
# 参与哈希的「当前业务内容」：四站核心数据 + 更新包清单 + 内容包清单
DATA_FILES = [
    "site-bundle.json",
    "data/latest.json", "data/history_version.json", "data/updates/manifest.json",
    "data/fetch_status.json", "data/hpacks/manifest.json",
    "lt/data/latest.json", "lt/data/history_version.json", "lt/data/updates/manifest.json",
    "lt/data/hpacks/manifest.json",
    "dx/data/latest.json", "dx/data/history_version.json", "dx/data/updates/manifest.json",
    "dx/data/hpacks/manifest.json",
    "gd/data/latest.json", "gd/data/history_version.json", "gd/data/updates/manifest.json",
    "gd/data/hpacks/manifest.json",
]
# 说明：site-bundle.json 的 contents 已含四站 data/hpacks/*.json.gz 的哈希，
# 因此任一站点出现新的变化历史小包都会改变 site-bundle.json → 改变这里的
# 框架版本号前八位；version-days.json 刻意不参与，避免「记录哈希→哈希又变」
# 的自引用循环。
SITE_DIRS = {"mobile": "", "unicom": "lt/", "telecom": "dx/", "gb": "gd/"}

# 四页 HTML 中的版本号位置：计算哈希前统一补齐为占位符
HASH_RE_LIST = [
    ('data-fw-hash="[0-9a-f]{8}"', 'data-fw-hash="%s"'),
    ('id="fwHash">[0-9a-f]{8}<', 'id="fwHash">%s<'),
]


def read(rel):
    p = os.path.join(ROOT, rel)
    if not os.path.isfile(p):
        return None
    with open(p, "rb") as f:
        return f.read()


def normalize_html(raw):
    """把 HTML 里的版本号回填位替换为占位符，保证哈希幂等。"""
    import re
    s = raw.decode("utf-8", "replace")
    for pat, _ in HASH_RE_LIST:
        s = re.sub(pat, pat.replace("[0-9a-f]{8}", PLACEHOLDER), s)
    # 整体框架包指纹在 build_site_bundle 阶段回填，这里归一化避免自引用
    s = re.sub(r'data-bundle-hash="[0-9a-f]{8}"', 'data-bundle-hash="__BUNDLE_HASH__"', s)
    return s.encode("utf-8")


def compute_hash():
    h = hashlib.sha256()
    used = []
    for rel in FRAMEWORK_FILES + DATA_FILES:
        raw = read(rel)
        if raw is None:
            continue
        if rel.endswith(".html"):
            raw = normalize_html(raw)
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        h.update(hashlib.sha256(raw).hexdigest().encode("ascii"))
        h.update(b"\n")
        used.append(rel)
    return h.hexdigest()[:8], used


def stamp(raw, value):
    import re
    s = raw.decode("utf-8", "replace")
    n = 0
    for pat, _ in HASH_RE_LIST:
        s, k = re.subn(pat, pat.replace("[0-9a-f]{8}", value), s)
        n += k
    return s.encode("utf-8"), n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只校验不写入")
    args = ap.parse_args()

    value, used = compute_hash()
    print("[framework-hash] 版本哈希 =", value, "| 参与文件", len(used))

    changed = []
    # 1) 四页 HTML 的本地指纹 + 主站关于页展示
    for rel in ["index.html", "lt/index.html", "dx/index.html", "gd/index.html"]:
        raw = read(rel)
        if raw is None:
            continue
        out, n = stamp(raw, value)
        if out == raw:
            continue
        changed.append((rel, n))
        if not args.check:
            with open(os.path.join(ROOT, rel), "wb") as f:
                f.write(out)

    # 2) framework.json（本身不参与哈希计算，避免自引用）
    bundle = {}
    bj = read("site-bundle.json")
    if bj:
        try:
            bundle = json.loads(bj.decode("utf-8"))
        except Exception:
            bundle = {}
    sites = {}
    for key, d in SITE_DIRS.items():
        raw = read(d + "data/latest.json")
        updated = ""
        if raw:
            try:
                updated = json.loads(raw.decode("utf-8")).get("updated", "")
            except Exception:
                pass
        sites[key] = updated
    now = datetime.datetime.now(datetime.timezone.utc)
    # 幂等：只有哈希真正变化才推进 ver/ts，否则沿用旧值（避免每次运行都伪更新）
    ver, ts = now.strftime("%Y%m%dT%H%M%S"), now.strftime("%Y-%m-%d %H:%M:%S")
    old = read("framework.json")
    if old is not None:
        try:
            prev = json.loads(old.decode("utf-8"))
            if prev.get("hash") == value:
                ver, ts = prev.get("ver", ver), prev.get("ts", ts)
        except Exception:
            pass
    fw = {
        "hash": value,
        "ver": ver,
        "ts": ts,
        "sites": sites,
        "bundle": {
            "file": bundle.get("file", "site-bundle.zip"),
            "hash": bundle.get("hash", ""),
            "size": bundle.get("size", 0),
            "files": bundle.get("files", 0),
        },
    }
    payload = (json.dumps(fw, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    old = read("framework.json")
    if old != payload:
        changed.append(("framework.json", 1))
        if not args.check:
            with open(os.path.join(ROOT, "framework.json"), "wb") as f:
                f.write(payload)

    for rel, n in changed:
        print("  %s %s 处%s" % ("[待写入]" if args.check else "[已写入]", rel, n))
    if not changed:
        print("  无变化，哈希与版本号已一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
