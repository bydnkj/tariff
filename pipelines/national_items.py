# -*- coding: utf-8 -*-
"""全国性（集团/全网）业务识别与跨省重复变化收敛。

背景
----
四家运营商的省份板块快照都会带回一批「全国性业务」（集团统一资费）：
移动/联通尤其明显 —— 同一条 `26JT201895` 会出现在 31 个省的抓取结果里。
一旦它下架/恢复/改字段，每个省都各自记一条 `removed/restored/modified`，
变化历史里就出现「全国 1 条 + 31 省各 1 条」的重复刷屏。

规则
----
1. 全国性业务的变化只记录在 `quanguo`（全国）板块；
2. 省份板块不再重复记录同一条全国性业务；
3. `quanguo` 板块用 `<type>_provs` 记录「该业务在哪些省份同步发生了变化」，
   形如 `{"业务名": ["anhui", "hunan", ...]}`，前端据此展示涉及省份；
4. 兼容四站字段形态：移动 `fields.方案编号`、其余三站 `reportNo`（含 `JT`
   集团编号）以及移动 `适用地区`（`000`/空/不含具体省份即全国通用）。

只做纯数据结构变换，不依赖网络/文件，方便单测与历史回补复用。
"""
import re

TYPES = ("added", "removed", "modified", "restored")

# 31 省 + 广电独立板块「深圳」；顺序与站点板块表一致
PROVINCE_KEYS = [
    "beijing", "tianjin", "hebei", "shanxi", "neimenggu", "liaoning",
    "jilin", "heilongjiang", "shanghai", "jiangsu", "zhejiang", "anhui",
    "fujian", "jiangxi", "shandong", "henan", "hubei", "hunan",
    "guangdong", "guangxi", "hainan", "chongqing", "sichuan", "guizhou",
    "yunnan", "xizang", "shaanxi", "gansu", "qinghai", "ningxia",
    "xinjiang",
]
EXTRA_SECTIONS = ("shenzhen",)
SECTION_KEYS = set(PROVINCE_KEYS) | set(EXTRA_SECTIONS)

PROVINCE_CN = {
    "beijing": "北京", "tianjin": "天津", "hebei": "河北", "shanxi": "山西",
    "neimenggu": "内蒙古", "liaoning": "辽宁", "jilin": "吉林",
    "heilongjiang": "黑龙江", "shanghai": "上海", "jiangsu": "江苏",
    "zhejiang": "浙江", "anhui": "安徽", "fujian": "福建", "jiangxi": "江西",
    "shandong": "山东", "henan": "河南", "hubei": "湖北", "hunan": "湖南",
    "guangdong": "广东", "guangxi": "广西", "hainan": "海南",
    "chongqing": "重庆", "sichuan": "四川", "guizhou": "贵州",
    "yunnan": "云南", "xizang": "西藏", "shaanxi": "陕西", "gansu": "甘肃",
    "qinghai": "青海", "ningxia": "宁夏", "xinjiang": "新疆",
    "shenzhen": "深圳", "quanguo": "全国",
}

# 适用地区里出现这些地名就认为已限定到具体省份（与 build_prov_packs 口径一致）
_AREA_PLACE_NAMES = list(PROVINCE_CN.keys())
_AREA_PLACE_CN = [
    "北京", "天津", "河北", "山西", "内蒙古", "辽宁", "吉林", "黑龙江",
    "上海", "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南",
    "湖北", "湖南", "广东", "广西", "海南", "重庆", "四川", "贵州",
    "云南", "西藏", "陕西", "甘肃", "青海", "宁夏", "新疆", "深圳",
    "长沙", "株洲", "湘潭", "岳阳", "衡阳", "郴州", "常德", "广州",
    "杭州", "宁波", "南京", "苏州", "武汉", "成都", "西安", "郑州",
    "济南", "青岛", "合肥", "福州", "厦门", "南昌", "昆明", "贵阳",
    "南宁", "海口", "兰州", "西宁", "银川", "乌鲁木齐", "拉萨",
    "呼和浩特", "太原", "石家庄", "哈尔滨", "长春", "沈阳", "大连",
]
_NATIONAL_AREA_WORDS = ("全国", "全网", "31省", "各省", "跨省", "集团")
_EMPTY_AREA = {"", "0", "000", "全国", "全网", "全国通用", "全网通用", "全国范围"}

_CODE_KEYS = ("方案编号", "reportNo", "report_no", "code", "productCode",
              "goodsCode", "businessCode", "方案编码")
_AREA_KEYS = ("适用地区", "适用区域", "适用省份")

