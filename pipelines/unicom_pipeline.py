# -*- coding: utf-8 -*-
"""联通资费监控管线（可在 GitHub Actions 直接运行，路径全部相对脚本目录）

职责：抓取联通「全网 + 31 省」全量资费 → 与上一版数据 diff → 输出站点数据目录
      （{scope}.json + latest.json + _baseline.json + history.json），供 workflow 推公开仓。
设计：
- index 省份表动态从 indexData 获取，无需本地静态索引文件。
- 上一版数据由 --prev-dir 指定（workflow 中为公开仓 lt/data 的 checkout 副本）；缺省/缺失视为首次，仅建基线、不记变化。
- 数据文件不进私有仓 git（避免仓库膨胀），仅公开仓保留当前版 + history.json 累积。
用法:
  python3 unicom_pipeline.py --prev-dir PATH --out-dir PATH [--scopes hunan,quanguo]
"""
import os
import json, time, os, sys, urllib.request, urllib.parse, urllib.error, http.cookiejar, hashlib, argparse, math, random

from site_compact import pack_obj, unpack_obj
from fetch_progress_reporter import ProgressReporter
from fence import confirm_removed
from national_items import (national_names_from_items,
                            names_in_block_marked_national,
                            route_national_record)
from pipeline_common import (is_sampling_noise, mark_noise, has_real_change,
                             modified_details_for, filter_test_items, slim_change, diff_items, stable_business_key,
                             is_off_expired, MISS_ROUNDS, prev_lookup, modified_snapshots, split_history,
                             field_diff_items, item_fields, apply_field_change_dedup)

PROG_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_API = "https://m.client.10010.com/servicequerybusiness/queryTariffNew/"
HDRS = {
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 MicroMessenger/8.0.47",
    "Referer": "https://img.client.10010.com/zifeizhuanquwt/index.html",
    "Accept": "application/json, text/plain, */*",
}
_cj = http.cookiejar.CookieJar()
_op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_cj))

NAME = {
    "quanguo": "全网(全国)",
    "beijing": "北京", "tianjin": "天津", "hebei": "河北", "shanxi": "山西", "neimenggu": "内蒙古",
    "liaoning": "辽宁", "jilin": "吉林", "heilongjiang": "黑龙江", "shanghai": "上海", "jiangsu": "江苏",
    "zhejiang": "浙江", "anhui": "安徽", "fujian": "福建", "jiangxi": "江西", "shandong": "山东",
    "henan": "河南", "hubei": "湖北", "hunan": "湖南", "guangdong": "广东", "guangxi": "广西",
    "hainan": "海南", "chongqing": "重庆", "sichuan": "四川", "guizhou": "贵州", "yunnan": "云南",
    "xizang": "西藏", "shaanxi": "陕西", "gansu": "甘肃", "qinghai": "青海", "ningxia": "宁夏", "xinjiang": "新疆",
}
CN2CODE = {
    "北京": "beijing", "天津": "tianjin", "河北": "hebei", "山西": "shanxi", "内蒙古": "neimenggu",
    "辽宁": "liaoning", "吉林": "jilin", "黑龙江": "heilongjiang", "上海": "shanghai", "江苏": "jiangsu",
    "浙江": "zhejiang", "安徽": "anhui", "福建": "fujian", "江西": "jiangxi", "山东": "shandong",
    "河南": "henan", "湖北": "hubei", "湖南": "hunan", "广东": "guangdong", "广西": "guangxi",
    "海南": "hainan", "重庆": "chongqing", "四川": "sichuan", "贵州": "guizhou", "云南": "yunnan",
    "西藏": "xizang", "陕西": "shaanxi", "甘肃": "gansu", "青海": "qinghai", "宁夏": "ningxia", "新疆": "xinjiang",
}
FIRST_LEVELS = ["套餐", "加装包", "营销活动", "标准资费", "港澳台/国际资费", "停售套餐"]

# history.json 体积上限（字节）。超过则对存量历史做压缩自愈，
# 防止前端一次性全量下载几十 MB 导致页面在移动端打不开。
HIST_MAX_BYTES = int(os.getenv("UNICOM_HIST_MAX_BYTES") or str(3 * 1024 * 1024))
# 整轮抓取的硬预算（秒）。必须小于 workflow 的 110 分钟 timeout，
# 否则一个慢板块会把整轮拖到被取消，什么都提交不了。到点后保留未完成板块的旧数据。
TOTAL_BUDGET = float(os.getenv("UNICOM_TOTAL_BUDGET") or "5100")
# 繁重大任务的小段并行度：每批 N 个板块并发，批间顺序推进。
# 1 = 退回顺序抓取（源站限流严重时可临时降级）。
SCOPE_WORKERS = max(1, min(8, int(os.getenv("UNICOM_SCOPE_WORKERS") or "3")))


def rotate_scopes(scopes, last_partial):
    """把上轮未完成的板块提到本轮前面；quanguo 恒首位，其余相对顺序不变。"""
    scopes = list(dict.fromkeys(scopes or []))
    front = [s for s in (last_partial or []) if s in scopes and s != "quanguo"]
    if not front:
        return scopes
    head = ["quanguo"] if "quanguo" in scopes else []
    return head + front + [s for s in scopes if s not in head and s not in front]


def chunk_scopes(scopes, workers):
    """把板块列表拆成每批 workers 个的小段（繁重大任务并行化）。"""
    scopes = list(scopes or [])
    w = max(1, int(workers))
    return [scopes[i:i + w] for i in range(0, len(scopes), w)]


def collect_batch(results, cur_data, partial_scopes, budget_skipped):
    """把一个小段并行批次的结果汇总到主线程容器（无竞态），返回状态计数。"""
    n = {"ok": 0, "partial": 0, "budget": 0}
    for sc, status, items in results:
        if status == "ok":
            cur_data[sc] = items
        elif status == "partial":
            partial_scopes.add(sc)
        else:
            budget_skipped.add(sc)
        n[status] = n.get(status, 0) + 1
    return n


def reject_partial(partial_scopes, budget_skipped, max_failed=None):
    """仅「真·采集失败」计入整轮拒绝门槛；预算到点的降级跳过不算失败。

    此前两类混在一起计数，导致预算耗尽时门禁把整轮全部否决：已完成板块不提交、
    累积池缓存不保存，下轮又从旧池重来，形成停更死循环。
    """
    if max_failed is None:
        max_failed = int(os.getenv("MAX_FAILED_SCOPES", "3") or 3)
    return len(partial_scopes) > max_failed

# 精确目录模式版本。旧版用 TariffMenuDataRetrieval 单分类随机抽样，
# 只能拿到全量目录的一个子集，且会混入其它资费属性；升级后首次运行
# 只重建基线，不把“补齐长期缺失的存量业务”误报成新增。
CATALOG_VERSION = 3
# 首次精确目录迁移时，只把最近 N 天内上线的条目计为新增；
# 更早的缺口视为旧管线漏采，避免一次刷出上千条假新增。
CATALOG_MIGRATION_NEW_DAYS = int(os.getenv("UNICOM_CATALOG_NEW_DAYS") or "30")
# 精确目录单次请求间隔（秒）。同一省份分类串行，避免触发上游风控。
CATALOG_INTERVAL = float(os.getenv("UNICOM_CATALOG_INTERVAL") or "0.35")

# ── indexData 必经端点的韧性 ──
# 2026-12-22 10:01~10:10（北京）上游 indexData 对 Actions runner 整体 read
# timeout，10 个联通分省任务在 5 次重试耗尽后 traceback 失败。以下为一层降级：
# 静态省份表/分类枚举直接从线上真实 indexData 响应提取（31 省 + 22 分类），
# 只在接口连续超时且无本轮缓存时启用，保证「必经索引端点」抽风不拖垮整轮。
FALLBACK_INDEX = {
    "provinceList": [
        {"provName": "北京", "provCode": "011", "cityCode": "110"},
        {"provName": "天津", "provCode": "013", "cityCode": "130"},
        {"provName": "河北", "provCode": "018", "cityCode": "180"},
        {"provName": "山西", "provCode": "019", "cityCode": "190"},
        {"provName": "内蒙古", "provCode": "010", "cityCode": "101"},
        {"provName": "辽宁", "provCode": "091", "cityCode": "910"},
        {"provName": "吉林", "provCode": "090", "cityCode": "901"},
        {"provName": "黑龙江", "provCode": "097", "cityCode": "971"},
        {"provName": "上海", "provCode": "031", "cityCode": "310"},
        {"provName": "江苏", "provCode": "034", "cityCode": "330"},
        {"provName": "浙江", "provCode": "036", "cityCode": "360"},
        {"provName": "安徽", "provCode": "030", "cityCode": "300"},
        {"provName": "福建", "provCode": "038", "cityCode": "380"},
        {"provName": "江西", "provCode": "075", "cityCode": "740"},
        {"provName": "山东", "provCode": "017", "cityCode": "150"},
        {"provName": "河南", "provCode": "076", "cityCode": "760"},
        {"provName": "湖北", "provCode": "071", "cityCode": "710"},
        {"provName": "湖南", "provCode": "074", "cityCode": "741"},
        {"provName": "广东", "provCode": "051", "cityCode": "510"},
        {"provName": "广西", "provCode": "059", "cityCode": "588"},
        {"provName": "海南", "provCode": "050", "cityCode": "501"},
        {"provName": "重庆", "provCode": "083", "cityCode": "831"},
        {"provName": "四川", "provCode": "081", "cityCode": "810"},
        {"provName": "贵州", "provCode": "085", "cityCode": "785"},
        {"provName": "云南", "provCode": "086", "cityCode": "730"},
        {"provName": "西藏", "provCode": "079", "cityCode": "790"},
        {"provName": "陕西", "provCode": "084", "cityCode": "840"},
        {"provName": "甘肃", "provCode": "087", "cityCode": "870"},
        {"provName": "青海", "provCode": "070", "cityCode": "700"},
        {"provName": "宁夏", "provCode": "088", "cityCode": "880"},
        {"provName": "新疆", "provCode": "089", "cityCode": "890"}
    ],
    "levelList": [
        {"firstLevel": "1", "firstLevelName": "套餐", "secondLevels": [
            {"secondLevel": "1001", "secondLevelName": "移网"},
            {"secondLevel": "1002", "secondLevelName": "宽带"},
            {"secondLevel": "1003", "secondLevelName": "固话"},
            {"secondLevel": "1004", "secondLevelName": "融合"}
        ]},
        {"firstLevel": "2", "firstLevelName": "加装包", "secondLevels": [
            {"secondLevel": "2001", "secondLevelName": "流量包"},
            {"secondLevel": "2002", "secondLevelName": "短信包"},
            {"secondLevel": "2003", "secondLevelName": "语音包"},
            {"secondLevel": "2004", "secondLevelName": "权益包"},
            {"secondLevel": "2005", "secondLevelName": "新业务"},
            {"secondLevel": "2006", "secondLevelName": "其他"}
        ]},
        {"firstLevel": "3", "firstLevelName": "营销活动", "secondLevels": [
            {"secondLevel": "3001", "secondLevelName": "促销"},
            {"secondLevel": "3002", "secondLevelName": "合约"}
        ]},
        {"firstLevel": "4", "firstLevelName": "港澳台/国际资费", "secondLevels": [
            {"secondLevel": "4001", "secondLevelName": "国际/港澳台加装包"},
            {"secondLevel": "4002", "secondLevelName": "国际/港澳台移网套餐"},
            {"secondLevel": "4003", "secondLevelName": "国际/港澳台融合套餐"},
            {"secondLevel": "4004", "secondLevelName": "国际/港澳台标准资费"}
        ]},
        {"firstLevel": "5", "firstLevelName": "标准资费", "secondLevels": [
            {"secondLevel": "5001", "secondLevelName": "标准资费"}
        ]},
        {"firstLevel": "99", "firstLevelName": "停售套餐", "secondLevels": [
            {"secondLevel": "1", "secondLevelName": "套餐"},
            {"secondLevel": "2", "secondLevelName": "加装包"},
            {"secondLevel": "3", "secondLevelName": "营销活动"},
            {"secondLevel": "4", "secondLevelName": "港澳台/国际资费"},
            {"secondLevel": "5", "secondLevelName": "标准资费"}
        ]}
    ],
}

