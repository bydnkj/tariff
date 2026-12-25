#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全国资费「一省一包」构建器（v13）。

需求与口径
----------
1. 「全国资费」要把全省所有资费全部列入：每轮变化历史更新后，从四站省份
   快照（v3 紧凑格式）与主站全国索引 qindex.json 汇总出每个省适用的**全量**
   业务，按省整理成一个压缩包 <site>/data/ppacks/<prov>.json.gz。
2. 未选省份时各省包同时流式解压入站；选单独省份时只流式解压该省包。
   因此每个省包内必须包含「该省专属业务 + 全部全网/跨省通用业务」，
   quanguo 包存放通用业务全集；前端在「全部省份」模式下按 __f 全局去重。
   任何一条业务都不会被隐藏、截断或按需补拉。
3. 相似文字只压缩一份供调用：每站一套全局共享字典 _dict.json.gz，存放
   字段名 keys 与出现 >= 2 次的长文本 dict；省包内的每行只用整数索引引用
   字典，再用 gzip(level 9, mtime 0) 压缩 NDJSON，包体尽量瘦小。
4. 变化历史中有对应省份的更新时主动重新压缩出新版该省数据：
   读取 <site>/data/history.json 最近若干轮，凡 added/removed/modified/
   cleared/restored 非 0 的板块，本轮强制重压；内容哈希变化或有新台账
   业务并入的省份同样重压，其余省份沿用旧包（不产生无效提交）。
5. --check 做幂等自检：gzip 可解压、行字典引用有效、条数/字节/版本一致、
   通用业务覆盖每个省包、全量唯一业务数吻合。

用法
----
  python3 scripts/build_prov_packs.py                 # 四站全量（首次）/ 增量
  python3 scripts/build_prov_packs.py --all          # 强制四站所有省份重压
  python3 scripts/build_prov_packs.py --site mobile  # 只处理主站
  python3 scripts/build_prov_packs.py --check        # 只自检，不写文件