# 集团编号：形如 26JT201895 / JT300927（两位年份 + JT）
_JT_RE = re.compile(r"(?:^|[^A-Za-z])JT(?![A-Za-z])", re.IGNORECASE)

# 历史遗留的字段结构升级/合并全网误报标记：这类记录里的「全国业务恢复」
# 是基线重建产物，不是真实业务变化，收敛时只从省份剔除、不再搬到全国栏。
ARTIFACT_NOTES = ("structure_upgraded", "merge_quanguo")
# 结构升级/合并全网时「整板块恢复」的判定门槛：只有这种批量补录才是
# 基线重建误报；同一轮里真实的小批量下架/修改仍属有效变化，正常收敛。
ARTIFACT_RESTORE_MIN = 200


def _norm_key(v):
    return re.sub(r"\s+", "", str(v or ""))


def _unwrap(it):
    """把一条业务拆成 (顶层, fields, detail) 三个可查询的字典。"""
    if not isinstance(it, dict):
        return {}, {}, {}
    fields = it.get("fields") if isinstance(it.get("fields"), dict) else {}
    detail = it.get("detail") if isinstance(it.get("detail"), dict) else {}
    return it, fields, detail


def _get_field(it, keys):
    top, fields, detail = _unwrap(it)
    for src in (fields, top, detail):
        for k in keys:
            v = src.get(k)
            if v not in (None, ""):
                return str(v)
    return ""


def item_name(it):
    if not isinstance(it, dict):
        return ""
    return str(it.get("name") or it.get("title") or
               (it.get("fields") or {}).get("name") or
               (it.get("detail") or {}).get("name") or "").strip()


def _area_mentions_province(area):
    a = str(area or "")
    for n in _AREA_PLACE_CN:
        if n in a:
            return True
    for k in _AREA_PLACE_NAMES:
        if k and k in a:
            return True
    return False


def is_national_item(it):
    """判断一条业务是否属于全国性（集团/全网）业务。"""
    if not isinstance(it, dict):
        return False
    # 1) 集团编号：方案编号 / reportNo 里带 JT
    code = _get_field(it, _CODE_KEYS)
    if code and _JT_RE.search(code):
        return True
    # 2) 适用地区：移动站专用地理口径。出现具体省份/城市才算省专，
    #    空 / 000 / 全国 / 全网 / 跨省 都归全国通用。
    area = _get_field(it, _AREA_KEYS)
    if area != "":
        norm = _norm_key(area)
        if norm in _EMPTY_AREA:
            return True
        if any(w in area for w in _NATIONAL_AREA_WORDS):
            return True
        # 注意：适用地区是省/地市代码列表（如 9910、9900…）时属于限定到具体
        # 区域的省专业务，不能因为没写省份汉字就误判成全国通用。
    return False


def national_names_from_items(items):
    """从一份业务列表里提取全国性业务名称集合。"""
    out = set()
    for it in items or []:
        if is_national_item(it):
            n = item_name(it)
            if n:
                out.add(n)
    return out


def _brief_name(x):
    if isinstance(x, str):
        return x
    if isinstance(x, dict):
        for k in ("title", "name", "id", "业务名称"):
            v = x.get(k)
            if v:
                return str(v)
    return ""


def names_in_block_marked_national(block):
    """扫描单个板块块里的详情/列表，找出带全国标识的业务名。

    摘要里只有名称列表时无法判断标识，但详情/精简列表里保留了
    方案编号 / reportNo / 适用地区，可用于识别新出现的全国业务。
    """
    out = set()
    if not isinstance(block, dict):
        return out
    for key in ("added_details", "removed_details", "restored_details",
                "modified_before", "modified_after"):
        det = block.get(key)
        if not isinstance(det, dict):
            continue
        for name, fields in det.items():
            if not isinstance(fields, dict):
                continue
            probe = fields
            # field_snapshot 是扁平字段；主站 23 字段里方案编号直接是键
            if is_national_item(probe):
                out.add(str(name))
    for key in ("added_list", "removed_list", "modified_list"):
        lst = block.get(key)
        if not isinstance(lst, list):
            continue
        for x in lst:
            if isinstance(x, dict) and is_national_item(x):
                n = item_name(x) or _brief_name(x)
                if n:
                    out.add(n)
    return out



def _is_local_evidence(fields):
    """详情字段明确指向「省专」业务时返回 True。

    同名业务可能同时存在「集团版（JT 编号）」和「本省版（如 26FJ…/24HA…）」，
    只按名称匹配会把本省版的真实变化也收进全国栏；拿到详情的编号/适用地区
    即可判断本条属于省专，应保留在省份栏。
    """
    if not isinstance(fields, dict):
        return False
    code = _get_field(fields, _CODE_KEYS)
    area = _get_field(fields, _AREA_KEYS)
    area_nat = False
    if area:
        norm = _norm_key(area)
        area_nat = (norm in _EMPTY_AREA or
                    any(w in area for w in _NATIONAL_AREA_WORDS))
    if code:
        if _JT_RE.search(code):
            return False
        if area_nat:
            return False
        return True
    if area:
        return not area_nat
    return False


