"""五期 A64 / B45：缺格按资料类型分流（知识健康的缺格状态、缺口分流共用一张表）。

资料类型（kind）：
- basis 法规标准：依据原文、依据解读、执法案例、L4 依据层，或缺口写明缺“法规 / 标准”——公开资料，自动获取；
- template 模板与基线：模板、制度母版、方法说明、参考架构、映射矩阵、基准数据、术语对照——Agent 起草、专家认可；
- practice 公司做法：踩坑记录、异议应答及其他说不清类型的条目——萃取题派给做过同类项目的人；
- case 案例与样例：黄金样例、案例——要从定稿交付件里来，征集卡。

缺格状态（wait，只给没就绪的格）：
- auto 自动获取中：法规标准缺格，缺口池在按周排计划、下发采集；
- expert 等专家：候选（草稿 / 待审）、待复查，以及模板与基线、公司做法缺格；
- draft 等成稿：案例与样例缺格，等同类项目交付件定稿；
- project 等项目沉淀：缺口获取失败满 3 次、暂无可用来源（四期 B41），只能等项目做出来。
只看类型、状态和缺口记录，不调模型、不读正文。
"""
from __future__ import annotations

KINDS = {"basis": "法规标准", "template": "模板与基线", "practice": "公司做法", "case": "案例与样例"}
WAITS = {"auto": "自动获取中", "expert": "等专家", "draft": "等成稿", "project": "等项目沉淀"}

_BASIS = ("SRC", "REF", "ENF")
_TEMPLATE = ("TPL", "POL", "MTD", "RAR", "MAP", "BMK", "GLS")
_CASE = ("GLD", "CAS")
_NEED_KIND = {"法规": "basis", "标准": "basis", "样例": "case", "条目": "practice", "方法": "template", "实践": "practice"}


def kind_of(doc_type: str = "", layer: str = "", need: str = "") -> str:
    """有条目类型按类型分；库里没有这条（类型不知道）按缺口写明的 need 分；都没有算公司做法。"""
    if doc_type in _BASIS or layer == "L4":
        return "basis"
    if doc_type in _TEMPLATE:
        return "template"
    if doc_type in _CASE:
        return "case"
    if doc_type:
        return "practice"
    return _NEED_KIND.get(need, "practice")


def wait_of(state: str, reason: str = "", *, doc_type: str = "", layer: str = "", need: str = "") -> str:
    """槽位缺格状态；就绪的格返回空串。"""
    if state == "ready":
        return ""
    if state in ("candidate", "recheck"):
        return "expert"
    if reason == "unavailable":
        return "project"
    kind = kind_of(doc_type, layer, need)
    return {"basis": "auto", "case": "draft"}.get(kind, "expert")