"""
import argparse
import collections
import gzip
import hashlib
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SITES = [
    {"key": "mobile", "dir": "", "label": "中国移动"},
    {"key": "unicom", "dir": "lt", "label": "中国联通"},
    {"key": "telecom", "dir": "dx", "label": "中国电信"},
    {"key": "gb", "dir": "gd", "label": "中国广电"},
]

PROVINCES = [
    ("beijing", "北京"), ("tianjin", "天津"), ("hebei", "河北"),
    ("shanxi", "山西"), ("neimenggu", "内蒙古"), ("liaoning", "辽宁"),
    ("jilin", "吉林"), ("heilongjiang", "黑龙江"), ("shanghai", "上海"),
    ("jiangsu", "江苏"), ("zhejiang", "浙江"), ("anhui", "安徽"),
    ("fujian", "福建"), ("jiangxi", "江西"), ("shandong", "山东"),
    ("henan", "河南"), ("hubei", "湖北"), ("hunan", "湖南"),
    ("guangdong", "广东"), ("guangxi", "广西"), ("hainan", "海南"),
    ("chongqing", "重庆"), ("sichuan", "四川"), ("guizhou", "贵州"),
    ("yunnan", "云南"), ("xizang", "西藏"), ("shaanxi", "陕西"),
    ("gansu", "甘肃"), ("qinghai", "青海"), ("ningxia", "宁夏"),
    ("xinjiang", "新疆"),
]
PROV_NAME = dict(PROVINCES)
PROV_NAME["quanguo"] = "全国通用"
PACK_KEYS = ["quanguo"] + [p for p, _ in PROVINCES]

# 方案编号两位字母 → 省份（移动/联通/电信/广电内部编码）
CODE_PROV = {
    "BJ": "beijing", "TJ": "tianjin", "HE": "hebei", "SX": "shanxi",
    "NM": "neimenggu", "LN": "liaoning", "JL": "jilin", "HL": "heilongjiang",
    "SH": "shanghai", "JS": "jiangsu", "ZJ": "zhejiang", "AH": "anhui",
    "FJ": "fujian", "JX": "jiangxi", "SD": "shandong", "HA": "henan",
    "HB": "hubei", "HN": "hunan", "GD": "guangdong", "GX": "guangxi",
    "HI": "hainan", "CQ": "chongqing", "SC": "sichuan", "GZ": "guizhou",
    "YN": "yunnan", "XZ": "xizang", "SN": "shaanxi", "GS": "gansu",
    "QH": "qinghai", "NX": "ningxia", "XJ": "xinjiang",
}
NAME_PROV = {n: k for k, n in PROVINCES}
# 城市 → 省份：适用范围里出现城市名时也归入对应省份
CITY_PROV = {
    "长沙": "hunan", "株洲": "hunan", "湘潭": "hunan", "岳阳": "hunan",
    "衡阳": "hunan", "郴州": "hunan", "常德": "hunan", "深圳": "guangdong",
    "广州": "guangdong", "杭州": "zhejiang", "宁波": "zhejiang",
    "南京": "jiangsu", "苏州": "jiangsu", "武汉": "hubei", "成都": "sichuan",
    "西安": "shaanxi", "郑州": "henan", "济南": "shandong", "青岛": "shandong",
    "合肥": "anhui", "福州": "fujian", "厦门": "fujian", "南昌": "jiangxi",
    "昆明": "yunnan", "贵阳": "guizhou", "南宁": "guangxi", "海口": "hainan",
    "兰州": "gansu", "西宁": "qinghai", "银川": "ningxia", "乌鲁木齐": "xinjiang",
    "拉萨": "xizang", "呼和浩特": "neimenggu", "太原": "shanxi",
    "石家庄": "hebei", "哈尔滨": "heilongjiang", "长春": "jilin",
    "沈阳": "liaoning", "大连": "liaoning",
}

CODE_TYPE_CN = {
    "GZ_TC_5G": "5G套餐", "GZ_TC_KD": "宽带", "GZ_TC_4G": "4G套餐",
    "GZ_YXHD_CX": "促销活动", "GZ_JZB_LLB": "流量包", "GZ_JZB_YYB": "语音包",
    "GZ_JZB_DXB": "短信包", "GZ_TSQTTC_5G": "特殊群体套餐", "GZ_TSQTTC_KD": "特殊群体宽带",
}
CODE_TYPE_SEG = {"TC": "套餐", "JZB": "加装包", "YXHD": "营销活动",
                 "TSQTTC": "特殊群体套餐", "KD": "宽带", "LLB": "流量包",
                 "YYB": "语音包", "DXB": "短信包", "CX": "促销", "5G": "5G"}

DICT_MIN_LEN = 3          # 短文本直接存原值更省（字典索引也是几个字节）
DICT_MIN_COUNT = 2        # 只压缩出现 >= 2 次的文本
GZIP_LEVEL = 9
HISTORY_ROUNDS = 6        # 最近 6 轮变化历史（覆盖 12 小时 = 6 个两小时节拍）


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def dec_v3(j):
    """还原页面 __dec 的 v3 紧凑板块：字段名抽成 f、重复值抽成 d。"""
    if not j or j.get("v") != 3 or not isinstance(j.get("f"), list):
        return (j or {}).get("items") or []
    keys, dicts = j["f"], j.get("d") or {}
    obj = j.get("m") == "o"
    out = []
    for row in j.get("items") or []:
        o = {} if obj else {"name": row[0], "fields": {}}
        for i, k in enumerate(keys):
            v = row[i] if obj else row[i + 1]
            if v is None or v == "":
                continue
            if isinstance(v, int) and not isinstance(v, bool) and k in dicts:
                arr = dicts[k]
                if isinstance(arr, list) and 0 <= v < len(arr):
                    v = arr[v]
                elif isinstance(arr, dict) and str(v) in arr:
                    v = arr[str(v)]
            if obj:
                parts, cur = k.split("."), o
                for p in parts[:-1]:
                    if not isinstance(cur.get(p), dict):
                        cur[p] = {}
                    cur = cur[p]
                cur[parts[-1]] = v
            else:
                o["fields"][k] = v
        out.append(o)
    return out


def nz(v):
    if v is None:
        return ""
    s = str(v)
    return "" if s in ("无", "null", "undefined") else s


def code_type_cn(c):
    s = nz(c)
    if not s:
        return ""
    if s in CODE_TYPE_CN:
        return CODE_TYPE_CN[s]
    out = []
    for seg in s.split("_"):
        if seg == "GZ":
            continue
        if seg not in CODE_TYPE_SEG:
            return ""
        out.append(CODE_TYPE_SEG[seg])
    return "".join(out)


def norm_item(raw, site):
    """页面 __normItem 的等价实现：统一成 {name, fields} 全量字段。"""
    if not isinstance(raw, dict):
        return None
    if site == "mobile":
        name = nz(raw.get("name"))
        fields = {k: str(v) for k, v in (raw.get("fields") or {}).items()
                  if v is not None and str(v) != ""}
        return {"name": name, "fields": fields} if name else None
    d = raw.get("detail") or {}
    f = {}

    def setf(k, v):
        s = nz(v)
        if s and s != "0":
            f[k] = s

    fee = nz(d.get("feesStandard")) or nz(raw.get("fee"))
    if fee:
        f["资费标准"] = fee + (nz(d.get("feeUnit")) or "元/月")
    setf("方案编号", d.get("reportNo"))
    setf("资费类型", raw.get("secondLevel") or d.get("secondLevelType")
         or raw.get("firstLevel") or code_type_cn(d.get("codeType")))
    setf("归属", raw.get("firstLevel") or d.get("firstLevelType1")
         or code_type_cn(d.get("codeType")))
    setf("适用范围", d.get("useScope"))
    setf("销售渠道", d.get("saleChnl"))
    setf("上线日期", d.get("onDate"))
    setf("下线日期", d.get("offDate"))
    setf("有效期限", d.get("validPeriod"))
    setf("在网要求", d.get("inNetReq") or d.get("onlinePeriod"))
    setf("退订方式", d.get("unsubscribe"))
    setf("违约责任", d.get("responsibility"))
    du = nz(d.get("dataUnit")) or "GB"
    if nz(d.get("minute")) and nz(d.get("minute")) != "0":
        f["国内通话"] = nz(d.get("minute")) + "分钟"
    if nz(d.get("commonData")) and nz(d.get("commonData")) != "0":
        f["国内通用流量"] = nz(d.get("commonData")) + du
    if nz(d.get("sms")) and nz(d.get("sms")) != "0":
        f["国内短信"] = nz(d.get("sms")) + "条"
    if nz(d.get("orientTraffic")) and nz(d.get("orientTraffic")) != "0":
        f["定向流量"] = nz(d.get("orientTraffic")) + du
    if nz(d.get("broadBand")):
        f["宽带"] = nz(d.get("broadBand"))
    if nz(d.get("iptv")):
        f["移动高清"] = nz(d.get("iptv"))
    setf("超出资费说明", d.get("extraFees"))
    setf("其他服务内容", d.get("serviceContent"))
    setf("其他说明", d.get("otherNotes"))
    name = nz(raw.get("title")) or nz(d.get("name")) or nz(raw.get("name"))
    return {"name": name, "fields": f} if name else None


def q_price(fields):
    m = re.search(r"(\d+(?:\.\d+)?)\s*元", str(fields.get("资费标准") or ""))
    return float(m.group(1)) if m else None


def q_date(fields):
    s = str(fields.get("上线日期") or "")
    m = re.search(r"(\d{4})[年\-/](\d{1,2})[月\-/](\d{1,2})", s)
    if m:
        return "%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3)))
    return s[:10]


def q_stem(code, name):
    base = re.sub(r"[^0-9A-Za-z_-]+", "-", str(code or "").strip()).strip("-")
    return base or hashlib.md5(name.encode("utf-8")).hexdigest()[:12]


def region_provs(fields, code):
    """按适用地区 / 方案编号前缀判断业务适用省份；空集表示全网通用。"""
    out = set()
    area = nz(fields.get("适用地区"))
    if area:
        for name, key in NAME_PROV.items():
            if name in area:
                out.add(key)
        if not out:
            for city, key in CITY_PROV.items():
                if city in area:
                    out.add(key)
    m = re.match(r"^\d{2}([A-Z]{2})", str(code or ""))
    if m and m.group(1) in CODE_PROV:
        out.add(CODE_PROV[m.group(1)])
    return out


def site_paths(site):
    d = site["dir"]
    base = os.path.join(ROOT, d) if d else ROOT
    return {"data": os.path.join(base, "data"),
            "packs": os.path.join(base, "data", "ppacks")}


def collect_items(site):
    """汇总该站全部唯一业务：{stem: {name, fields, provs}}。"""
    p = site_paths(site)
    data = p["data"]
    uniq, seen_code = {}, {}

    def add(name, fields, provs, prio=0):
        name = nz(name)
        if not name:
            return
        fields = {k: str(v) for k, v in (fields or {}).items()
                  if v is not None and str(v) != ""}
        code = nz(fields.get("方案编号"))
        stem = q_stem(code, name)
        key = stem
        if key in uniq:
            old = uniq[key]
            # 信息更全者优先（qindex 携带完整字段，优先级更高）
            if len(fields) > len(old["fields"]) or prio > old["prio"]:
                old["fields"] = fields
                old["name"] = name
                old["prio"] = prio
            old["provs"] |= set(provs)
            return
        uniq[key] = {"name": name, "fields": fields,
                     "provs": set(provs), "prio": prio}

    # 1) 各省快照：全量业务（含该省专属 + 快照里重复出现的全网业务）
    for prov, _ in PROVINCES:
        fp = os.path.join(data, prov + ".json")
        if not os.path.exists(fp):
            continue
        try:
            raw = dec_v3(load(fp))
        except Exception as e:
            print("  [warn] %s 解码失败：%s" % (fp, e))
            continue
        for it in raw:
            n = norm_item(it, site["key"])
            if not n:
                continue
            rp = region_provs(n["fields"], n["fields"].get("方案编号"))
            # 适用地区判定不出省份（JT / 000 / 空）即全网通用：复制到每个省包，
            # 且进入 quanguo 通用包；判定出省份的业务只进入对应省份包。
            add(n["name"], n["fields"], rp)
    # 深圳独立板块并入广东
    for extra, target in (("shenzhen", "guangdong"),):
        fp = os.path.join(data, extra + ".json")
        if os.path.exists(fp):
            try:
                for it in dec_v3(load(fp)):
                    n = norm_item(it, site["key"])
                    if n:
                        add(n["name"], n["fields"], {target})
            except Exception as e:
                print("  [warn] %s 解码失败：%s" % (fp, e))
    # 2) quanguo 板块：全网通用
    fp = os.path.join(data, "quanguo.json")
    if os.path.exists(fp):
        try:
            for it in dec_v3(load(fp)):
                n = norm_item(it, site["key"])
                if n:
                    add(n["name"], n["fields"], set())
        except Exception as e:
            print("  [warn] %s 解码失败：%s" % (fp, e))
    # 3) 主站额外并入全国索引 qindex.json（全网板块 + 各省政企 + 新上线台账）
    if site["key"] == "mobile":
        qp = os.path.join(ROOT, "data", "qindex.json")
        if os.path.exists(qp):
            try:
                q = load(qp)
                for r in q.get("items") or []:
                    fields = r[7] if len(r) > 7 and isinstance(r[7], dict) else {}
                    rp = region_provs(fields, r[1])
                    add(r[0], fields, rp, prio=2)
            except Exception as e:
                print("  [warn] qindex.json 读取失败：%s" % e)
    return uniq


def build_dict(uniq):
    """全局共享字典：字段名只存一份；重复文本只存一份，业务行用整数引用。"""
    keys = []
    kset = set()
    for it in uniq.values():
        for k in it["fields"]:
            if k not in kset:
                kset.add(k)
                keys.append(k)
    cnt = collections.Counter()

    def bump(v):
        if isinstance(v, str) and len(v) >= DICT_MIN_LEN:
            cnt[v] += 1

    for stem, it in uniq.items():
        bump(it["name"])
        bump(stem)
        bump(nz(it["fields"].get("方案编号")))
        bump(nz(it["fields"].get("归属")))
        bump(nz(it["fields"].get("资费类型")))
        bump(q_date(it["fields"]))
        for v in it["fields"].values():
            bump(v)
    # 高频值排前：索引更短，gzip 字典本身也更紧凑
    vals = [v for v, c in cnt.most_common() if c >= DICT_MIN_COUNT]
    didx = {v: i + 1 for i, v in enumerate(vals)}
    body = json.dumps({"keys": keys, "dict": vals}, ensure_ascii=False,
                      separators=(",", ":")).encode("utf-8")
    dv = hashlib.sha1(body).hexdigest()[:8]
    return {"keys": keys, "dict": vals, "didx": didx, "v": dv, "body": body,
            "bytes": len(gzip.compress(body, GZIP_LEVEL, mtime=0))}


def enc(v, d):
    """字典引用（1-based 整数）或原值；空值 null。"""
    if v is None or v == "":
        return None
    s = str(v)
    i = d["didx"].get(s)
    return i if i else s


def encode_row(stem, it, d):
    fields = it["fields"]
    fa = []
    for k in d["keys"]:
        v = fields.get(k)
        fa.append(None if v is None or v == "" else enc(v, d))
    return [enc(it["name"], d), enc(nz(fields.get("方案编号")), d),
            enc(nz(fields.get("归属")), d), enc(nz(fields.get("资费类型")), d),
            q_price(fields), enc(q_date(fields), d), enc(stem, d), fa]


def pack_rows(prov, uniq, d, common):
    """一个省的全量业务：该省专属 + 全部通用；包内按 stem 去重。"""
    out, seen = [], set()

    def put(stem):
        if stem in seen:
            return
        seen.add(stem)
        out.append(encode_row(stem, uniq[stem], d))

    for stem in common:
        put(stem)
    for stem, it in uniq.items():
        if prov in it["provs"]:
            put(stem)
    return out


def write_pack(path, header, rows, d):
    lines = [json.dumps(header, ensure_ascii=False, separators=(",", ":"))]
    lines += [json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows]
    body = ("\n".join(lines) + "\n").encode("utf-8")
    blob = gzip.compress(body, GZIP_LEVEL, mtime=0)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(blob)
    os.replace(tmp, path)
    return blob


def history_provs(site):
    """最近若干轮变化历史里有更新的板块 → 需要主动重压的省份包。"""
    fp = os.path.join(site_paths(site)["data"], "history.json")
    out = set()
    if not os.path.exists(fp):
        return out
    try:
        hist = load(fp) or []
    except Exception:
        return out
    for rec in hist[-HISTORY_ROUNDS:]:
        if not isinstance(rec, dict):
            continue
        for sec, c in rec.items():
            if sec == "ts" or not isinstance(c, dict):
                continue
            if any(c.get(k) for k in ("added", "removed", "modified", "cleared", "restored")):
                if sec in PACK_KEYS:
                    out.add(sec)
                elif sec == "shenzhen":
                    out.add("guangdong")
    return out


def build_site(site, force_all=False, check_only=False):
    p = site_paths(site)
    packs = p["packs"]
    os.makedirs(packs, exist_ok=True)
    uniq = collect_items(site)
    d = build_dict(uniq)
    common = sorted(stem for stem, it in uniq.items() if not it["provs"])
    man_path = os.path.join(packs, "manifest.json")
    old = {}
    if os.path.exists(man_path):
        try:
            old = load(man_path) or {}
        except Exception:
            old = {}
    old_packs = old.get("packs") or {}
    changed_provs = history_provs(site)
    # 通用板块一变，复制到各省包的通用行也随之变化：所有省包一起主动重压
    if "quanguo" in changed_provs:
        changed_provs |= set(PACK_KEYS)
    # 字典版本变化 → 所有包都要按新字典重压
    dict_changed = (old.get("dict") or {}).get("v") != d["v"]
    todo, stats = [], {"repacked": [], "kept": [], "history": sorted(changed_provs)}
    for prov in PACK_KEYS:
        rows = pack_rows(prov, uniq, d, common)
        sig = hashlib.sha1(json.dumps(rows, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()[:8]
        v = sig + "-" + d["v"][:4]
        fp = os.path.join(packs, prov + ".json.gz")
        prev = old_packs.get(prov) or {}
        need = (force_all or dict_changed or not os.path.exists(fp)
                or prev.get("v") != v or prov in changed_provs)
        if need and not check_only:
            header = {"v": v, "dv": d["v"], "prov": prov,
                      "name": PROV_NAME[prov], "n": len(rows)}
            write_pack(fp, header, rows, d)
            stats["repacked"].append(prov)
        else:
            stats["kept"].append(prov)
        todo.append((prov, v, len(rows),
                     os.path.getsize(fp) if os.path.exists(fp) else 0))

    if not check_only:
        dict_path = os.path.join(packs, "_dict.json.gz")
        with open(dict_path + ".tmp", "wb") as f:
            f.write(gzip.compress(d["body"], GZIP_LEVEL, mtime=0))
        os.replace(dict_path + ".tmp", dict_path)
        man = {
            "site": site["key"], "label": site["label"],
            "u": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()),
            "dict": {"v": d["v"], "bytes": d["bytes"], "keys": len(d["keys"]),
                     "values": len(d["dict"])},
            "total": len(uniq), "common": len(common),
            "packs": {prov: {"v": v, "n": n, "bytes": b, "name": PROV_NAME[prov]}
                      for prov, v, n, b in todo},
            "policy": {
                "full_load": "全省所有资费全量入站，不隐藏、不截断、不按需补拉",
                "stream": "未选省份并行流式解压全部省包；选单省只解压该省包",
                "shared_dict": "字段名与重复文本只压缩一份，业务行按索引调用",
                "history_repack": "变化历史中对应省份有更新即主动重压新版",
                "cache": "解压后数据长效缓存于用户本地 IndexedDB",
            },
            "last_repacked": {"u": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()),
                              "provs": stats["repacked"],
                              "reason": ("first/force/all" if force_all or dict_changed or not old
                                         else "history+content-change")},
        }
        tmp = man_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(man, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, man_path)
    return {"site": site["key"], "uniq": len(uniq), "common": len(common),
            "dict": d, "man": old if check_only else load(man_path),
            "stats": stats, "rows": {prov: n for prov, _, n, _ in todo}}


def check_site(site):
    p = site_paths(site)
    packs = p["packs"]
    man_path = os.path.join(packs, "manifest.json")
    errs = []
    if not os.path.exists(man_path):
        return ["%s 缺 manifest.json" % site["key"]]
    man = load(man_path)
    dpath = os.path.join(packs, "_dict.json.gz")
    if not os.path.exists(dpath):
        return ["%s 缺共享字典 _dict.json.gz" % site["key"]]
    try:
        raw = gzip.decompress(open(dpath, "rb").read()).decode("utf-8")
        dic = json.loads(raw)
    except Exception as e:
        return ["%s 字典解压/解析失败：%s" % (site["key"], e)]
    if hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8] != man["dict"]["v"]:
        errs.append("字典版本与 manifest 不符")
    keys, vals = dic["keys"], dic["dict"]
    total_lines, common_union, all_stems = 0, None, set()
    for prov, meta in (man.get("packs") or {}).items():
        fp = os.path.join(packs, prov + ".json.gz")
        if not os.path.exists(fp):
            errs.append("缺省包 %s" % prov)
            continue
        blob = open(fp, "rb").read()
        if len(blob) != meta["bytes"]:
            errs.append("%s 字节数不符（%d vs %d）" % (prov, len(blob), meta["bytes"]))
        try:
            txt = gzip.decompress(blob).decode("utf-8")
        except Exception as e:
            errs.append("%s 解压失败：%s" % (prov, e))
            continue
        lines = [x for x in txt.split("\n") if x.strip()]
        head = json.loads(lines[0])
        if head.get("n") != len(lines) - 1 or head.get("n") != meta["n"]:
            errs.append("%s 行数/条数不符：header=%s 实际=%d meta=%d"
                        % (prov, head.get("n"), len(lines) - 1, meta["n"]))
        if head.get("v") != meta["v"] or head.get("dv") != man["dict"]["v"]:
            errs.append("%s 版本号/字典版本不符" % prov)
        stems = set()
        for line in lines[1:]:
            r = json.loads(line)
            if len(r) != 8 or len(r[7]) != len(keys):
                errs.append("%s 行结构异常（列 %d / 字段 %d）" % (prov, len(r), len(r[7])))
                break
            for col in (0, 1, 2, 3, 5, 6):
                v = r[col]
                if isinstance(v, int) and not (1 <= v <= len(vals)):
                    errs.append("%s 字典引用越界 col%d=%s" % (prov, col, v))
                    break
            for v in r[7]:
                if isinstance(v, int) and not (1 <= v <= len(vals)):
                    errs.append("%s 字段字典引用越界 %s" % (prov, v))
                    break
            stem = vals[r[6] - 1] if isinstance(r[6], int) else r[6]
            if stem in stems:
                errs.append("%s 包内出现重复业务 %s" % (prov, stem))
                break
            stems.add(stem)
            all_stems.add(stem)
            total_lines += 1
        if prov == "quanguo":
            common_union = stems
        else:
            if common_union is not None and not common_union.issubset(stems):
                errs.append("%s 未覆盖全部全网通用业务" % prov)
    if man.get("total") != len(all_stems):
        errs.append("全量唯一业务数不符：manifest=%s 包并集=%d"
                    % (man.get("total"), len(all_stems)))
    if man.get("common") != len(common_union or set()):
        errs.append("通用业务数不符：manifest=%s quanguo 包=%d"
                    % (man.get("common"), len(common_union or set())))
    return errs, {"packs": len(man.get("packs") or {}), "lines": total_lines,
                  "common": len(common_union or set()),
                  "dict_gz": os.path.getsize(dpath),
                  "total_gz": sum(m["bytes"] for m in (man.get("packs") or {}).values())}


def main():
    global ROOT
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--site", default="", help="只处理指定站点 key")
    ap.add_argument("--all", action="store_true", help="强制所有省份重压")
    ap.add_argument("--check", action="store_true", help="只自检，不写文件")
    args = ap.parse_args()
    ROOT = os.path.abspath(args.root)
    sites = [s for s in SITES if not args.site or s["key"] == args.site]
    if not sites:
        print("未知站点 %s" % args.site)
        return 2
    if args.check:
        bad = 0
        for s in sites:
            r = check_site(s)
            if isinstance(r, tuple):
                errs, st = r
            else:
                errs, st = r, {}
            print("[%s] 包 %d / 行 %d / 通用 %d / 字典 %d B / 包体合计 %.2f MB"
                  % (s["key"], st.get("packs", 0), st.get("lines", 0),
                     st.get("common", 0), st.get("dict_gz", 0),
                     st.get("total_gz", 0) / 1048576.0))
            for e in errs:
                print("  [FAIL] " + e)
            bad += len(errs)
        print("自检%s：%d 处异常" % ("通过" if not bad else "未通过", bad))
        return 1 if bad else 0
    for s in sites:
        t = time.time()
        r = build_site(s, force_all=args.all)
        st = r["stats"]
        print("[%s] 唯一业务 %d / 通用 %d / 字典 %d 键 %d 值(%.0f KB) / "
              "本轮重压 %d 省 / 沿用 %d 省 / 历史更新省 %d / %.1fs"
              % (s["key"], r["uniq"], r["common"], len(r["dict"]["keys"]),
                 len(r["dict"]["dict"]), r["dict"]["bytes"] / 1024.0,
                 len(st["repacked"]), len(st["kept"]), len(st["history"]),
                 time.time() - t))
        if st["repacked"]:
            print("  重压省份：" + "、".join(st["repacked"][:12])
                  + ("…" if len(st["repacked"]) > 12 else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
