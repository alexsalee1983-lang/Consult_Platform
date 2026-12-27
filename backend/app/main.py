import asyncio
import gc
import logging
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import DataError

from .api import (admin, agents, assist, audit, auth, cards, chat, conversations, deletions, deliverables, directory, evidence, expert_bench, health, indicators, portfolio,
                  tasks, kb, kb_batches, kb_feedback, kb_items, kb_panorama, kb_products, kb_sources, projects, quality, quality_incidents, kb_health, runs, survey)
from .api import panorama   # 四期 A25①
from .api import cockpit   # 六期 A183 续（issue 1462）驾驶舱首屏聚合
from .api import proxy as proxy_api   # 六期 #1767 代理期（总成 F.7）
from .api import timeline as timeline_api   # 六期 A197（#1441）动态时间线
from .api import presence as presence_api   # 六期 #1859 多人编辑“正在编辑”
from .api import settings_rules   # 六期 C2
from .api import search as search_api   # 六期 #1432 全局搜索
from .api import survey_prep as survey_prep_api   # 六期 A105
from .api import survey_qedit as survey_qedit_api   # 六期 A241
from .api import revision_mining as revision_mining_api   # 三期 F4
from .api import revision_features as revision_features_api   # 四期 F4②
from .api import ask_now as ask_now_api   # 六期 B49
from .api import extraction as extraction_api   # 四期 F4③
from .api import agent_md as agent_md_api   # 四期 F3②e
from .api import stages as stages_api   # 四期 A27
from .api import kb_poison as kb_poison_api   # 四期 B42
from .api import kb_gaps as kb_gaps_api   # 五期 B45
from .api import customizations as customizations_api   # 四期 A30
from .api import requirements as requirements_api   # 五期 A73 需求页后端
from .api import materials as materials_api   # 六期 A108 资料与自评回收
from .api import meetings as meetings_api   # 六期 A103 客户会议回流
from .api import closing_report as closing_report_api   # 六期 A118 D8 结项汇报
from .api import slides_qa as slides_qa_api   # 六期 #1231 汇报材料预判问答
from .api import kickoff_pack as kickoff_pack_api   # 六期 A102 启动包会前版
from .api import retro as retro_api   # #1339 复盘三问、后续机会、归档包
from .api import pm_line as pm_line_api   # 六期 A122 项目管理横线
from .api import docs_export as docs_export_api   # issue 2048 交付件总表与客户会议表导出（须先于 plan_mandays 挂）
from .api import plan_mandays as plan_mandays_api   # issue 1229 计划与人日、关口拒签 / 迟签
from .api import d4_midterm as d4_midterm_api   # 六期 A113 D4 工作页与中期汇报
from .api import plan_d5d7 as plan_d5d7_api   # 六期 A115 目标方案与实施路线图
from .api import profile as profile_api   # 五期 A56
from .api import facts as facts_api   # 六期 工序 v2 项目全景
from .api import deliverable_files as deliverable_files_api   # 五期 A61
from .api import policy_pack as policy_pack_api   # 六期 A116 D6 制度包清单页
from .api import rework as rework_api   # 四期 A35
from .api import intake as intake_api   # 四期 A32
from .api import component_return   # 四期 A43
from .api import consultant_aids   # 四期 A32
from .api import acceptance_check as acceptance_check_api   # 六期 A119
from .api import client_docs as client_docs_api   # 四期 A42
from .api import doc_templates as doc_templates_api   # 六期 A168 公司模板审批与客户模板
from .api import comments as comments_api   # 五期 A22
from .api import disposal as disposal_api   # 六期 A120
from .api import client_requests as client_requests_api   # #1237 G2
from .api import client_files as client_files_api   # 六期 D10
from .api import unified_import as unified_import_api   # 六期 A210 统一导入
from .api import practice as practice_api   # 六期 #1251 练习项目
from .api import client_errors as client_errors_api   # 六期 A184 前端错误上报
from .api import client_perf as client_perf_api   # 六期 A251 前端交互耗时上报
from .api import notifications as notifications_api   # 六期 A198 通知中心与推送通道
from .api import model_status as model_status_api     # 总成附录 F.3 模型不可用降级
from .api import voice as voice_api   # 六期 A223 项目口径
from .api import mid_basis as mid_basis_api   # 六期 A243 中期材料右栏“依据”
from .api import research as research_api   # 六期 v3.5 5.15 现场调研
from .api import collect as collect_api   # 六期 E4 回收与汇总
from .core import audit as core_audit
from .core.auth import authenticate
from .core.bootstrap import check_settings
from .core.config import get_settings
from .core.db import SessionLocal
from .core.etag import ETagMiddleware
from .core.errors import (ServiceError, out_of_range_handler, reject_control_chars, service_error_handler,
                          validation_error_handler)