INDEX_CACHE = "_index.json"           # 本轮成功响应缓存（out_dir 内，不入库、不上传）
INDEX_DEGRADED = False                # 本轮是否处于索引降级
INDEX_RETRIES = max(3, int(os.getenv("UNICOM_INDEX_RETRIES") or "8"))
NETWORK_FAILURES = []                 # 本轮采集阶段遇到的外部网络异常（线程安全 append）


def is_network_error(e):
    """区分「上游/网络抖动」与「代码/数据缺陷」：前者可干净降级，后者必须报错。"""
    if isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError, OSError)):
        return True
    t = str(e).lower()
    return any(k in t for k in ("timed out", "timeout", "connection reset",
                                "connection refused", "remote end closed",
                                "temporarily unavailable", "ssl", "eof"))


def valid_index(d):
    """索引结构校验：31 省 + 至少 20 个分类，防止用残缺响应覆盖数据。"""
    try:
        x = d.get("data") or d
        provs = x.get("provinceList") or []
        cats = sum(len(l.get("secondLevels") or []) for l in (x.get("levelList") or []))
        return len(provs) >= 31 and cats >= 20
    except Exception:
        return False


def mark_degraded(reason):
    """写工作流可读的降级标记：本轮无可信产物，禁止打包上传旧数据。"""
    try:
        with open("/tmp/prov_degraded", "w", encoding="utf-8") as f:
            f.write(reason)
    except Exception:
        pass
    print("::warning::[降级] %s" % reason)


def load_index(out_dir):
    """取 indexData；失败时依次退到本轮缓存 → 内置静态兜底，并标记降级。

    只允许「上游整体不可用」这一种降级，且降级后若大面积采集失败会走
    干净退出（保留线上数据、不写回仓库），绝不把旧数据伪装成本轮新产物。
    """
    global INDEX_DEGRADED
    try:
        d = api("indexData", retries=INDEX_RETRIES)
        if not valid_index(d):
            raise ValueError("indexData 结构不完整")
        try:
            save(os.path.join(out_dir, INDEX_CACHE), d)
        except Exception:
            pass
        return d
    except Exception as e:
        why = err_text(e)
        cache = os.path.join(out_dir, INDEX_CACHE)
        if os.path.isfile(cache):
            try:
                d = load(cache)
                if valid_index(d):
                    INDEX_DEGRADED = True
                    print("::warning::联通 indexData 不可达(%s)，沿用本轮缓存索引继续抓取" % why)
                    return d
            except Exception:
                pass
        INDEX_DEGRADED = True
        print("::warning::联通 indexData 不可达(%s)，启用内置省份/分类兜底"
              "（31 省 / 22 分类）；本轮若大面积采集失败将保留线上数据、不写回仓库" % why)
        return {"data": FALLBACK_INDEX}