def name_has_local_evidence(blocks, name):
    """检查若干板块块里该业务的详情是否明确为省专。"""
    if not name:
        return False
    for b in blocks or ():
        if not isinstance(b, dict):
            continue
        for key in ("added_details", "removed_details", "restored_details",
                    "modified_before", "modified_after"):
            v = b.get(key)
            if isinstance(v, dict) and isinstance(v.get(name), dict):
                if _is_local_evidence(v[name]):
                    return True
        for key in ("added_list", "removed_list", "modified_list"):
            v = b.get(key)
            if isinstance(v, list):
                for x in v:
                    if isinstance(x, dict) and _brief_name(x) == name:
                        if _is_local_evidence(x):
                            return True
    return False

def add_prov_to_qblock(qblock, typ, name, prov):
    """在 quanguo 板块登记「该业务在 prov 省同步变化」。"""
    if not isinstance(qblock, dict) or not name or prov not in SECTION_KEYS:
        return
    key = typ + "_provs"
    m = qblock.get(key)
    if not isinstance(m, dict):
        m = {}
        qblock[key] = m
    lst = m.get(name)
    if not isinstance(lst, list):
        lst = []
        m[name] = lst
    if prov not in lst:
        lst.append(prov)


def _strip_name_from_lists(block, typ, names):
    """把 names 从板块块的名称/详情/日期/精简列表里同步移除。"""
    if not names or not isinstance(block, dict):
        return
    nk = typ + "_names"
    if isinstance(block.get(nk), list):
        block[nk] = [n for n in block[nk] if n not in names]
    dk = typ + "_details"
    if isinstance(block.get(dk), dict):
        for n in names:
            block[dk].pop(n, None)
        if not block[dk]:
            block.pop(dk, None)
    dtk = typ + "_dates"
    if isinstance(block.get(dtk), dict):
        for n in names:
            block[dtk].pop(n, None)
        if not block[dtk]:
            block.pop(dtk, None)
    lk = typ + "_list"
    if isinstance(block.get(lk), list):
        block[lk] = [x for x in block[lk] if _brief_name(x) not in names]
        if not block[lk]:
            block.pop(lk, None)
    if typ == "modified":
        for k in ("modified_details", "modified_before", "modified_after"):
            v = block.get(k)
            if isinstance(v, dict):
                for n in names:
                    v.pop(n, None)
                if not v:
                    block.pop(k, None)
    if typ == "added":
        for k in ("added_before", "added_after"):
            v = block.get(k)
            if isinstance(v, dict):
                for n in names:
                    v.pop(n, None)
                if not v:
                    block.pop(k, None)
    if typ == "removed":
        for k in ("removed_before", "removed_after"):
            v = block.get(k)
            if isinstance(v, dict):
                for n in names:
                    v.pop(n, None)
                if not v:
                    block.pop(k, None)


def _move_payload(src_block, dst_block, typ, names):
    """把省份块的详情/日期/列表迁移到全国块（全国块没有的才搬）。"""
    if not isinstance(src_block, dict) or not isinstance(dst_block, dict):
        return
    pairs = [(typ + "_details", typ + "_details"),
             (typ + "_dates", typ + "_dates")]
    if typ == "modified":
        pairs += [("modified_details", "modified_details"),
                  ("modified_before", "modified_before"),
                  ("modified_after", "modified_after")]
    if typ == "added":
        pairs += [("added_before", "added_before"),
                  ("added_after", "added_after")]
    if typ == "removed":
        pairs += [("removed_before", "removed_before"),
                  ("removed_after", "removed_after")]
    for sk, dk in pairs:
        sv = src_block.get(sk)
        if not isinstance(sv, dict):
            continue
        dv = dst_block.get(dk)
        if not isinstance(dv, dict):
            dv = {}
            dst_block[dk] = dv
        for n in names:
            if n in sv and n not in dv:
                dv[n] = sv[n]
        if not dv:
            dst_block.pop(dk, None)
    lk = typ + "_list"
    sv = src_block.get(lk)
    if isinstance(sv, list):
        dv = dst_block.get(lk)
        if not isinstance(dv, list):
            dv = []
        have = {_brief_name(x) for x in dv}
        for x in sv:
            bn = _brief_name(x)
            if bn in names and bn not in have:
                dv.append(x)
                have.add(bn)
        if dv:
            dst_block[lk] = dv