from .core.metrics import MetricsMiddleware, register_state_collector, start_server
from .services import jobs, runtime_config, storage
from .startup import init_once

_settings = get_settings()
check_settings(_settings)  # 配置不安全时直接拒绝启动


def _warm_caches() -> None:
    """#1422：启动时先读一遍服务产品配置和控制项本体，首个请求不再冷启动 5～7 秒；读不到不阻止启动（catalog-check 报问题）。"""
    from .kb import ontology
    from .products import config as product_config

    try:
        product_config.catalog()
        ontology.load()
    except Exception as e:  # noqa: BLE001
        logging.getLogger(__name__).warning("配置预热失败：%s", type(e).__name__)


GC_GEN0_THRESHOLD = 20_000   # #1719：见 lifespan 里的说明

@asynccontextmanager
async def lifespan(app: FastAPI):
    jobs.validate_handlers()   # 处理器签名不一致直接拒绝启动（四期 G7）
    if os.environ.get("APP_INIT_DONE") == "1":  # 多进程：入口已在起 worker 前做过初始化（G11 #1423）
        with SessionLocal() as db:
            runtime_config.sync(db)   # 本进程的 settings 追到库里最新的运行层配置
    else:
        init_once()
    if storage.enabled():
        try:
            storage.ensure_buckets()
        except Exception as e:  # noqa: BLE001  对象存储暂时不可用不阻止启动，健康检查会显示 down，首次使用时再建桶
            logging.getLogger(__name__).warning("对象存储建桶失败：%s", type(e).__name__)
    _warm_caches()
    register_state_collector()
    start_server(_settings.metrics_port)
    follower = None
    if int(os.environ.get("WEB_CONCURRENCY", "1") or 1) > 1:  # 多进程：定时追别的进程改过的运行层配置（G11 #1423）
        follower = asyncio.create_task(runtime_config.follow(10))
    # #1652：启动对象（模块、配置缓存）移进永久代，第 2 代回收不再每次扫全堆（实测页面主接口 P95 尖刺 170～270ms 全是它）
    gc.collect()
    gc.freeze()
    # #1719：第 0 代阈值 700 → 2 万。请求内的临时对象（ORM 行、字典）多半由引用计数当场释放，阈值小时请求进行中反复触发
    # 第 0/1 代回收，把仍在用的临时对象晋升到第 2 代，几个请求就触发一次全量回收（组合视图实测每次 70～80ms，正是 P95 尖刺）
    threshold = gc.get_threshold()
    gc.set_threshold(GC_GEN0_THRESHOLD, *threshold[1:])
    yield
    gc.set_threshold(*threshold)
    gc.unfreeze()
    if follower:
        follower.cancel()


# 默认所有接口都要登录（authenticate 内有公开接口白名单），各路由再按角色和项目成员检查；
# 生产环境不开放接口文档
app = FastAPI(
    title="安全咨询 Agent 平台", version="0.1.0", lifespan=lifespan,
    dependencies=[Depends(authenticate), Depends(reject_control_chars)],
    docs_url=None if _settings.is_prod else "/docs",
    redoc_url=None,
    openapi_url=None if _settings.is_prod else "/openapi.json",
)
# 422 不回显请求原文（口令、客户原文），见 core/errors.py
app.add_exception_handler(RequestValidationError, validation_error_handler)
# 超出数据库列范围的输入按 422 处理（渗透测试 M5 ⑦）
app.add_exception_handler(OverflowError, out_of_range_handler)
app.add_exception_handler(DataError, out_of_range_handler)
# 未被接口捕获的业务异常按其状态码返回，不变成 500（A196，core/errors.py ServiceError）
app.add_exception_handler(ServiceError, service_error_handler)
# 审计记录来源地址（core/audit.py）
app.add_middleware(core_audit.ClientIPMiddleware)
app.add_middleware(MetricsMiddleware)  # 只记路由模板、方法、状态码和耗时（core/metrics.py）
app.add_middleware(ETagMiddleware)  # 六期 A251：GET /api/ 的 JSON 带 ETag，未变回 304（core/etag.py）


