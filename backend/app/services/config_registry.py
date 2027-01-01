"""统一配置登记（四期 G3①，docs/4A架构设计.md 5.6 配置三层）。

把锁定层（.env / 代码）、方法层（仓库里的产品、模块、行业包、Agent md）、运行层（模型绑定、门槛、开关、阈值）
汇成一个只读视图，每层和总体各出一个哈希，用来回答“这次运行时生效的是哪套配置”。
密钥、口令只显示“已配置/未配置”，地址只留协议、主机和端口；方法层文件只记内容哈希，不带正文。
运行层改动的理由、审计、回滚与二次确认见 runtime_config（G3②）；页面改过的键 source 显示“页面”。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import registry
from ..core.config import get_settings
from ..products.config import catalog_dir

ENV, REPO, PAGE = ".env", "仓库", "页面"

# 锁定层：不上页面，改动走运维变更流程
LOCKED_FLAGS = ("app_env", "llm_external", "rerank_external", "llm_pseudonymize", "session_backend", "cookie_secure",
                "login_max_failures", "login_lock_minutes", "password_min_length", "password_max_age_days",
                "session_idle_minutes", "session_absolute_hours", "regression_gate")
LOCKED_SECRETS = ("llm_api_key", "embed_api_key", "rerank_api_key", "minio_secret_key", "totp_keys",
                  "bootstrap_admin_password")
LOCKED_URLS = ("llm_base_url", "embed_base_url", "rerank_base_url")

# 运行层：值 → 是否须负责人二次确认（切模型、开自动发布、调高自主度）
RUNTIME: dict[str, bool] = {
    "llm_model_reasoning": True, "llm_model_standard": True, "llm_model_light": True, "llm_model_tools": True,
    "embed_model": True, "rerank_model": True, "llm_model_catalog": True,
    "kb_src_auto_publish": True, "kb_agent_auto_publish": True, "auto_flow": True, "auto_submit_deliverables": True,
    "kb_prereview_auto_publish": True,
    "sign_separation_exempt": True, "merged_sign_deliverables": True, "revise_max_rounds": False,
    "kb_vector_min_similarity": False, "kb_basis_min_similarity": False, "kb_basis_min_rerank": False,
    "kb_search_min_rerank": False, "kb_rerank_candidates": False, "kb_citation_gate": False,
    "kb_single_reviewer_public": False, "kb_sample_rate_src": False, "kb_sample_rate_src_partial": False,
    "kb_sample_fail_max": False, "kb_sample_rate_agent": False,
    "calibration_kappa_ok": False, "calibration_kappa_low": False, "calibration_min_pairs": False,
    "calibration_relax": False, "calibration_tighten": False, "kb_candidate_shadow": False,
    "kb_candidate_days": False, "kb_candidate_days_basis": False,
    "kb_eval_min_accuracy": False, "kb_eval_gate": False,
    "auto_run_quiet_hours": False, "auto_review_idle_hours": False, "judgment_capture": False,
    "llm_tool_calling": False, "llm_tool_max_rounds": False, "llm_tool_max_calls": False,
    "agent_history_chars": False, "backup_keep_days": False, "inactive_account_days": False,
    "kb_health_default_combo": False,
}

# 运行层配置项的中文名、说明、取值范围（#969 AD20：页面主显中文名，键名放悬停；新增运行层键必须在这里登记）
_M = "模型名，须在网关可用模型里"
_B = "是 / 否"
_P = "0～1，比例"
_H = "小时，≥0"
_D = "交付件代号，逗号分隔"
RUNTIME_META: dict[str, tuple[str, str, str]] = {
    "llm_model_reasoning": ("推理模型", "评审、仲裁等需要深推理的调用", _M),
    "llm_model_standard": ("标准模型", "起草、对话等日常调用", _M),
    "llm_model_light": ("轻量模型", "分类、摘要等轻量调用", _M),
    "llm_model_tools": ("工具调用模型", "对话里自主调用工具时用；留空同标准保护", _M),
    "embed_model": ("向量模型", "知识检索的向量化；更换后须重建索引并重新校准门槛", _M),
    "rerank_model": ("重排模型", "检索结果重排；更换后须重新校准重排门槛", _M),
    "llm_model_catalog": ("模型目录", "按目录选首选和备选模型；留空按上面三个单模型调用", "文件路径或 JSON；可留空"),
    "kb_src_auto_publish": ("依据原文自动发布", "核验通过的法规标准原文由平台自动发布并按比例抽检", _B),
    "kb_agent_auto_publish": ("知识条目自动发布", "程序规则和知识审核 Agent 全部通过的条目自动发布并抽检", _B),
    "kb_prereview_auto_publish": ("初审类条目自动发布", "四类公开资料条目经 Agent 初审全过即按第二级自动发布、照常抽检（负责人 2026-12-11 同意默认开）", _B),
    "auto_flow": ("交付流程自动推进", "自动发起交付链、自动评审、门禁通过自动提交签署", _B),
    "auto_submit_deliverables": ("门禁通过自动提交签署的交付件", "不在其中的由顾问看过问题后提交", _D),
    "sign_separation_exempt": ("写签分离豁免的交付件", "对内件，起草人也能签；其余对客户交付件阻断", _D),
    "merged_sign_deliverables": ("核对与签署合并的交付件", "门禁零问题时项目经理可批量签", _D),
    "revise_max_rounds": ("一键修订最多轮数", "机械问题自动修订的轮数上限，超出转人工", "整数，≥0，轮"),
    "kb_vector_min_similarity": ("检索向量相似度下限", "只有向量命中的结果低于此值丢弃", _P),
    "kb_basis_min_similarity": ("依据查询相似度下限", "未启用重排时的依据查询门槛", _P),
    "kb_basis_min_rerank": ("依据查询重排分下限", "启用重排时的依据查询门槛", _P),
    "kb_search_min_rerank": ("普通检索重排分下限", "只挡掉趋近 0 分的无关结果", _P),
    "kb_rerank_candidates": ("重排候选数", "送去重排的候选片段个数，越大越慢", "整数，≥1，个"),
    "kb_citation_gate": ("引用校验拦截提交", "引用的文件和条款在库里找不到依据原文时不能提交审核；关掉只标待核", _B),
    "kb_single_reviewer_public": ("公开资料单人发布", "公开资料版本可由同时持有专家和管理员角色的作者本人完成两项审核", _B),
    "kb_sample_rate_src": ("依据原文抽检比例", "自动发布的依据原文按此比例抽检", _P),
    "kb_sample_rate_src_partial": ("部分条款被退回的原文抽检比例", "有条款被机密级检测退回的原文按此比例抽检", _P),
    "kb_sample_fail_max": ("抽检不通过率上限", "最近 20 次抽检不通过率超过时暂停自动发布", _P),
    "kb_sample_rate_agent": ("知识条目抽检比例", "自动发布的知识条目按此比例抽检", _P),
    "calibration_kappa_ok": ("专家校准一致性达标线", "一致性系数达到此值的类别放宽抽检", "0～1"),
    "calibration_kappa_low": ("专家校准一致性下限", "一致性系数低于此值的类别加严抽检", "0～1"),
    "calibration_min_pairs": ("专家校准最少配对数", "配对数够了才按一致性调整抽检比例", "整数，≥1，对"),
    "calibration_relax": ("抽检放宽倍数", "达标类别的抽检比例乘以此值", "0～1，倍"),
    "calibration_tighten": ("抽检加严倍数", "低于下限类别的抽检比例乘以此值（封顶 100%）", "≥1，倍"),
    "kb_candidate_shadow": ("候选条目影子运行", "候选条目先只记录不生效，观察期后再转正", _B),
    "kb_candidate_days": ("候选条目观察天数", "影子运行的观察期（依据层除外）", "整数，≥0，天"),
    "kb_candidate_days_basis": ("依据层候选观察天数", "依据层（已由独立家族 Agent 抽检）影子运行的观察期", "整数，≥0，天"),
    "kb_eval_min_accuracy": ("知识库对比评测达标线", "用知识库后的准确率低于此值视为未达标", _P),
    "kb_eval_gate": ("评测未达标暂停自动发布", "最近一次对比评测未达标时暂停两级自动发布", _B),
    "auto_run_quiet_hours": ("自动发起交付链静默时长", "最近一条证据之后这么久没有新证据才自动发起", _H),
    "auto_review_idle_hours": ("自动评审静默时长", "顾问最后一次修改之后这么久没再改才自动评审", _H),
    "judgment_capture": ("判断数据埋点", "记录顾问改稿幅度和确认卡选择（只记计数和类别）", _B),
    "llm_tool_calling": ("对话自主调用工具", "关掉时退回提问前检索注入", _B),
    "llm_tool_max_rounds": ("工具调用最多轮数", "每次提问最多几轮工具调用", "整数，≥0，轮"),
    "llm_tool_max_calls": ("工具调用最多次数", "每次提问最多执行几次工具调用", "整数，≥0，次"),
    "agent_history_chars": ("对话历史字数上限", "多轮对话随请求带上的历史消息总字数", "整数，≥0，字"),
    "backup_keep_days": ("备份保留天数", "超过的备份自动删除；删除记录据此写明副本最迟清除日", "整数，≥1，天"),
    "kb_health_default_combo": ("知识健康默认组合", "健康总览默认筛选的 产品 × 行业 × 地域，如“SOC × 银行 × 中国大陆”；留空按规则文件",
                                "产品 × 行业 × 地域；可留空"),
    "inactive_account_days": ("长期未登录停用天数", "超过这么多天没登录的账号每天自动停用；0 为关闭", "整数，≥0，天"),
}

META_FIELDS = ("label", "desc", "range")
METHOD_DIRS = ("products", "modules", "industries")


def _sha(data: Any) -> str:
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _endpoint(url: str) -> str:
    if not url:
        return ""
    u = urlsplit(url)
    return f"{u.scheme}://{u.hostname or ''}{f':{u.port}' if u.port else ''}"


def _locked(db: Session | None = None) -> list[dict]:
    s = get_settings()
    items = [{"key": k, "value": getattr(s, k), "source": ENV} for k in LOCKED_FLAGS]
    items += [{"key": k, "value": "已配置" if getattr(s, k) else "未配置", "source": ENV} for k in LOCKED_SECRETS]
    items += [{"key": k, "value": _endpoint(getattr(s, k)), "source": ENV} for k in LOCKED_URLS]
    return items


def _file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def _pins(db: Session | None) -> dict[str, tuple[str, str]]:
    """F3②f：回滚指针 {Agent 代号: (版本, md_version)}，运行时按指针取 md，方法层哈希也按指针算。"""
    from ..core.db import SessionLocal      # 避免循环导入
    from ..models import AgentMdPin, AgentMdVersion

    def read(s: Session) -> dict[str, tuple[str, str]]:
        rows = s.execute(select(AgentMdPin.agent_code, AgentMdPin.version, AgentMdVersion.md_version)
                         .outerjoin(AgentMdVersion, (AgentMdVersion.agent_code == AgentMdPin.agent_code)
                                    & (AgentMdVersion.version == AgentMdPin.version))).all()
        return {c: (v, m or "") for c, v, m in rows}

    if db is not None:
        return read(db)
    with SessionLocal() as s:
        return read(s)


def _method(db: Session | None = None) -> list[dict]:
    pins = _pins(db)
    items: list[dict] = []
    base = registry.agents_dir()
    common = base / registry.COMMON_FILE
    if common.exists():
        items.append({"key": f"agents/{registry.COMMON_FILE}", "value": _file_sha(common), "source": REPO})
    for role in sorted((base / "roles").glob("*.md")):
        doc = registry.load(role.stem)
        if doc is None:
            continue
        item = {"key": f"agent:{doc.code}", "value": doc.version, "md_version": doc.md_version,
                "level": doc.level, "source": REPO}
        if doc.code in pins:
            version, md_version = pins[doc.code]
            item.update(value=version, md_version=md_version, pinned=True, repo_version=doc.version)
        items.append(item)
    root = catalog_dir()
    for d in METHOD_DIRS:
        for f in sorted((root / d).glob("*.yaml")):
            items.append({"key": f"{d}/{f.name}", "value": _file_sha(f), "source": REPO})
    return items


def _runtime(db: Session | None = None) -> list[dict]:
    from . import runtime_config   # 避免循环导入

    s = get_settings()
    over = runtime_config.overridden_keys()
    return [{"key": k, "value": getattr(s, k), "source": PAGE if k in over else ENV, "confirm": c,
             "label": RUNTIME_META[k][0], "desc": RUNTIME_META[k][1], "range": RUNTIME_META[k][2]}
            for k, c in RUNTIME.items()]


LAYERS = (("locked", "锁定层", _locked), ("method", "方法层", _method), ("runtime", "运行层", _runtime))


def build(db: Session | None = None) -> dict:
    """三层登记视图：layers[].sha 是该层哈希，sha 是三层合起来的生效配置哈希。
    db：读回滚指针用；不传则临时开一个会话（调用方有未提交的指针时要传自己的会话）。"""
    layers = []
    for key, name, fn in LAYERS:
        items = fn(db)
        bare = [{k: v for k, v in i.items() if k not in META_FIELDS} for i in items]   # 说明文字不进哈希
        layers.append({"key": key, "name": name, "sha": _sha(bare), "items": items})
    return {"sha": _sha({x["key"]: x["sha"] for x in layers}), "layers": layers}


def effective_sha(db: Session | None = None) -> str:
    """当前生效配置哈希（三层合计，Agent md 按回滚指针），供运行记录、回放比对使用。"""
    return build(db)["sha"]