def _get(path, q=""):
    url = BASE_API + path + ("?" + q if q else "")
    req = urllib.request.Request(url, headers=HDRS)
    with _op.open(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def err_text(e, limit=60):
    """异常描述安全转字符串：URLError.reason 可能是 ConnectionResetError 等
    异常对象，直接切片会抛 "'ConnectionResetError' object is not subscriptable"，
    把真实网络错误伪装成 TypeError 并让重试日志中断。"""
    try:
        return str(getattr(e, "reason", None) or e)[:limit]
    except Exception:
        return "unknown error"


def api(path, q="", retries=None):
    if retries is None:
        retries = max(1, int(os.getenv("UNICOM_API_RETRIES") or "5"))
    for a in range(retries):
        try:
            return _get(path, q)
        except Exception as e:
            if a == retries - 1:
                raise
            # 抖动退避：129 路任务若同步重试会形成请求风暴，反而把上游打限流。
            wait = min(12.0, 1.5 * (a + 1)) + random.uniform(0, 2.0)
            # 重试属预期容错，不再以「失败」措辞刷屏；仅末尾汇总时给出告警。
            print("[retry] %s 第 %d 次请求异常(%s)，%.1fs 后重试，剩余 %d 次" % (
                path, a + 1, err_text(e), wait, retries - a - 1), flush=True)
            time.sleep(wait)


def _post(path, data, retries=5):
    """POST 表单接口（联通 threeLevelName / operateData 使用）。"""
    body = urllib.parse.urlencode(data).encode("utf-8")
    headers = dict(HDRS)
    headers["Content-Type"] = "application/x-www-form-urlencoded"
    headers["Origin"] = "https://img.client.10010.com"
    headers["X-Requested-With"] = "com.android.browser"
    for a in range(retries):
        try:
            req = urllib.request.Request(BASE_API + path, data=body, headers=headers, method="POST")
            with _op.open(req, timeout=45) as r:
                d = json.loads(r.read().decode("utf-8"))
            if not isinstance(d, dict) or not d.get("code"):
                raise ValueError("empty response")
            return d
        except Exception as e:
            if a == retries - 1:
                raise
            wait = min(12.0, 1.5 * (a + 1)) + random.uniform(0, 2.0)
            print("[retry] POST %s 第 %d 次请求异常(%s)，%.1fs 后重试，剩余 %d 次" % (
                path, a + 1, err_text(e), wait, retries - a - 1), flush=True)
            time.sleep(wait)


def build_jobs(d):
    """动态获取省份表：quanguo + 31 省 (provCode, cityCode, attr)。"""
    jobs = {"quanguo": ("", "", 1)}
    for p in (d.get("data") or {}).get("provinceList") or []:
        code = CN2CODE.get(p.get("provName"))
        if code and code not in jobs:
            jobs[code] = (p["provCode"], p["cityCode"], 2)
    return jobs


def build_categories(d):
    """按 indexData.levelList 生成全部 22 个 first/second 分类组合。

    这是联通官网资费目录的完整枚举：4 个套餐、6 个加装包、2 个营销活动、
    4 个港澳台/国际、1 个标准资费、5 个停售套餐。旧管线只请求
    1/1001，接口返回的是随机子集，因此永远只能看到一小部分省份数据。
    """
    cats = []
    for level in (d.get("data") or {}).get("levelList") or []:
        fl = str(level.get("firstLevel") or "")
        fln = str(level.get("firstLevelName") or "")
        for sl in level.get("secondLevels") or []:
            slc = str(sl.get("secondLevel") or "")
            sln = str(sl.get("secondLevelName") or "")
            if fl and slc:
                cats.append({"first": fl, "second": slc,
                             "first_name": fln, "second_name": sln})
    return cats


def fetch_exact_pool(province_id, city_id, attr, categories, partial=None, deadline=None):
    """按完整目录枚举抓取菜单 ID（threeLevelName），不做随机分页。

    返回 {id: {id,title,first,second,first_name,second_name}}。
    22 个分类各请求一次，接口会返回该分类下的完整 dataList（可超过 500 条），
    再交给 operateData 批量取详情。相比旧 TariffMenuDataRetrieval 的随机
    500 条分页，这样得到的才是该省份/资费的完整全集。
    """
    seen = {}
    if not categories:
        if isinstance(partial, dict):
            partial["failed"] = True
        return seen
    for idx, cat in enumerate(categories):
        if deadline and time.time() > deadline:
            if isinstance(partial, dict):
                partial["budget"] = True
            print("    ⏱ 达到整轮预算，停止分类抓取（已处理 %d/%d）" % (idx, len(categories)))
            return seen
        payload = {
            "provinceId": province_id, "cityId": city_id,
            "tariffAttributes": int(attr) if str(attr) in ("1", "2") else 1,
            "firstLevel": cat["first"], "secondLevel": cat["second"],
        }
        try:
            d = _post("threeLevelName", payload)
            code = str(d.get("code") or "")
            msg = str(d.get("msg") or "")
            if code == "0001" and msg == "当前目录下暂无资费信息":
                lst = []
            elif code == "0000":
                lst = ((d.get("data") or {}).get("dataList") or [])
            else:
                raise RuntimeError("code=%s msg=%s" % (code, msg[:80]))
        except Exception as e:
            print("    ✗ 分类 %s/%s 抓取失败: %s" % (cat.get("first_name"), cat.get("second_name"), str(e)[:120]))
            # 分类请求异常在此被吞掉并标记 partial；必须把「上游网络故障」
            # 记录下来，否则单板块任务无法区分外部抖动与代码缺陷。
            if is_network_error(e):
                NETWORK_FAILURES.append(str(cat.get("second_name") or ""))
            if isinstance(partial, dict):
                partial["failed"] = True
            return seen
        for x in lst:
            mid = x.get("id")
            if not mid:
                continue
            if mid not in seen:
                seen[mid] = {
                    "id": mid, "title": x.get("name", ""),
                    "first": cat["first"], "second": cat["second"],
                    "first_name": cat.get("first_name", ""),
                    "second_name": cat.get("second_name", ""),
                }
        print("    分类 %s/%s: %d 条，累计 %d" % (
            cat.get("first_name"), cat.get("second_name"), len(lst), len(seen)))
        if idx < len(categories) - 1:
            time.sleep(max(0.05, CATALOG_INTERVAL))
    return seen


def fetch_pool(province_id, city_id, attr, pages=20, passes=12, min_rounds=60, empty_stop=30,
               page_size=500, stale_stop=60, time_budget=300, partial=None, deadline=None):
    """采集板块套餐池：接口为随机子集轮换(非严格分页，pageSize 硬限 500)。

    策略：循环多轮遍历 pageNum(1..pages) 反复采样，按 id 去重累积，
    直到「已跑 >=min_rounds 轮 且 连续 empty_stop 轮无新增」才收敛终止，避免
    旧逻辑单轮增量<5 就提前退出导致的只采到 500 条随机子集、基线不全的问题。

    ★ 分页失效检测（已修正误判）：
      部分板块（实测 quanguo 全网、beijing 北京）的 total 恒等于 page_size，
      说明服务端忽略了 pageNum，每轮都回同一批随机子集 —— 再跑多少轮都不会增加。
      旧逻辑会一直空转到 passes 上限，且子集随机轮换会让上轮的条目"消失"，
      被下游 diff 误判成"下架"（这正是联通变化异常的主要来源）。
      处理：连续 stale_stop 轮返回完全相同的条目集合时判定分页失效并提前终止，
      交由下游护栏兜底（不产生伪下架）。

      ★★ 2026-09-12 修复：原判据额外要求 "累计条数为 page_size 整倍数"，
      导致湖南等 7 个恰好抓到 1000(=500×2) 条的省份被误杀。
      该条件与"分页失效"无因果关系，已移除；stale_stop 20 → 60 提高误判门槛。
    """
    seen = {}
    empty_run = 0
    rounds = 0
    stale_run = 0
    prev_sig = None
    t_start = time.time()
    for _ in range(passes):
        for pn in range(1, pages + 1):
            if deadline and time.time() > deadline:
                if isinstance(partial, dict):
                    partial["budget"] = True
                print("    ⏱ 达到整轮预算，终止该板块（已跑 %d 轮，cum=%d）" % (rounds, len(seen)))
                return seen
            rounds += 1
            q = ("provinceId=%s&cityId=%s&tariffAttributes=%s&firstLevel=1&secondLevel=%s"
                 "&name=&startFee=0&endFee=999999&pageNum=%d&pageSize=%d") % (
                province_id, city_id, attr, "1001", pn, page_size)
            try:
                d = api("TariffMenuDataRetrieval", q)
            except Exception as e:
                print("    round %d 失败: %s" % (rounds, err_text(e, 120)))
                # 中途失败：只采到部分数据。此前直接 return seen，下游照常 diff，
                # 基线 1000 条 → 本轮 300 条会被记成「下架 700」。
                # 这里回传标记，由调用方决定跳过（不落盘、不 diff）。
                if isinstance(partial, dict):
                    partial["failed"] = True
                return seen
            lst = (d.get("data") or {}).get("tariffList") or []
            before = len(seen)
            for x in lst:
                seen[x["id"]] = {
                    "id": x["id"], "title": x.get("title", ""), "fee": x.get("fee", ""),
                    "firstLevel": x.get("firstLevel", ""), "secondLevel": x.get("secondLevel", ""),
                }
            added = len(seen) - before

            # 接口的 total 在多数省份是真实总量：达到总量就没必要继续盲采。
            # 注意 quanguo/北京等板块 total 可能恒等于 pageSize，此时不采用该信号。
            try:
                total_hint = int((d.get("data") or {}).get("total") or 0)
            except Exception:
                total_hint = 0
            if total_hint > page_size and len(seen) >= total_hint:
                print("    达到接口总量 %d 条，停止该板块采集" % total_hint)
                return seen

            # 保留完整分页遍历：接口的 pageNum 在部分省份会随机返回子集，
            # 不能因为连续空页就提前结束本轮，否则会把省份数据截断在 500 条左右。
            # 收敛仍由 empty_run / stale_run / 时间预算控制。

            # 本轮返回条目的指纹（判断是否与上一轮完全相同 = 服务端无视 pageNum）
            sig = hash(tuple(sorted(str(x.get("id")) for x in lst)))
            if prev_sig is not None and sig == prev_sig and lst:
                stale_run += 1
            else:
                stale_run = 0
            prev_sig = sig

            if added > 0 or pn in (1, pages) or rounds % 6 == 0:
                print("    round %d page %d: ret %d cum %d (+%d)" % (rounds, pn, len(lst), len(seen), added))

            # 分页失效：连续多轮返回完全相同的条目集合（服务端忽略 pageNum）
            #
            # ★ 修复：去掉了 "len(seen) % page_size == 0" 这个条件。
            #   原判据把"恰好抓到 500/1000/1500/2000 条"误当成"分页失效"，
            #   导致湖南/广东/广西/海南/河南/湖北/四川 7 省一律卡在 1000 条；
            #   而贵州(2036)、云南(2000)、山东(1159) 因非整倍数侥幸跑满。
            #   ——"是 500 整倍数"与"分页失效"毫无因果关系，属巧合被当成规律。
            #   真正的信号只有 stale_run（连续多轮返回完全相同集合）。
            if stale_run >= stale_stop:
                print("    ⚠ 分页失效：连续 %d 轮返回完全相同条目(cum=%d)，"
                      "服务端忽略 pageNum，提前终止" % (stale_run, len(seen)))
                return seen

            if added == 0:
                empty_run += 1
                if rounds >= min_rounds and empty_run >= empty_stop:
                    print("    收敛: 已跑 %d 轮且连续 %d 轮无新增，终止" % (rounds, empty_stop))
                    return seen
            else:
                empty_run = 0

            # 时间预算兜底：单板块超时即止，避免整轮 job 跑飞
            if time_budget and (time.time() - t_start) > time_budget:
                print("    ⏱ 达到时间预算 %.0fs（已跑 %d 轮，cum=%d），终止该板块"
                      % (time_budget, rounds, len(seen)))
                return seen
            time.sleep(0.25)
    return seen


def _fmt_date(s):
    """多种官方日期格式 → YYYY-MM-DD（不支持则原样截断）"""
    if not s:
        return ""
    t = str(s).strip()
    if len(t) >= 10 and t[4] == "-":
        return t[:10]
    if len(t) >= 8 and t[:8].isdigit():
        return "%s-%s-%s" % (t[:4], t[4:6], t[6:8])
    return t[:10]


def _extract(dl, item):
    return {
        "name": dl.get("name", item.get("name", "")),
        "reportNo": dl.get("reportNo", ""),
        "codeType": dl.get("codeType", ""),
        "feesStandard": dl.get("feesStandard", ""),
        "feeUnit": dl.get("feeUnit", ""),
        "minute": dl.get("minute", ""),
        "commonData": dl.get("commonData", ""),
        "dataUnit": dl.get("dataUnit", ""),
        "sms": dl.get("sms", ""),
        "orientTraffic": dl.get("orientTraffic", ""),
        "iptv": dl.get("iptv", ""),
        "broadBand": dl.get("broadBand", ""),
        "extraFees": dl.get("otherFees", ""),
        "serviceContent": dl.get("serviceContent", ""),
        "useScope": dl.get("useScope", ""),
        "validPeriod": dl.get("validPeriod", ""),
        "onlinePeriod": dl.get("onlinePeriod", ""),
        "saleChnl": dl.get("saleChnl", ""),
        "onDate": _fmt_date(dl.get("startDate")),
        "offDate": _fmt_date(dl.get("endDate")),
        "unsubscribe": dl.get("unsubscribe", ""),
        "responsibility": dl.get("contractDuty", ""),
        "otherNotes": dl.get("otherDesc", ""),
        "firstLevelType": item.get("firstLevelType", ""),
        "secondLevelType": item.get("secondLevelType", ""),
    }


def fetch_detail(ids, batch=100, partial=None, deadline=None, province_id="", city_id=""):
    out = {}
    for i in range(0, len(ids), batch):
        if deadline and time.time() > deadline:
            if isinstance(partial, dict):
                partial["budget"] = True
            print("    ⏱ 达到整轮预算，停止抓明细（已抓 %d/%d）" % (i, len(ids)))
            return out
        chunk = ids[i:i + batch]
        try:
            d = _post("operateData/" + "_".join(chunk), {
                "provinceId": province_id, "cityId": city_id,
                "page": 1, "size": 10000,
            })
        except Exception:
            # 批次失败逐个重试，避免一个坏 ID 毁掉 100 条明细
            for cid in chunk:
                if deadline and time.time() > deadline:
                    if isinstance(partial, dict):
                        partial["budget"] = True
                    return out
                try:
                    d2 = _post("operateData/" + cid, {
                        "provinceId": province_id, "cityId": city_id,
                        "page": 1, "size": 10000,
                    })
                    data = d2.get("data") or {}
                    dlist = data.get("dataList") or (data.get("detailList") if isinstance(data.get("detailList"), list) else [])
                    for item in dlist:
                        if isinstance(item, dict):
                            dl = (item.get("detailsList") or [{}])[0] or {}
                            out[cid] = _extract(dl, item)
                except Exception:
                    pass
                time.sleep(0.15)
            continue
        data = d.get("data") or {}
        dlist = data.get("dataList") or (data.get("detailList") if isinstance(data.get("detailList"), list) else [])
        for idx, item in enumerate(dlist):
            if not isinstance(item, dict):
                continue
            dl = (item.get("detailsList") or [{}])[0] or {}
            key = chunk[idx] if idx < len(chunk) else (item.get("id") or item.get("reportNo") or item.get("name"))
            out[key] = _extract(dl, item)
        time.sleep(0.15)
    return out


def build_scope(scope, province_id, city_id, attr, deadline=None, categories=None):
    _partial = {}
    if categories:
        # 联通的 tariffAttributes 有两套目录：1=各省通用/全国，2=本省专属。
        # 旧管线只按 build_jobs 给的单个 attr 抓，云南只拿到 1435 条，
        # 而联通官方 44 个目录（22 分类 × 2 属性）合计约 7784 条。
        # 两套都抓并按 id 去重，才能把「各省通用」里新增的业务补回来。
        attrs = [1, 2] if str(attr) in ("1", "2") else [attr]
        pool = {}
        for a in attrs:
            got = fetch_exact_pool(province_id, city_id, a, categories,
                                   partial=_partial, deadline=deadline)
            for k, v in got.items():
                pool.setdefault(k, v)
            print("  scope %s attr=%s 累计唯一 %d 条" % (scope, a, len(pool)))
            if _partial.get("budget") or _partial.get("failed"):
                break
    else:
        pool = fetch_pool(province_id, city_id, attr, partial=_partial, deadline=deadline)
    ids = list(pool.keys())
    print("  scope %s 列表共 %d 条，抓明细..." % (scope, len(ids)))
    detail = fetch_detail(ids, partial=_partial, deadline=deadline,
                          province_id=province_id, city_id=city_id)
    print("  明细 %d 条" % len(detail))
    for k, it in pool.items():
        it["detail"] = detail.get(k, {})
        if it["detail"]:
            it["fee"] = it["detail"].get("feesStandard", "") or it.get("fee", "")
            # threeLevelName 只给 id/name，分类名从目录带下来；
            # 详情 codeType 更权威（如“标准资费”“停售套餐”）。
            it["firstLevel"] = it["detail"].get("codeType") or it.get("first_name", "")
            it["secondLevel"] = it.get("second_name", "") or it.get("secondLevel", "")
        else:
            it["firstLevel"] = it.get("first_name", "")
            it["secondLevel"] = it.get("second_name", "")
        for _k in ("first", "second", "first_name", "second_name"):
            it.pop(_k, None)
    items = list(pool.values())
    # 剔除官方混入的测试/作废业务：留着会被 diff 判成真实上下架并推送
    items = filter_test_items(items)
    items = [x for x in items if not _is_wide_content_addon(x)]
    items = _dedupe_report_items(items)
    return {"scope": scope, "items": items,
            "partial": bool(_partial.get("failed") or _partial.get("budget"))}


# 参考站把「宽视界大屏端」的第三方 CP 内容包（游戏激活、短剧、K歌、
# 儿歌绘本等）排除在省级资费清单外；这些不是通信资费，且同一名称会在
# 31 省重复出现，保留会让云南从 7784 条虚增到 7831 条。可用环境变量关闭。
_CP_ADDON_WORDS = (
    "七果短剧", "通通舞蹈", "梨园行", "雷石K歌", "全民K歌", "QQ音乐", "qq音乐",
    "身材有道", "萌宝绘本", "小鸡模拟器", "云游戏", "飞刀我贼6", "特工队出击",
    "雪球大冒险", "羊羊大作战", "魔力消除", "挪车大师", "王者枪手", "双枪王者",
    "极速战机", "粉碎病毒", "徕吧对战", "HIFI音乐", "多瑞儿歌", "百灵K歌", "fiture",
)


def _is_wide_content_addon(it):
    if os.getenv("UNICOM_EXCLUDE_CP", "0") == "0":
        return False
    d = it.get("detail") if isinstance(it.get("detail"), dict) else {}
    if str(d.get("codeType") or it.get("firstLevel") or "") != "加装包":
        return False
    if "宽视界" not in str(d.get("saleChnl") or ""):
        return False
    title = str(it.get("title") or it.get("name") or "")
    return any(w in title for w in _CP_ADDON_WORDS)


def _dedupe_report_items(items):
    """按联通官方方案编号 reportNo 去重。

    同一个资费会在多个 first/second 分类和 attr=1/2 两套目录里重复返回，
    接口给的是不同 hash id；若直接计数，云南会从 7784 条虚增到 9471 条，
    diff 也会把同一业务当成多条新增/下架。参考站正是以 reportNo 作为
    唯一业务 ID（cucc_yn_26JT...），这里按同一口径收敛。
    """
    seen = {}
    for it in items:
        d = it.get("detail") if isinstance(it.get("detail"), dict) else {}
        rno = str(d.get("reportNo") or it.get("reportNo") or "").strip()
        key = ("rno:" + rno) if rno else ("id:" + str(it.get("id") or ""))
        if not key or key == "id:":
            continue
        old = seen.get(key)
        if old is None:
            it["reportNo"] = rno
            if rno:
                # 参考站用方案编号做业务主键；同一全国产品在 31 省重复出现时，
                # 必须共享同一个 ID，否则 prov_total 会把 31 份重复计数。
                it["source_id"] = it.get("id")
                it["id"] = "cucc_" + rno
            seen[key] = it
            continue
        # 同一方案编号若一条是宽视界大屏、一条是普通渠道，保留普通渠道。
        old_d = old.get("detail") if isinstance(old.get("detail"), dict) else {}
        old_wide = "宽视界" in str(old_d.get("saleChnl") or "") or "宽视界" in str(old_d.get("useScope") or "")
        new_wide = "宽视界" in str(d.get("saleChnl") or "") or "宽视界" in str(d.get("useScope") or "")
        if old_wide and not new_wide:
            it["reportNo"] = rno
            if rno:
                it["source_id"] = it.get("id")
                it["id"] = "cucc_" + rno
            seen[key] = it
    return list(seen.values())


def digest_item(it):
    return json.dumps([it.get("id"), it.get("title"), it.get("fee"), it.get("firstLevel")], ensure_ascii=False)


def digest_stable(it):
    """跨板块业务身份；与公共 Diff 使用同一套键，价格变化不会造成身份变化。"""
    return stable_business_key(it)


def _brief(it):
    """历史页弹窗展示用的配置快照。

    此前只固定取 13 个字段且 serviceContent 截断 200 字，弹窗"只有几行字"
    看不懂。现改为保存 detail 全量字段（长文本放宽到 600 字），
    前端 briefTable 会按 PLAN_LABELS 翻译并跳过空值/内部字段。
    """
    d = it.get("detail") or {}
    out = {"title": it.get("title", ""), "fee": it.get("fee", ""),
           "firstLevel": it.get("firstLevel", ""), "secondLevel": it.get("secondLevel", "")}
    for k, v in d.items():
        if k in ("timestamp", "responseContent", "data"):
            continue
        if isinstance(v, str) and len(v) > 600:
            v = v[:600] + "…"
        out[k] = v
    return out

def _title_key(it):
    return it.get("title", "") or it.get("name", "")


def field_snapshot(it):
    """把一条资费条目转为可读字段快照（新增/下架详情弹窗用，对齐移动站 added/removed_details 结构）"""
    d = it.get("detail") or {}
    snap = {}
    for k in ("title", "fee", "firstLevel", "secondLevel"):
        v = it.get(k, "")
        v = "" if v is None else v
        if v != "":
            snap[k] = v
    for k in ("feesStandard", "feeUnit", "minute", "commonData", "dataUnit", "orientTraffic",
              "validPeriod", "saleChnl", "serviceContent", "codeType", "reportNo", "extraFees",
              "useScope", "broadBand", "sms", "onlinePeriod",
              "onDate", "offDate"):   # 上下线日期：前端据此识别采样轮换造成的伪新增/伪下架
        v = d.get(k, "")
        v = "" if v is None else v
        if v != "" and v != "0":
            snap[k] = v
    return snap


def field_snapshot_all(it):
    """「字段修改」弹窗用：全字段快照（顶层 + detail 全部业务字段）。

    与 field_snapshot 的固定白名单不同，这里用 item_fields 展平所有字段，
    确保任何字段的内容改动都能在「修改前 / 修改后」里看到 —— 用户明确要求
    任何套餐或业务内容变动都要触发「字段修改」并完整加入变化历史。
    """
    out = {}
    for k, v in (item_fields(it) or {}).items():
        if v in (None, ""):
            continue
        if isinstance(v, str) and len(v) > 600:
            v = v[:600] + "…"
        out[k] = v
    return out


def _item_date(it, key):
    d = it.get("detail") or {}
    v = d.get(key) or it.get(key) or ""
    return str(v)[:10]


def filter_sampling_fakes(added, removed, now, grace_days=30, trust_removed=False):
    """剔除接口随机采样造成的伪新增 / 伪下架。

    联通接口 pageSize 有限，服务端每轮返回的是全量里的随机子集，于是：
      · 上轮没采到、这轮采到 → 被记成"新增"，但这些业务 onDate 往往是几年前
      · 这轮没采到         → 被记成"下架"，但其 offDate 还在未来（根本没下架）
    判据（用上下线日期识破，不依赖采样运气）：
      · 伪新增：onDate 早于本轮 grace_days 天以上 → 实为往期已上线、本轮补录
      · 伪下架：offDate 晚于本轮                 → 仍在架，只是本轮没采到
    """
    import datetime as _dt
    now_d = str(now)[:10]
    try:
        cut = (_dt.date(*map(int, now_d.split("-"))) - _dt.timedelta(days=grace_days)).isoformat()
    except Exception:
        cut = now_d
    real_a, real_r, fa, fr = [], [], 0, 0
    for x in added or []:
        on = _item_date(x, "onDate")
        if len(on) == 10 and on[:4].isdigit() and on < cut:
            fa += 1
        else:
            real_a.append(x)
    for x in removed or []:
        if trust_removed:
            # 已由下线日期到期或单省围栏完整复查确认，不能再按日期当伪下架丢掉。
            real_r.append(x)
            continue
        off = _item_date(x, "offDate")
        has_off = len(off) == 10 and off[:4].isdigit()
        # 无下线日期、或下线日期在未来：不能证明已下架，按伪下架保留在池内
        if not has_off or off > now_d:
            fr += 1
        else:
            real_r.append(x)
    return real_a, real_r, {"fake_added": fa, "fake_removed": fr}


def diff_scope(prev, cur):
    r = diff_items(prev.get("items") or [], cur.get("items") or [], detail_limit=60)
    added, removed, modified = r["added_items"], r["removed_items"], r["modified_items"]
    # 注：原 shifted 分支（total_n>0 and raw_n/total_n>0.5 and not added and not removed...）
    # 是永不可达的死代码 —— raw_added=len(added)，故 not added/removed 成立时 raw_n 必为 0，
    # 0>0.5 恒假。ID 漂移检测实际从未生效，已移除；真正防漂移由 stable_business_key 兜底。
    mb, ma = modified_snapshots(prev_lookup(prev.get("items") or []), modified)
    return {"added": len(added), "removed": len(removed), "modified": len(modified),
            "added_names": [x.get("title", "") for x in added][:20],
            "removed_names": [x.get("title", "") for x in removed][:20],
            "modified_names": [x.get("title", "") for x in modified][:20],
            "modified_details": r["modified_details"],
            "modified_before": mb, "modified_after": ma,
            "added_details": {(x.get("title","") or x.get("name","")): field_snapshot(x) for x in added},
            "removed_details": {(x.get("title","") or x.get("name","")): field_snapshot(x) for x in removed},
            "added_list": [_brief(x) for x in added[:24]],
            "removed_list": [_brief(x) for x in removed[:24]],
            "modified_list": [_brief(x) for x in modified[:24]]}


def load(path):
    with open(path, encoding="utf-8") as f:
        return unpack_obj(json.load(f))


def save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(pack_obj(obj), f, ensure_ascii=False, separators=(",", ":"))


# ═══════════════ 累积池（采样噪声根治）═══════════════
# 联通接口 pageSize 硬限 500，服务端按随机子集轮换返回，单轮永远采不全。
# 若直接把「上一轮采到的」当完整基线做 diff，于是：
#   · 上轮采得少、本轮采得多 → 差额全记成「新增」
#   · 上轮采到、本轮没采到   → 全记成「下架」
# 实测：全网真实约 1000 条，history 却累计「新增 6148 条」（虚高 6 倍）；
# 且相隔 12 分钟的两轮输出完全相同的新增数 —— 同一批存量业务
# 因基线反复被残缺数据污染而被重复计入新增。
#
# 根治办法是维护「累积池」：所有见过的业务按稳定指纹去重留存，
# 只有「从未见过」才算新增；下架唯一依据是业务自带下线日期已到期，
# 不再因「连续多轮没采到」判下架。
# 展示数据（{板块}.json）改由池构建，页面数字单调收敛、不再忽大忽小。
#
# ★ 不要用「噪声判据 + 归零」替代本方案：仿真显示真实新增5/下架3 与
#   采样噪声 251 条混合时，变化率 50% 超过阈值会把真实变化一并吞掉（漏报）。
#   累积池能区分「从未见过」与「本轮没采到」，阈值判据不能。
POOL_FILE = "_pool.json"
# 连续多少轮没再采到才认定真下架。
# 固定阈值行不通：误判率 = (1-采样率)^阈值，采样越稀薄越需要多等几轮。
#   · 采样 40% 时阈值 4 就有 13% 概率误判（实测每轮假下架 52 条）
#   · 采样 10% 时阈值 4 误判率高达 66%
# 故改为按本轮采样率自适应：误判概率压到 1% 以下所需的轮数。
MISS_CONFIRM_FIXED = os.getenv("UNICOM_MISS_CONFIRM")
# 预热期阈值：池未收敛前不记变化。
# 联通接口 pageSize 硬限 500，单轮只返回随机子集，冷启动那一轮只能采到一小部分。
# 第二轮采到「池里没有的」会全部算成新增 —— 实测湖南冷启动 383 条 → 第二轮 1229 条，
# 凭空多出「新增 846」，其实都是早就在售的老业务，只是第一轮没被采到。
# 因此池需要多轮补齐；在增长收敛前，added/removed 一律不记为变化。
# 统计口径：用命中率估采样率 p，推算「本轮本该补齐几条」，超出部分才算真新增。
# 单靠「增长率」不够 —— 池按指数逼近全集，增长率永远 >0（实测收敛后仍有 1~5%），
# 按增长率设阈值会在池仅 88% 时就误判收敛，继续报 59/22/25 这类假新增。
WARMUP_FILL = float(os.getenv("UNICOM_WARMUP_FILL") or "0.90")  # 池完整度达此比例才算收敛
FILL_MARGIN = float(os.getenv("UNICOM_FILL_MARGIN") or "1.5")   # 补齐量容差倍数
TOTAL_EMA = float(os.getenv("UNICOM_TOTAL_EMA") or "0.7")       # 全集估计平滑系数

# ★ 收敛判定（彻底修复「永远无变化」）：不能只看完整度，必须看池是否已停止增长。
#   池按几何级数逼近全集，完整度永远 <100%、增长率永远 >0；
#   只有「连续多轮几乎不再有新条目进来」才说明残余未采到的业务已耗尽，
#   此后"新见到"即为真新增。
# 0.003 实测过严：随机采样偶尔捞到一批老业务，单轮增长就冲到 0.4%~5%，
#   连续计数被反复清零，plateau 永远攒不够，只能等 FORCE_ROUNDS 兜底。
#   放宽到 1%：湖南（池 1412 / 全集估 1418，仅差 6 条）单轮最多涨 0.42%，
#   可稳定达标；而广东/全网仍以 5%/轮增长，自然被挡在门外继续建池，
#   不会提前收敛去报假新增 —— 正好实现「谁满了谁先报」。
PLATEAU_GROW = float(os.getenv("UNICOM_PLATEAU_GROW") or "0.01")      # 单轮增长率阈值
PLATEAU_NEED = int(os.getenv("UNICOM_PLATEAU_NEED") or "3")         # 需连续几轮
MIN_CONVERGE_ROUNDS = int(os.getenv("UNICOM_MIN_ROUNDS") or "4")
FORCE_ROUNDS = int(os.getenv("UNICOM_FORCE_ROUNDS") or "10")        # 兜底：绝不无限沉默

MISS_CONFIRM_MIN = int(os.getenv("UNICOM_MISS_CONFIRM_MIN") or "6")
MISS_CONFIRM_MAX = int(os.getenv("UNICOM_MISS_CONFIRM_MAX") or "40")
# 可接受的误判概率（把存量业务误判成已下架）。
# ★ 2026-09-14 加严 0.01 → 0.0001：
#   采样率 65% 时，容忍 1% 误判只需连续 5 轮未采到，但 0.35^5≈0.5%，
#   2000 条里就有约 10 条被误删；下一轮重新采到又被当成"新增"报出来，
#   形成「假下架 → 假新增」循环（实测每轮凭空多出 5~12 条）。
#   按 0.0001 反推需连续约 9 轮未采到，误判降到 0.2 条以下，循环消除。
MISS_FP_TARGET = float(os.getenv("UNICOM_MISS_FP") or "0.0001")
# 阈值平滑系数（越大越迟钝：0.8 表示新采样率只占 20% 权重）
NEED_EMA = float(os.getenv("UNICOM_NEED_EMA") or "0.8")
# 池体积上限（条），超限时按 miss 从大到小淘汰，防止无限膨胀
POOL_MAX = int(os.getenv("UNICOM_POOL_MAX") or "40000")

# ── 防误报：陈年停售清理 + 单轮批量消失限流 ──────────────────────────
# 2026-09-26 事故复盘：接口把公示列表里的陈年停售套餐一次性清出，
# 单轮刷出「下架 374 条」。抽样核查全部样本：firstLevel 100% 为「停售套餐」、
# offDate 100% 早于当天（最早 2022-12-31）。这些业务早已不在售，
# 从列表里被清走不构成任何资费变化，必须与真下架剥离。
SWEEP_LEVELS = set(
    x.strip() for x in (os.getenv("UNICOM_SWEEP_LEVELS") or "停售套餐").split(",") if x.strip())
CLEAR_SWEEP = os.getenv("UNICOM_CLEAR_SWEEP", "1") != "0"
# offDate 距今超过这么多天才算「陈年」（避免把刚到期几天的真下架一起吞掉）
SWEEP_GRACE_DAYS = int(os.getenv("UNICOM_SWEEP_GRACE") or "7")
# 单轮最多释放多少条下架。接口口径大改（整类目下线 / 分页失效）时，
# 池内成百上千条会同时跨过 miss 阈值；一次全放就会刷出几百条假下架。
# 限流后：真下架只是分批报出（每轮 BULK_CAP_ABS 条），
# 假下架下轮重新采到即静默复活，不会污染历史。
BULK_TRIGGER_ABS = int(os.getenv("UNICOM_BULK_ABS") or "30")
BULK_TRIGGER_FRAC = float(os.getenv("UNICOM_BULK_FRAC") or "0.05")
BULK_CAP_ABS = int(os.getenv("UNICOM_BULK_CAP") or "20")
BULK_CAP_FRAC = float(os.getenv("UNICOM_BULK_CAP_FRAC") or "0.02")
# 隔离区：被判下架的条目先放这里观察 GRAVE_ROUNDS 轮再彻底丢弃。
# 目的是切断「假下架 → 假新增」回环：接口随机采样导致某条没采到被判下架，
# 下一轮采到又被当成全新业务报出，历史里凭空多出几十条。
GRAVE_ROUNDS = int(os.getenv("UNICOM_GRAVE_ROUNDS") or "3")
GRAVE_MAX = int(os.getenv("UNICOM_GRAVE_MAX") or "5000")


def is_sweep_item(it, now=None):
    """判定「陈年停售清理」——不是业务下架，不产生监控价值。

    命中任一条件即视为清理：
      · 源站 firstLevel 已标「停售套餐」等停售类目
      · offDate 已过期超过 SWEEP_GRACE_DAYS 天（宽限几天，
        避免把「昨天刚到期、今天被撤」的真下架一起吞掉）
    """
    import datetime as _dt
    fl = str((it or {}).get("firstLevel") or "").strip()
    if fl and fl in SWEEP_LEVELS:
        return True
    off = _item_date(it, "offDate")
    if len(off) == 10 and off[:4].isdigit():
        today = str(now)[:10] if now else time.strftime("%Y-%m-%d")
        try:
            d0 = _dt.date(*map(int, off.split("-")))
            d1 = _dt.date(*map(int, today.split("-")))
        except Exception:
            return False
        if (d1 - d0).days > SWEEP_GRACE_DAYS:
            return True
    return False


def guard_bulk_removal(cands, pool_n, need, recs):
    """单轮批量消失限流。cands 为 [(fp, rec)]，返回 (释放列表, 留池条数)。"""
    if not cands:
        return [], 0
    trig = max(BULK_TRIGGER_ABS, int(BULK_TRIGGER_FRAC * max(1, pool_n)))
    cap = max(BULK_CAP_ABS, int(BULK_CAP_FRAC * max(1, pool_n)))
    if len(cands) <= trig:
        return cands, 0
    keep = cands[cap:]
    out = cands[:cap]
    for fp, rec in keep:
        # 冻结在阈值上：下轮仍未采到立即释放，重新采到则静默复活
        rec["miss"] = need
    print("    [批量防护] %d 条同时跨过下架阈值（连续 %d 轮未采到），"
          "超出口径变化容差 → 本轮仅释放 %d 条，其余 %d 条留池继续观察"
          % (len(cands), need, len(out), len(keep)))
    return out, len(keep)


def _miss_need(hit_n, pool_n):
    """按本轮真实采样率推算「确认下架」所需的连续未出现轮数。

    某业务本轮没被采到的概率 = 1 - p（p 为采样率），连续 k 轮都采不到
    才判下架，误判概率就是 (1-p)^k。反解出让误判低于 MISS_FP_TARGET 的 k：
        k = ln(target) / ln(1 - p)

    ★ 采样率必须按「命中池内已见业务的条数 / 池内总条数」来算，
      不能用「本轮总条数 / 池内条数」：池尚未收敛时本轮条数可能反而
      大于池内已有量（会算出 p>1），导致阈值被压到最小、误判下架激增。
    """
    if MISS_CONFIRM_FIXED:
        return max(1, int(MISS_CONFIRM_FIXED))
    if pool_n <= 0 or hit_n <= 0:
        return MISS_CONFIRM_MIN
    p = min(0.95, max(0.01, float(hit_n) / float(pool_n)))
    try:
        k = math.log(MISS_FP_TARGET) / math.log(1.0 - p)
    except Exception:
        return MISS_CONFIRM_MIN
    return max(MISS_CONFIRM_MIN, min(MISS_CONFIRM_MAX, int(k) + 1))


def _seed_pool_from_data(datadir, scopes):
    """用现有板块展示数据重建累积池基线。

    Actions 缓存可能被淘汰（7 天窗口/容量上限），池一旦丢失，整轮抓到的是
    残缺集合，会触发「缩水 40%」保护而永久停更。展示用的 {板块}.json 就是上
    一轮池的产物，用它反推基线即可无缝续上。
    """
    pool = {}
    for sc in (scopes or []):
        p = os.path.join(datadir, sc + ".json")
        if not os.path.exists(p):
            continue
        try:
            d = load(p)
        except Exception:
            continue
        recs = {}
        for it in (d.get("items") or []):
            k = digest_stable(it)
            if k and k not in recs:
                recs[k] = {"item": it, "miss": 0}
        if recs:
            pool[sc] = recs
    return pool


def load_pool(datadir, scopes=None):
    """读取累积池。返回 (pool, meta)，meta 存每个板块的平滑阈值等状态。"""
    fp = os.path.join(datadir, POOL_FILE)
    # 首次运行时池文件不存在，直接 open 会抛 FileNotFoundError 并把整轮干掉
    if not os.path.exists(fp):
        seeded = _seed_pool_from_data(datadir, scopes)
        if seeded:
            print("  [池] _pool.json 缺失，已用现有板块数据重建基线：%d 个板块 / %d 条"
                  % (len(seeded), sum(len(v) for v in seeded.values())))
        return seeded, {}
    try:
        d = load(fp)
    except Exception:
        return {}, {}
    if not isinstance(d, dict):
        return {}, {}
    return (d.get("pool") or {}), (d.get("meta") or {})


def save_pool(datadir, pool, meta=None):
    # 淘汰：miss 越大越优先清理（最久没见过的先走）
    for sc in list(pool.keys()):
        recs = pool[sc]
        if not isinstance(recs, dict) or len(recs) <= POOL_MAX:
            continue
        over = len(recs) - POOL_MAX
        for fp, _ in sorted(recs.items(),
                            key=lambda kv: -(kv[1].get("miss") or 0))[:over]:
            recs.pop(fp, None)
    save(os.path.join(datadir, POOL_FILE), {"pool": pool, "meta": meta or {}})


def pool_update(scope, cur_items, pool, meta=None, now=None, fence_fetch=None):
    """用本轮采集结果更新累积池。

    返回 (added_items, removed_items, is_coldstart, is_warmup)
      added       —— 首次见到的业务（真新增候选）
      removed     —— 下线日期已到期的业务（唯一下架判据；未采到但未到期留池）
      is_coldstart—— 本板块首次建池，本轮只建基线、不记任何变化
      is_warmup   —— 池仍在补齐（增长率未收敛），本轮同样不记变化
    """
    if meta is None:
        meta = {}
    if scope not in pool:
        # 冷启动：本轮条目全部入池，不产生任何变化记录
        pool[scope] = {}
        for x in cur_items:
            pool[scope][digest_stable(x)] = {"item": x, "miss": 0}
        return [], [], True, True, 0

    recs = pool[scope]
    pool_n_before = len(recs)      # 更新前池内量，用于估算采样率
    grave = ((meta.get(scope) or {}).get("grave") or {})
    revived = 0
    cur_fps = set()
    added = []
    for x in cur_items:
        fp = digest_stable(x)
        cur_fps.add(fp)
        rec = recs.get(fp)
        if rec is None:
            if fp in grave:
                # 上轮才被判下架、这轮又采到了 —— 说明是采样误判，静默复活
                grave.pop(fp, None)
                recs[fp] = {"item": x, "miss": 0}
                revived += 1
                continue
            recs[fp] = {"item": x, "miss": 0}
            added.append(x)
        else:
            rec["item"] = x      # 用最新快照刷新（fee 等字段可能更新）
            rec["miss"] = 0
    if revived:
        print("    [假下架回滚] %d 条上轮被判下架的条目本轮重新采到 → "
              "静默复活，不计为新增" % revived)

    removed = []
    # 命中已见业务的条数 = 本轮总条数 - 首次见到的条数
    hit_n = len(cur_items) - len(added)
    need_raw = _miss_need(hit_n, pool_n_before)
    # 阈值平滑：need 逐轮抖动会让已累积 miss 的业务突然集体达标被删
    # （实测每轮假下架 60+）。用 EMA 抹平，只让阈值缓慢跟随采样率变化。
    prev_need = (meta.get(scope) or {}).get("need")
    need = int(round(NEED_EMA * (prev_need if prev_need else need_raw)
                     + (1 - NEED_EMA) * need_raw))
    need = max(MISS_CONFIRM_MIN, min(MISS_CONFIRM_MAX, need))

    # 预热期判定：单轮采样只看到随机子集，池补齐期间「首次见到」≠ 真新增。
    #   p         = 命中已见条数 / 池内条数        （采样率）
    #   est_total = 本轮总条数 / p                （全集规模估计）
    #   expected  = (est_total - 池内) * p        （本轮"本该"补齐几条）
    m0 = meta.get(scope) or {}
    rounds = int(m0.get("rounds") or 0) + 1
    p = (float(hit_n) / float(pool_n_before)) if pool_n_before else 0.0
    est_raw = (float(len(cur_items)) / p) if p > 0 else 0.0
    prev_est = float(m0.get("est_total") or 0)
    est_total = (TOTAL_EMA * prev_est + (1 - TOTAL_EMA) * est_raw) if prev_est else est_raw
    expected_fill = max(0.0, est_total - pool_n_before) * p if p > 0 else 0.0
    fill_ratio = (float(pool_n_before) / est_total) if est_total > 0 else 0.0
    grow = (float(len(added)) / float(pool_n_before)) if pool_n_before else 1.0

    # 收敛判定：连续 PLATEAU_NEED 轮增长率 <= PLATEAU_GROW，视为池已补齐。
    plateau = int(m0.get("plateau") or 0)
    plateau = plateau + 1 if grow <= PLATEAU_GROW else 0
    plateau_ok = (plateau >= PLATEAU_NEED) and (rounds >= MIN_CONVERGE_ROUNDS)
    forced = rounds >= FORCE_ROUNDS
    converged = bool(m0.get("converged")) or plateau_ok or forced
    warmup = not converged
    # 只有「真平台收敛」（连续多轮零增长，池确实不涨了）才认为噪声归零。
    # ★ 强制收敛（FORCE_ROUNDS 兜底）时池仍在涨，若也把噪声归零，
    #   每轮新见到的几十条会全部当成新增报出来 —— 正是要避免的假新增。
    #   因此强制收敛仍走统计扣减，靠 FILL_MARGIN 保留超出预期部分的真变化。
    if plateau_ok or bool(m0.get("converged")) and (m0.get("plateau") or 0) >= PLATEAU_NEED:
        expected_fill = 0.0
        true_plateau = True
    else:
        true_plateau = False

    # ── 下架判定：单省围栏复查，确认后才生效 ──
    # 下线日期已到期：直接确认；未到期但本轮没采到：只复查本省一次/两次。
    removed = []
    cleared = 0
    missing = []
    for fp, rec in list(recs.items()):
        if fp in cur_fps:
            continue
        it = rec.get("item") or {}
        if is_off_expired(it):
            removed.append(it)
            recs.pop(fp, None)
            grave[fp] = {"item": it, "miss": 0}
        else:
            missing.append((fp, rec))

    if missing:
        if fence_fetch is None:
            print("    [下架围栏] 无复查回调，%d 条缺失全部保留观察" % len(missing))
        else:
            confirmed, kept, stats = confirm_removed(
                [r.get("item") or {} for _fp, r in missing],
                fence_fetch, label=scope)
            if stats.get("aborted"):
                confirmed, kept = [], [r.get("item") or {} for _fp, r in missing]
            conf_fps = {digest_stable(x) for x in confirmed}
            for fp, rec in missing:
                if fp in conf_fps:
                    it = rec.get("item") or {}
                    removed.append(it)
                    recs.pop(fp, None)
                    grave[fp] = {"item": it, "miss": 0}

    # ③ 隔离区老化：连续 GRAVE_ROUNDS 轮确实没再采到，才彻底丢弃
    for fp in list(grave.keys()):
        if fp in cur_fps:
            continue
        g = grave[fp]
        g["miss"] = int(g.get("miss") or 0) + 1
        if g["miss"] >= GRAVE_ROUNDS:
            grave.pop(fp, None)
    if len(grave) > GRAVE_MAX:
        for fp, _ in sorted(grave.items(),
                            key=lambda kv: -(kv[1].get("miss") or 0))[:len(grave) - GRAVE_MAX]:
            grave.pop(fp, None)

    meta[scope] = {"need": need, "pool": len(recs), "rounds": rounds,
                   "grow": round(grow, 4), "est_total": round(est_total, 1),
                   "fill": round(fill_ratio, 3), "plateau": plateau,
                   "converged": converged, "grave": grave,
                   "revived": revived, "cleared": cleared}
    if warmup:
        print("    [预热 %d 轮] 池内 %d / 全集约 %d（完整度 %.0f%%）；"
              "本轮新见 %d 条、增长 %.2f%%，其中约 %d 条属建池补齐 → 不计入资费变化"
              % (rounds, pool_n_before, int(est_total), 100.0 * fill_ratio,
                 len(added), 100.0 * grow, int(expected_fill)))
        return [], removed, False, True, cleared
    # 已收敛：仍可能有零星补齐，只报显著超出补齐预期的部分
    excess = int(len(added) - expected_fill * FILL_MARGIN)
    if excess <= 0:
        if len(added):
            print("    [已收敛] 本轮新见 %d 条，未超出补齐预期 %d 条 → 不报"
                  % (len(added), int(expected_fill * FILL_MARGIN)))
        return [], removed, False, False, cleared
    if excess < len(added):
        print("    [已收敛] 本轮新见 %d 条，扣除补齐预期 %d 条，按 %d 条计"
              % (len(added), int(expected_fill * FILL_MARGIN), excess))
        added = added[:excess]
    if (not warmup) and len(added) and true_plateau:
        print("    [已收敛·池已补齐] 本轮新见 %d 条，全部计为新增" % len(added))
    if need != MISS_CONFIRM_MIN:
        print("    [命中 %d / 池内 %d] 采样率约 %.0f%%，下架确认需连续 %d 轮未采到"
              % (hit_n, pool_n_before,
                 100.0 * hit_n / pool_n_before if pool_n_before else 0, need))
    return added, removed, False, False, cleared


def pool_items(pool, scope):
    """池内全部在售业务的展示条目（供 {板块}.json 与 latest 使用）。"""
    recs = pool.get(scope) or {}
    return [r.get("item") for r in recs.values() if r.get("item")]


def _norm_title(s):
    return "".join(str(s or "").split())


def _recent_on_date(item, days):
    """判断条目上线日期是否在最近 days 天内（用于迁移期识别真新增）。"""
    import datetime as _dt
    d = item.get("detail") if isinstance(item.get("detail"), dict) else {}
    raw = str(d.get("onDate") or item.get("onDate") or "")[:10]
    if len(raw) != 10 or not raw[:4].isdigit():
        return False
    try:
        day = _dt.date(*map(int, raw.split("-")))
        return (_dt.date.today() - day).days <= days
    except Exception:
        return False


def exact_scope_update(scope, cur_items, pool, prev_items=None, migrate=False):
    """完整目录模式的精确差分。

    旧实现维护“随机采样累积池”，需要 warmup、miss 阈值和隔离区；
    改成完整目录后一轮就是全集，不需要猜测“没采到”是噪声还是下架。
    首次迁移只把最近 30 天内上线的缺口计为新增，避免把长期漏采的存量
    一次性刷成新增；之后严格按全集差分为新增/下架。
    """
    # 新旧两侧必须用同一套业务 ID 规则。此前 cur_map 用 reportNo(id)、
    # old_map 用 digest_stable(字段指纹)，两套键完全不相交，导致每轮把
    # 整个目录判成「全部新增 + 全部下架」，历史里反复刷同一个版本。
    def biz_key(x):
        if not isinstance(x, dict):
            return digest_stable(x)
        return str(x.get("id") or "") or digest_stable(x)

    cur_map = {}
    for x in cur_items:
        # 联通已在 build_scope 里按 reportNo 收敛为唯一业务 ID；
        # 这里必须优先用该 ID，不能再退回 title+分类的稳定键，
        # 否则同名不同方案编号的 253 条真实业务会被合并掉。
        k = biz_key(x)
        if k and k not in cur_map:
            cur_map[k] = x
    old_items = prev_items if migrate and prev_items is not None else pool_items(pool, scope)
    old_map = {}
    old_titles = set()
    for x in old_items or []:
        k = biz_key(x)
        if k and k not in old_map:
            old_map[k] = x
        old_titles.add(_norm_title(x.get("title") or x.get("name")) if isinstance(x, dict) else "")
    if migrate:
        added = []
        for k, x in cur_map.items():
            if k in old_map:
                continue
            # 旧数据可能有同名但分类/字段不同的记录，按标题再兜一层，
            # 避免同一业务因 firstLevel 从空值补全而被误报为新增。
            if _norm_title(x.get("title") or x.get("name")) in old_titles:
                continue
            # 没有上一版数据时只建基线，不能把整库当新增。
            if prev_items is not None and _recent_on_date(x, CATALOG_MIGRATION_NEW_DAYS):
                added.append(x)
        removed = []
    else:
        added = [x for k, x in cur_map.items() if k not in old_map]
        removed = [x for k, x in old_map.items() if k not in cur_map]
    # ★ 字段修改判定（2026-12-20 修复）：完整目录精确差分此前只算
    #   added/removed，history 里把 modified 硬编码成 0，联通站「变化历史」
    #   因此完全没有黄色的字段修改类型。同一业务 ID 两轮都存在时逐字段
    #   比对，任何套餐/业务内容改动都产出一条 modified 记录。
    modified_pairs = []
    if not migrate:
        for k, x in cur_map.items():
            o = old_map.get(k)
            if o is None:
                continue
            diffs = field_diff_items(o, x)
            if diffs:
                modified_pairs.append((o, x, diffs))
    pool[scope] = {k: {"item": x, "miss": 0} for k, x in cur_map.items()}
    return added, removed, modified_pairs, bool(migrate)


def _flush_pool(pool, datadir, now):
    """把累积池内容写成展示文件 {板块}.json。

    展示数据取自池内「在售」条目（miss < 确认阈值的都已留存），
    因此页面条数只会随发现新业务单调增长，不会因某轮采样少而骤降。
    """
    n = 0
    for sc in pool.keys():
        items = pool_items(pool, sc)
        save(os.path.join(datadir, sc + ".json"),
             {"scope": sc, "items": items, "timestamp": now})
        n += 1
    print("  [池] 已写出 %d 个板块展示数据" % n)


# 注：原 update_baseline() / _baseline.json 已移除。
# 它全仓只写不读（前端、workflow、其它脚本均未读取），每轮却要对
# 32 板块 × 上千条做 md5 + titles 排序，是纯死数据、白耗 CPU / IO。


def build_latest(scopes, datadir):
    sections, prov_total, prov_stats = [], set(), {}
    q_total = None
    for sc in scopes:
        p = os.path.join(datadir, sc + ".json")
        if not os.path.exists(p):
            continue
        d = load(p)
        items = d["items"]
        fl_count = {}
        onsale = 0
        for it in items:
            fl = it.get("firstLevel") or "其他"
            fl_count[fl] = fl_count.get(fl, 0) + 1
            if fl != "停售套餐":
                onsale += 1
        if sc == "quanguo":
            q_total = len(items)
        else:
            prov_total.update(x["id"] for x in items)
            prov_stats[sc] = {"total": len(items), "onsale": onsale,
                              "dist": {k: fl_count.get(k, 0) for k in FIRST_LEVELS}}
        sections.append({"section": sc, "name": NAME.get(sc, sc), "total": len(items), "onsale": onsale,
                         "updated": d.get("timestamp") or ""})
    # 排序：quanguo 最前 → 湖南第二 → 其余按编码（用户要求湖南历史/列表置顶）
    sections.sort(key=lambda s: (0, "") if s["section"] == "quanguo" else
                  (1, "") if s["section"] == "hunan" else (2, s["section"]))
    default = "beijing" if any(s["section"] == "beijing" for s in sections) else (sections[1]["section"] if len(sections) > 1 else "")
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    latest = {"sections": sections, "default": default, "quanguo_total": q_total, "prov_total": len(prov_total),
              "prov_stats": prov_stats, "updated": now, "timestamp": now}
    save(os.path.join(datadir, "latest.json"), latest)
    print("latest.json 已生成: quanguo=%s prov_total=%s sections=%d" % (q_total, len(prov_total), len(sections)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prev-dir", required=True, help="上一版站点 data 目录（公开仓 lt/data checkout）")
    ap.add_argument("--out-dir", required=True, help="本轮站点 data 输出目录")
    ap.add_argument("--scopes", default="", help="逗号分隔，默认全部32板块")
    ap.add_argument("--rebuild", action="store_true",
                    help="重建基线模式：仅抓取并覆盖渲染数据/基线/latest，跳过对比与历史记录（用于管线改造后或接口大改版时防伪历史）")
    args = ap.parse_args()
    prev_dir, out_dir = args.prev_dir, args.out_dir
    # indexData 只请求一次（原 build_jobs / build_categories 各请求一次，
    # 129 路分省任务会把必经端点瞬时并发放大一倍，易触发上游限流）。
    _index = load_index(out_dir)
    jobs = build_jobs(_index)
    categories = build_categories(_index)
    print("目录分类数:", len(categories), "（应为 22）")
    if len(categories) < 20:
        print("::error::联通目录分类异常（%d 个），拒绝用残缺目录覆盖数据" % len(categories))
        sys.exit(1)
    # 板块名可能填错（如省份拼音拼错）：此前直接 sys.exit(1) 会让整轮抓取
    # 全部失败。改为忽略无效项、保留有效项；全部无效时退回全量，避免抓成空集。
    if args.scopes:
        wanted = [s.strip() for s in args.scopes.split(",") if s.strip()]
        bad = [s for s in wanted if s not in jobs]
        if bad:
            print("忽略未知板块:", bad)
        scopes = [s for s in wanted if s in jobs]
        if not scopes:
            print("!! 指定板块全部无效，退回全量")
            scopes = ["quanguo"] + [k for k in jobs if k != "quanguo"]
    else:
        scopes = ["quanguo"] + [k for k in jobs if k != "quanguo"]
    scopes = list(dict.fromkeys(scopes))

    now = time.strftime("%Y-%m-%d %H:%M:%S")
    print("== 任务数:", len(scopes), "==")
    # 先读入上一版快照（若 prev_dir 与 out_dir 同目录，必须在抓取覆盖前读完）
    prev_data_raw = {}
    for sc in scopes:
        p = os.path.join(prev_dir, sc + ".json")
        prev_data_raw[sc] = load(p) if os.path.exists(p) else None

    # 全网产品稳定指纹全集（上轮全网 ∪ 本轮全网，防某轮全网未抓全时被误算进省特有）
    qu_fp = set()
    for it in ((prev_data_raw.get("quanguo") or {}).get("items") or []):
        qu_fp.add(digest_stable(it))

    # 累积池：见过的业务按稳定指纹留存，只有「从未见过/连续多轮消失」才算变化
    pool, meta = load_pool(out_dir, list(jobs.keys()))

    # 上轮因预算/失败没抓到的板块本轮优先，避免固定末尾几省每轮都被跳过而长期不更新。
    # quanguo 必须保持首位（省板块剔除全网产品依赖它），只轮转省份部分。
    _last_partial = meta.get("_partial_last") or []
    if isinstance(_last_partial, list) and _last_partial:
        _front = [s for s in _last_partial if s in scopes and s != "quanguo"]
        if _front:
            scopes = rotate_scopes(scopes, _last_partial)
            print("[轮转] 上轮未完成板块本轮优先:", ",".join(_front))

    partial_scopes = set()     # 真·采集失败（请求异常/明细被截断），不可信
    budget_skipped = set()     # 整轮预算到点被跳过，属预期降级，保留旧数据
    cur_data = {}
    run_deadline = time.time() + TOTAL_BUDGET
    # __V29_REAL_PROGRESS：真实完成板块数由 collect_batch 采纳结果驱动，绝不估算
    rep = ProgressReporter("unicom", len(scopes))

    # 繁重大任务拆小段并行：32 个板块顺序抓取要 85~95 分钟，末尾板块每轮
    # 都被预算掐断。每批 SCOPE_WORKERS 个板块并发（小段），批与批之间顺序推进，
    # 既把整轮耗时压到约 1/N，又不把瞬时请求量放大到全量并发触发源站限流。
    # 各板块只共享只读 categories/jobs，build_scope 内部状态均为局部量。
    import concurrent.futures
    import threading
    _say_lock = threading.Lock()

    def say(*a):
        with _say_lock:
            print(*a)

    def fetch_one(sc):
        """抓一个小段（单个板块），返回 (sc, status, items)。"""
        if time.time() > run_deadline:
            return sc, "budget", None
        prov, city, attr = jobs[sc]
        _scope_t0 = time.time()
        say("=== 抓取 %s (prov=%s city=%s) ===" % (sc, prov or "-", city or "-"))
        d = None
        # 单省份失败自动重试：接口偶发限流/单分类超时不应拖垮整轮全量。
        # 每省最多 3 次，仍不完整才进入 partial_scopes，避免发布半成品。
        for _attempt in range(1, 4):
            try:
                d = build_scope(sc, prov, city, attr, deadline=run_deadline,
                                categories=categories)
            except Exception as _e:
                say("  !! %s 第 %d 次抓取异常: %s" % (sc, _attempt, str(_e)[:160]))
                if is_network_error(_e):
                    NETWORK_FAILURES.append(sc)
                d = {"scope": sc, "items": [], "partial": True}
            if not d.get("partial"):
                break
            say("  !! %s 第 %d 次抓取不完整，重试" % (sc, _attempt))
            if time.time() > run_deadline:
                break
            time.sleep(min(30, 5 * _attempt))
        d["timestamp"] = now
        say("  === %s 完成，用时 %.1fs ===" % (sc, time.time() - _scope_t0))
        if d.get("partial"):
            # 采集不完整：本轮结果不可信，保留旧数据、不参与 diff，避免假下架
            say("  !! %s 本轮采集不完整（中途请求失败），保留旧数据、不记变化" % sc)
            return sc, "partial", None
        items = d.get("items") or []
        say("  %s 本轮采集 %d 条" % (sc, len(items)))
        return sc, "ok", items

    batches = chunk_scopes(scopes, SCOPE_WORKERS)
    print("== 小段并行：批次大小 %d，共 %d 个板块 / %d 批 =="
          % (SCOPE_WORKERS, len(scopes), len(batches)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=SCOPE_WORKERS) as _ex:
        for bi, batch in enumerate(batches, 1):
            if time.time() > run_deadline:
                for rest in batches[bi - 1:]:
                    for sc in rest:
                        print("  !! 整轮预算已用完，跳过剩余板块 %s，保留旧数据" % sc)
                        budget_skipped.add(sc)
                break
            say("[小段] 并行批次 %d/%d: %s" % (bi, len(batches), ",".join(batch)))
            # ex.map 按输入顺序返回结果，汇总在主线程完成，无竞态
            _stat = collect_batch(_ex.map(fetch_one, batch),
                                  cur_data, partial_scopes, budget_skipped)
            say("[小段] 批次 %d 汇总: 成功 %d / 不完整 %d / 预算跳过 %d"
                % (bi, _stat["ok"], _stat["partial"], _stat["budget"]))
            rep.update(len(cur_data))

    rep.finish()
    # 停更修复：仅「真·采集失败」计入拒绝门槛。整轮预算到点被跳过的板块
    # 属预期降级（保留旧数据、不参与 diff），此前与真失败混在一起计数，
    # 导致连续多轮 4/32、8/32 触发整体否决 → 池缓存不保存 → 下轮从旧池重来
    # → 又超时 → 又拒绝的死循环，联通整站停更近 10 小时。
    # 单板块分省任务：reject_partial 的门槛（默认 3）永远不可能命中，
    # 失败时若不拦截，_flush_pool / build_latest 仍会重写展示文件并推进
    # timestamp，打包上传后让线上出现「内容没变但显示已更新」的假象。
    # 仅对「外部网络/上游故障」干净降级；代码与数据缺陷仍走 ::error::。
    if partial_scopes and (INDEX_DEGRADED or NETWORK_FAILURES):
        meta["_partial_last"] = sorted(partial_scopes | budget_skipped)
        save_pool(out_dir, pool, meta)
        mark_degraded("联通本板块 %s 采集遇上游网络故障，保留线上数据跳过本轮"
                      % ",".join(sorted(partial_scopes)))
        return

    max_failed = int(os.getenv("MAX_FAILED_SCOPES", "3") or 3)
    if reject_partial(partial_scopes, budget_skipped, max_failed):
        meta["_partial_last"] = sorted(partial_scopes | budget_skipped)
        save_pool(out_dir, pool, meta)
        if INDEX_DEGRADED:
            # 上游整体不可用（indexData 已降级 + 大面积采集失败）属外部故障：
            # 保留线上数据、不写任何展示文件、打降级标记让工作流跳过产物上传，
            # 以 warning + success 收尾，避免 10 个任务同时刷 traceback / failure。
            # 下一轮由 _partial_last 优先补抓；长期停更由 auto_recover 兜底。
            mark_degraded("联通上游整体不可用，%d/%d 板块采集不完整，保留线上数据跳过本轮"
                          % (len(partial_scopes), len(scopes)))
            return
        print("::error::联通大面积板块未完成(%d/%d): %s，拒绝写入/提交半成品数据"
              % (len(partial_scopes), len(scopes), ",".join(sorted(partial_scopes))))
        sys.exit(1)
    meta["_partial_last"] = sorted(partial_scopes | budget_skipped)
    if budget_skipped:
        print("[warn] 联通本轮整轮预算到点，%d 个板块保留旧数据（下轮优先补抓）: %s"
              % (len(budget_skipped), ",".join(sorted(budget_skipped))))
    if partial_scopes:
        print("[warn] 联通本轮 %d 个板块采集不完整，保留旧数据（不写空数据）: %s；其余照常提交"
              % (len(partial_scopes), ",".join(sorted(partial_scopes))))

    # 全网产品指纹全集（上轮 ∪ 本轮 ∪ 累积池），供省板块剔除全网产品
    for it in (cur_data.get("quanguo") or []):
        qu_fp.add(digest_stable(it))
    for fp in (pool.get("quanguo") or {}):
        qu_fp.add(fp)

    # 省板块对比口径：省板块入池前剔除全网产品（展示文件仍保留 全网+本省特有）。
    # 全网产品变化只记在全网板块，不再“复制进31省”，清除 09-03 那种伪历史；各省历史只记本省特有变化。
    # （剔除逻辑见下方 pool_update 调用处，此处不再需要 clean_scope 包装）

    hp = os.path.join(out_dir, "history.json")

    # ── 存量瘦身（一次性自愈）──
    # 旧版把每个变化的完整详情全量塞进 history，累积到 42MB，前端需一次性下载。
    # 这里在每次运行时对已有历史统一压缩，无需手工 --rebuild，跑一轮即自动收敛。
    if os.path.exists(hp):
        try:
            _old_hist = load(hp) or []
            _before = len(json.dumps(_old_hist, ensure_ascii=False))
            if _before > HIST_MAX_BYTES:
                _new_hist = [slim_change(e) for e in _old_hist]
                _after = len(json.dumps(_new_hist, ensure_ascii=False))
                save(hp, _new_hist)
                print("  [瘦身] history.json %.1fMB → %.1fMB（%d 条）"
                      % (_before / 1048576, _after / 1048576, len(_new_hist)))
        except Exception as e:
            print("  [瘦身] 跳过（读取失败: %s）" % e)

    # 重建基线模式：不对比 prev、不写历史，仅更新渲染数据/基线/latest
    if args.rebuild:
        print("== 重建基线模式：清空累积池、跳过对比与历史，仅刷新数据/latest ==")
        pool = {}
        for sc in scopes:
            if sc in partial_scopes or sc not in cur_data:
                continue
            cur_items = cur_data[sc]
            pool[sc] = {digest_stable(x): {"item": x, "miss": 0} for x in cur_items}
            print("  %s 重建基线 %d 条" % (sc, len(pool[sc])))
        _flush_pool(pool, out_dir, now)
        meta["_catalog_version"] = CATALOG_VERSION
        meta["_catalog_updated"] = now
        save_pool(out_dir, pool, meta)
        # 传全量板块（而非本轮 scopes）：focus 模式下未抓的省份仍保留在页面上
        build_latest(list(pool.keys()), out_dir)
        print("完成(重建)，history 保持现有 %d 条" % len(load(hp) if os.path.exists(hp) else []))
        return

    # ── 完整目录精确差分 ──
    # 不再使用随机采样池的 warmup/miss/围栏；本轮 22 个分类全部成功时，
    # cur_items 就是该板块的全集，直接和上一轮全集比较。
    history = load(hp) if os.path.exists(hp) else []
    changes = {}
    _DET_LIMIT = int(os.getenv("UNICOM_DETAILS_LIMIT") or "200")
    catalog_migrate = meta.get("_catalog_version") != CATALOG_VERSION
    if catalog_migrate:
        print("== 首次启用精确目录：重建基线，只把最近 %d 天上线且旧版缺失的条目记为新增 =="
              % CATALOG_MIGRATION_NEW_DAYS)
    for sc in scopes:
        if sc in partial_scopes or sc not in cur_data:
            continue
        cur_items = filter_test_items(cur_data[sc], verbose=False)
        prev_items = (prev_data_raw.get(sc) or {}).get("items") if prev_data_raw.get(sc) else None
        added, removed, modified_pairs, migrated = exact_scope_update(
            sc, cur_items, pool, prev_items=prev_items, migrate=catalog_migrate)
        cleared = 0
        if migrated:
            print("  %s 精确目录迁移：入池 %d 条，识别近期新增 %d 条，不记存量缺口"
                  % (sc, len(pool.get(sc) or {}), len(added)))
        else:
            print("  %s 新增 %d / 下架 %d / 字段修改 %d（池内 %d 条）"
                  % (sc, len(added), len(removed), len(modified_pairs), len(pool.get(sc) or {})))
        if not added and not removed and not modified_pairs:
            continue
        _mods = [p[1] for p in modified_pairs]
        _mp = modified_pairs[:_DET_LIMIT]
        r = {
            "added": len(added), "removed": len(removed), "modified": len(_mods),
            "cleared": cleared,
            "added_names": [x.get("title", "") for x in added],
            "removed_names": [x.get("title", "") for x in removed],
            "modified_names": [_title_key(x) for x in _mods],
            "added_details": dict(list({_title_key(x): field_snapshot(x) for x in added}.items())[:_DET_LIMIT]),
            "removed_details": dict(list({_title_key(x): field_snapshot(x) for x in removed}.items())[:_DET_LIMIT]),
            "modified_details": {_title_key(n): d for o, n, d in _mp},
            "modified_before": {_title_key(n): field_snapshot_all(o) for o, n, d in _mp},
            "modified_after": {_title_key(n): field_snapshot_all(n) for o, n, d in _mp},
            "added_list": [_brief(x) for x in added],
            "removed_list": [_brief(x) for x in removed],
            "modified_list": [_brief(x) for x in _mods[:24]],
        }
        r = slim_change(r)
        if has_real_change(r):
            changes[sc] = r
    meta["_catalog_version"] = CATALOG_VERSION
    meta["_catalog_updated"] = now
    # 全国性业务跨省收敛：全国业务在各省都会同步变化，只在全国板块记一次
    if changes:
        try:
            _nat = national_names_from_items(cur_data.get("quanguo") or [])
        except Exception:
            _nat = set()
        for _blk in changes.values():
            _nat |= names_in_block_marked_national(_blk)
        _rec = {"ts": now}
        _rec.update(changes)
        _rec, _nst = route_national_record(_rec, _nat)
        changes = {k: v for k, v in _rec.items() if k not in ("ts", "recovered")}
        if _nst.get("moved"):
            print("  [全国收敛] 收到全国板块 %d 条全国性变化（登记省份 %d 项）"
                  % (_nst.get("moved", 0), _nst.get("provs", 0)))
    # 上游一次字段调整只触发一次：抑制窗口内已登记过的同一处字段改动
    changes = apply_field_change_dedup(changes, history, out_dir, now)
    # 幂等护栏：本轮变化与上一轮记录完全一致 = 同一批业务被反复判成
    # 「新增 + 下架」的重复快照（历史上曾因差分键口径不一致出现）。
    # 正常业务不可能连续两轮在 32 个省份产生逐条完全相同的变更，
    # 命中即跳过写历史，避免变化历史被同一个版本刷屏。
    if changes and history:
        prev_changes = {k: v for k, v in history[-1].items()
                       if k not in ("ts", "recovered")}
        if json.dumps(prev_changes, sort_keys=True, ensure_ascii=False) == \
           json.dumps(changes, sort_keys=True, ensure_ascii=False):
            print("  [护栏] 本轮变化与上一条完全相同，判定为重复快照，跳过写入历史")
            changes = {}
    if changes:
        entry = {"ts": now}
        entry.update(changes)
        history.append(entry)
        # 保留最近 240 轮摘要；详情已拆分到 hist/，30 轮只有约 5 天，
        # 低活跃省份会被误显示为“从未变化”。
        history = history[-int(os.getenv("UNICOM_HISTORY_LIMIT") or "240"):]
        print("检测到变化:", {k: "add%d/rm%d/mod%d" % ((v.get("added") or 0), (v.get("removed") or 0), (v.get("modified") or 0)) for k, v in changes.items() if isinstance(v, dict)})
    else:
        print("本次检测：无变化")
    save(hp, history)
    # 摘要 + 详情分片：手机端只下 200KB 摘要，点开条目再取分片
    split_history(out_dir)

    # 展示数据由累积池构建：页面数字单调收敛，不再随单轮采样运气忽大忽小
    _flush_pool(pool, out_dir, now)
    save_pool(out_dir, pool, meta)
    # 传全量板块（而非本轮 scopes）：focus 模式下未抓的省份仍保留在页面上
    build_latest(list(pool.keys()), out_dir)
    print("完成，history 共 %d 条，累积池 %d 个板块" % (len(history), len(pool)))


if __name__ == "__main__":
    main()