class NoSniffMiddleware:
    """纯 ASGI 中间件：所有响应带 X-Content-Type-Options: nosniff（#1388，直连 8000 端口时 ZAP 低危）。
    经前端 nginx 访问时 nginx 也加同名头，app.inc 用 proxy_hide_header 隐藏上游这份，不重复。"""

    def __init__(self, app) -> None:  # noqa: ANN001
        self.app = app

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_header(message) -> None:  # noqa: ANN001
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"x-content-type-options"]
                message = {**message, "headers": [*headers, (b"x-content-type-options", b"nosniff")]}
            await send(message)

        await self.app(scope, receive, send_with_header)


app.add_middleware(NoSniffMiddleware)  # 最外层，异常处理器、404、401 的响应也带上
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(projects.router)
app.include_router(portfolio.router)
app.include_router(indicators.router)
app.include_router(panorama.router)
app.include_router(cockpit.router)
app.include_router(timeline_api.router)
app.include_router(presence_api.router)
app.include_router(deletions.router)
app.include_router(evidence.router)
app.include_router(cards.router)
app.include_router(deliverables.router)
app.include_router(assist.router)
app.include_router(runs.router)
app.include_router(quality.router)
app.include_router(quality.batch_router)   # 四期 A26 D3 批量签
app.include_router(revision_mining_api.router)
app.include_router(revision_features_api.router)
app.include_router(extraction_api.router)
app.include_router(ask_now_api.router)
app.include_router(chat.router)
app.include_router(audit.router)
app.include_router(audit.chain_router)
app.include_router(admin.router)
app.include_router(agents.router)
app.include_router(conversations.router)
app.include_router(directory.router)
app.include_router(kb.router)
app.include_router(kb_items.router)
app.include_router(kb_batches.router)
app.include_router(kb_poison_api.router)   # 四期 B42 投毒处置
app.include_router(kb_gaps_api.router)   # 五期 B45 缺口萃取题、征集卡
app.include_router(kb_health.router)
app.include_router(kb_feedback.router)
app.include_router(kb_panorama.router)   # 六期 A141 知识全景
app.include_router(kb_products.router)   # 六期 #1751 知识中心 › 产品页
app.include_router(search_api.router)   # 六期 #1432 全局搜索
app.include_router(quality_incidents.router)
app.include_router(agent_md_api.router)
app.include_router(kb_sources.router)
app.include_router(tasks.router)
app.include_router(settings_rules.router)
app.include_router(expert_bench.router)
app.include_router(survey.router)
app.include_router(survey_prep_api.router)
app.include_router(survey_qedit_api.router)
app.include_router(stages_api.router)
app.include_router(customizations_api.router)
app.include_router(requirements_api.router)
app.include_router(meetings_api.router)
app.include_router(closing_report_api.router)
app.include_router(slides_qa_api.router)
app.include_router(materials_api.router)
app.include_router(kickoff_pack_api.router)
app.include_router(retro_api.router)
app.include_router(pm_line_api.router)
app.include_router(docs_export_api.router)
app.include_router(plan_mandays_api.router)
app.include_router(d4_midterm_api.router)
app.include_router(plan_d5d7_api.router)
app.include_router(profile_api.router)
app.include_router(facts_api.router)
app.include_router(deliverable_files_api.router)
app.include_router(policy_pack_api.router)
app.include_router(rework_api.router)
app.include_router(intake_api.router)
app.include_router(consultant_aids.router)
app.include_router(component_return.router)
app.include_router(acceptance_check_api.router)
app.include_router(client_docs_api.router)
app.include_router(doc_templates_api.router)
app.include_router(comments_api.router)
app.include_router(disposal_api.router)
app.include_router(client_requests_api.router)
app.include_router(client_files_api.router)
app.include_router(unified_import_api.router)
app.include_router(practice_api.router)
app.include_router(client_errors_api.router)
app.include_router(client_perf_api.router)
app.include_router(notifications_api.router)
app.include_router(model_status_api.router)
app.include_router(voice_api.router)
app.include_router(mid_basis_api.router)
app.include_router(research_api.router)
app.include_router(collect_api.router)
app.include_router(research_api.today_router)   # E7 今日场次
app.include_router(proxy_api.router)   # 六期 #1767 代理期
