#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自动构建流水线里的「历史资产保护」闸门（只读补齐，绝不删除任何东西）。

背景：四个 build 工作流提交数据产物时会整目录替换 <site>/data：
    rm -rf <site>/data && cp -a /tmp/art/data <site>/data && git add -A <site>/data
而 /tmp/art/data 只是流水线自己的产物目录，并不包含「变化历史」的两类长期资产：

  * <site>/data/hist/*.json   历史详情分片（主站 459 个，合计 36MB）
  * <site>/data/hpacks/*      变化历史按天小压缩包 + manifest.json

结果曾出现两类严重事故：
  1) mobile fetch+build 把主站 459 个历史详情分片全部覆写成 {}（历史点开全空）；
  2) unicom fetch 把 lt/data/hpacks/ 整个目录删掉（联通变化历史显示「暂无变更记录」）。

本脚本在 `git add -A` 之前调用，以 FETCH_HEAD（本轮已 fetch 的远端最新 main）
为基线，只做「补齐」：

  * hist 分片：本地缺失、或本地为空对象 {} / [] / 空串 / 不足 3 字节时，
    用远端内容恢复；本地有真实详情的分片一律保留（本轮新抓取的详情不能被覆盖）。
  * hpacks 小包：本地缺失或与远端字节不一致时，用远端内容恢复；
    manifest.json 以远端为准（小包由 history-pack-sync 生成，不由本流水线生成）。
  * 本地多出来的文件一律不删，远端没有的文件一律不动。

用法（CI 中 FETCH_HEAD 已由 git fetch origin main 更新）：
    python3 scripts/protect_history_assets.py --dir data
    python3 scripts/protect_history_assets.py --dir lt/data
"""
import argparse
import json
import os
import subprocess
import sys


def git_bytes(*args):
    return subprocess.check_output(["git"] + list(args), stderr=subprocess.DEVNULL)


def ref_files(ref, prefix):
    try:
        out = git_bytes("ls-tree", "-r", "--name-only", ref, "--", prefix)
    except subprocess.CalledProcessError:
        return []
    return [p for p in out.decode("utf-8", "replace").splitlines() if p.startswith(prefix)]


def ref_content(ref, path):
    try:
        return git_bytes("show", "%s:%s" % (ref, path))
    except subprocess.CalledProcessError:
        return None


def is_empty(raw):
    """空详情分片：{} / [] / 空白 / 极小文件都视为内容已丢失。"""
    if raw is None:
        return True
    if len(raw) < 3:
        return True
    s = raw.decode("utf-8", "replace").strip()
    return s in ("", "{}", "[]", "null")


def full_ok(raw, path):
    """全量详情包 / 灯塔台账是否合法（用于判断是否被整目录替换误删）。"""
    if not raw or len(raw) < 100:
        return False
    try:
        import json
        j = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return False
    if not isinstance(j, dict):
        return False
    if path.endswith("hist_full.json"):
        return (j.get("v") == 20 and isinstance(j.get("det"), dict)
                and isinstance(j.get("cur"), dict))
    return j.get("v") == 21 and isinstance(j.get("sites"), dict)


def write_if_needed(path, raw):
    try:
        cur = open(path, "rb").read() if os.path.isfile(path) else None
    except OSError:
        cur = None
    if cur == raw:
        return 0
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as f:
        f.write(raw)
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="数据目录，如 data / lt/data / dx/data / gd/data")
    ap.add_argument("--ref", default="FETCH_HEAD", help="基线 git ref，默认 FETCH_HEAD")
    args = ap.parse_args()
    d = args.dir.rstrip("/")
    ref = args.ref
    # FETCH_HEAD 不存在时退回 HEAD（本地手工执行也能用）
    try:
        git_bytes("rev-parse", "--verify", ref)
    except subprocess.CalledProcessError:
        ref = "HEAD"

    # 兼容两种写法：--dir data（主站） / --dir lt/data（子站）
    if d == "data":
        hist_prefix, packs_prefix, base = "data/hist/", "data/hpacks/", ""
    else:
        hist_prefix, packs_prefix, base = d + "/hist/", d + "/hpacks/", d[:-4]  # lt/data -> lt/

    restored_hist = restored_packs = checked = 0
    # 1) 历史详情分片：只补空缺
    for p in ref_files(ref, hist_prefix):
        checked += 1
        try:
            cur = open(p, "rb").read() if os.path.isfile(p) else None
        except OSError:
            cur = None
        if not is_empty(cur):
            continue
        raw = ref_content(ref, p)
        if raw is None or is_empty(raw):
            continue
        restored_hist += write_if_needed(p, raw)

    # 2) 变化历史小包：以远端为准确保齐全（不删本地多余文件）
    for p in ref_files(ref, packs_prefix):
        if not (p.endswith(".json.gz") or p.endswith("manifest.json")):
            continue
        checked += 1
        raw = ref_content(ref, p)
        if raw is None:
            continue
        if write_if_needed(p, raw):
            restored_packs += 1

    # 3) 全量详情包与灯塔台账（V21）：整目录替换会删掉 hist_full.json
    #    （2026-12-23 mobile fetch+build 实测删过主站包），以远端基线补齐
    #    缺失/损坏者；本地由 sync_history_full.py 重建的合法包一律保留，
    #    新鲜度交给抓取后同步链与全量包看门狗，这里只保证「不被删」。
    restored_full = 0
    targets = [d + "/hist_full.json"]
    if d == "data":
        targets.append("data/hist_full_status.json")
    for p in targets:
        try:
            cur = open(p, "rb").read() if os.path.isfile(p) else None
        except OSError:
            cur = None
        if full_ok(cur, p):
            continue
        raw = ref_content(ref, p)
        if raw is None or not full_ok(raw, p):
            continue
        restored_full += write_if_needed(p, raw)

    # 4) 四站预计抓取完成时间 JSON：由独立工作流 Fetch ETA 生成，不属于本轮抓取产物。
    #    整目录替换 data 会把它删掉（2026-12-25 实测 mobile fetch+build 删除了
    #    data/fetch_eta.json），这里以远端基线补齐；本地已有合法内容一律保留。
    restored_eta = 0
    if d == "data":
        eta_path = "data/fetch_eta.json"
        raw_cur = None
        try:
            raw_cur = open(eta_path, "rb").read() if os.path.isfile(eta_path) else None
        except OSError:
            raw_cur = None
        eta_ok = False
        if raw_cur:
            try:
                j = json.loads(raw_cur.decode("utf-8", "replace"))
                eta_ok = (isinstance(j, dict) and isinstance(j.get("sites"), dict)
                          and len(j["sites"]) >= 4 and j.get("schema_version", 0) >= 3)
            except Exception:
                eta_ok = False
        if not eta_ok:
            raw = ref_content(ref, eta_path)
            if raw:
                restored_eta += write_if_needed(eta_path, raw)

    print("[hist-asset-guard] %s | 基线 %s | 检查 %d | 恢复详情分片 %d | 恢复小包 %d | 恢复全量包/台账 %d | 恢复 ETA %d"
          % (d, ref, checked, restored_hist, restored_packs, restored_full, restored_eta))

    # 4) 硬闸门：清单必须存在且可解析，否则宁可整轮失败也不提交「历史被删」的数据
    mp = packs_prefix + "manifest.json"
    if not os.path.isfile(mp):
        print("[hist-asset-guard] ::error:: 缺少 %s，中止提交以避免删除历史" % mp)
        return 1
    try:
        import json
        m = json.load(open(mp, encoding="utf-8"))
        if not m.get("days") or not isinstance(m.get("count"), int) or m["count"] <= 0:
            raise ValueError("清单内容异常")
        # 清单里的 file 相对站点根（如 data/hpacks/day-xxx.json.gz）
        missing = [x["file"] for x in m["days"] + m.get("archive", [])
                   if not os.path.isfile(base + x["file"])]
        if missing:
            print("[hist-asset-guard] ::error:: 清单引用的小包缺失 %d 个，已中止：%s"
                  % (len(missing), missing[:5]))
            return 1
    except Exception as e:
        print("[hist-asset-guard] ::error:: 清单校验失败 %s：%s" % (mp, e))
        return 1
    print("[hist-asset-guard] 清单校验通过：%d 条历史 / %d 个近30天包 / %d 个归档包"
          % (m["count"], len(m["days"]), len(m.get("archive", []))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
