"""统一选优次序（六期 B69，`docs/知识中心整体架构.md` 第七节第 2 条）。

一处定义、各处共用（检索同分排序、收录判定“合并为印证”、冲突预判提示）：
权威（S1 > S2 > S3 > 公司实践 > S4）> 新旧（现行 > 即将实施 > 已替代）> 多项目验证（项目数多者优）> 信息完整度。

权威等级沿用 authority.infer_level：1/2/3 即 S1/S2/S3，不分级（内部、专家、项目沉淀）即公司实践；
S4（行业参考，B68）等级值取 authority.INDUSTRY_LEVEL。
多项目验证暂无字段，调用方可传 projects；不传按 0。只看元数据，不读正文、不调模型。
"""
from __future__ import annotations

from datetime import date

from ..core.db import utcnow
from . import authority

S4_LEVEL = authority.INDUSTRY_LEVEL   # 等级常量唯一定义在 authority.py（B68）
AUTHORITY_ORDER: tuple[str, ...] = ("S1", "S2", "S3", "公司实践", "S4")
CURRENCY_ORDER: tuple[str, ...] = ("现行", "即将实施", "已替代")
_COMPANY = AUTHORITY_ORDER.index("公司实践")
ORDER_TEXT = ("权威（" + " > ".join(AUTHORITY_ORDER) + "）> 新旧（" + " > ".join(CURRENCY_ORDER)
              + "）> 多项目验证 > 信息完整度")


def authority_rank(level: int | None) -> int:
    """权威名次，越小越优：S1=0、S2=1、S3=2、公司实践（不分级）=3、S4=4。"""
    if level in (1, 2, 3):
        return level - 1
    if level == S4_LEVEL:
        return AUTHORITY_ORDER.index("S4")
    return _COMPANY


def level_of(v) -> int | None:
    return authority.infer_level(ref_document=v.ref_document or "", ref_code=v.ref_code or "",
                                 source_type=v.source_type or "", layer=getattr(v.item, "layer", "") or "")


def tier(v) -> str:
    """条目的权威档名（S1～S4 / 公司实践）。"""
    return AUTHORITY_ORDER[authority_rank(level_of(v))]


def tier_of(*, ref_document: str, ref_code: str, source_type: str, layer: str) -> str:
    """同 tier，按已取出的列算（列表接口只取列、不整行读版本时用，#1652）。"""
    return AUTHORITY_ORDER[authority_rank(authority.infer_level(ref_document=ref_document or "", ref_code=ref_code or "",
                                                                source_type=source_type or "", layer=layer or ""))]


def currency_rank(v, today: date | None = None) -> int:
    """现行=0、即将实施=1（施行日期在今天之后）、已替代=2（条目下线或版本被替代）。"""
    if getattr(v.item, "retired", False) or v.status == "superseded" or v.candidate_result == "superseded":
        return 2
    today = today or utcnow().date()
    if v.effective_date and v.effective_date > today:
        return 1
    return 0


def completeness(v) -> int:
    fields = (v.ref_document, v.ref_code, v.ref_version, v.effective_date, getattr(v.item, "industries", None))
    return sum(1 for f in fields if f)


def key(v, *, projects: int = 0, today: date | None = None) -> tuple[int, int, int, int]:
    """排序键，越小越优。"""
    return (authority_rank(level_of(v)), currency_rank(v, today), -projects, -completeness(v))


def better(a, b, *, today: date | None = None) -> bool:
    """a 是否按选优次序严格优于 b。"""
    return key(a, today=today) < key(b, today=today)


def reason(a, b, *, today: date | None = None) -> str:
    """a 优于 b 的第一条理由（只出等级名，不出正文）；不优于时返回空串。"""
    ka, kb = key(a, today=today), key(b, today=today)
    if ka[0] != kb[0]:
        return f"权威 {AUTHORITY_ORDER[ka[0]]} 高于 {AUTHORITY_ORDER[kb[0]]}" if ka[0] < kb[0] else ""
    if ka[1] != kb[1]:
        return f"{CURRENCY_ORDER[ka[1]]}优于{CURRENCY_ORDER[kb[1]]}" if ka[1] < kb[1] else ""
    if ka[2] != kb[2]:
        return "验证项目更多" if ka[2] < kb[2] else ""
    if ka[3] != kb[3]:
        return "信息更完整" if ka[3] < kb[3] else ""
    return ""