def _block_has_change(block):
    if not isinstance(block, dict):
        return False
    if block.get("note") or block.get("shifted"):
        return True
    return any(int(block.get(t) or 0) for t in TYPES)


def _existing_type(qblock, name):
    if not isinstance(qblock, dict):
        return ""
    for t in TYPES:
        lst = qblock.get(t + "_names")
        if isinstance(lst, list) and name in lst:
            return t
    return ""


def route_national_record(rec, national_names, quanguo_key="quanguo",
                          artifact_notes=ARTIFACT_NOTES):
    """把一条历史记录里的全国性业务变化收敛到全国板块。

    rec: {"ts":..., "<section>": {added/removed/modified/restored,
         *_names, *_details, *_dates, *_list, modified_*}}
    national_names: 全国性业务名称集合（目录名 + 本记录全国块名 + 标识命中名）
    返回 (清理后的 rec, 统计 dict)。
    """
    stats = {"moved": 0, "dropped_artifact": 0, "provs": 0}
    if not isinstance(rec, dict):
        return rec, stats

    qblock = rec.get(quanguo_key)
    if not isinstance(qblock, dict):
        qblock = None

    # 本记录全国块已登记的名称也一并视为全国性（同轮全国页已展示）
    nat = set(national_names or ())
    if qblock:
        for t in TYPES:
            for n in (qblock.get(t + "_names") or []):
                if isinstance(n, str) and n:
                    nat.add(n)
    if not nat:
        return rec, stats

    pending = {}   # (typ, name) -> [prov...]

    def ensure_q():
        nonlocal qblock
        if qblock is None:
            qblock = {}
            rec[quanguo_key] = qblock
        if str(qblock.get("note") or "") == "baseline":
            qblock.pop("note", None)
        return qblock

    for sec in list(rec.keys()):
        if sec in ("ts", "recovered", quanguo_key):
            continue
        block = rec.get(sec)
        if not isinstance(block, dict):
            continue
        if sec not in SECTION_KEYS and not any(k.endswith("_names") for k in block):
            continue
        artifact_note = str(block.get("note") or "") in artifact_notes
        touched = False
        for typ in TYPES:
            names = [n for n in (block.get(typ + "_names") or [])
                     if isinstance(n, str) and n in nat and
                     not name_has_local_evidence((block,), n)]
            if not names:
                continue
            uniq = list(dict.fromkeys(names))
            touched = True
            block[typ] = max(0, int(block.get(typ) or 0) - len(names))
            bulk_restore = (typ == "restored" and
                            (len(names) >= ARTIFACT_RESTORE_MIN or
                             int(block.get(typ) or 0) >= ARTIFACT_RESTORE_MIN))
            if artifact_note and bulk_restore:
                _strip_name_from_lists(block, typ, set(uniq))
                stats["dropped_artifact"] += len(uniq)
                continue
            qb = ensure_q()
            for n in uniq:
                target = _existing_type(qb, n) or typ
                if target == typ:
                    nk = typ + "_names"
                    lst = qb.get(nk)
                    if not isinstance(lst, list):
                        lst = []
                        qb[nk] = lst
                    if n not in lst:
                        lst.append(n)
                        qb[typ] = int(qb.get(typ) or 0) + 1
                    # 先搬迁详情/日期/列表，再从省份块剔除
                    _move_payload(block, qb, typ, {n})
                pending.setdefault((target, n), []).append(sec)
                stats["moved"] += 1
            _strip_name_from_lists(block, typ, set(uniq))
        if touched and not any(int(block.get(t) or 0) for t in TYPES) \
                and not block.get("shifted"):
            note = str(block.get("note") or "")
            if not note or note in artifact_notes:
                rec.pop(sec, None)

    if pending:
        qb = ensure_q()
        for (typ, name), provs in pending.items():
            nk = typ + "_names"
            names = qb.get(nk)
            if not isinstance(names, list):
                names = []
                qb[nk] = names
            if name not in names:
                names.append(name)
                qb[typ] = int(qb.get(typ) or 0) + 1
            for p in provs:
                if p in SECTION_KEYS:
                    add_prov_to_qblock(qb, typ, name, p)
                    stats["provs"] += 1
    return rec, stats


def _existing_names(block, typ):
    names = block.get(typ + "_names")
    return set(names) if isinstance(names, list) else set()


def has_any_change(rec):
    if not isinstance(rec, dict):
        return False
    return any(isinstance(v, dict) and _block_has_change(v)
               for k, v in rec.items() if k not in ("ts", "recovered"))
