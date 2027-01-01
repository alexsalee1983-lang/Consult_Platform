from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"   # dev 开发 / test 测试机 / prod 生产
    database_url: str = "postgresql+psycopg://consult:consult@postgres:5432/consult"
    # 知识区数据库（M5 ③，决策记录 2026-11-09）：单独的库、单独的账号，只放 kb_ 开头的表；
    # 留空表示与 DATABASE_URL 同库（本地开发、单元测试），生产必须分库（启动自检会拒绝）。
    kb_database_url: str = ""
    redis_url: str = "redis://redis:6379/0"

    # 对象存储（S3 接口，一期为自建 MinIO）；留空表示未启用（本地开发、单元测试）。
    # 项目区与知识区分桶（架构设计第三节），桶默认开启服务端加密。
    minio_endpoint: str = ""
    minio_access_key: str = ""
    minio_secret_key: str = ""
    # 对象存储根账号名（只用名字核对后端没有用根账号连接，口令不给后端；三期 G1 最小权限）
    minio_root_user: str = ""
    minio_secure: bool = False
    minio_bucket_project: str = "project-area"
    minio_bucket_knowledge: str = "knowledge-area"

    # 公司私有化部署的白名单大模型，OpenAI 兼容接口。留空时平台用演示回复，便于先跑通流程。
    # 一期测试用公司内部离线部署的 DeepSeek V4.1 Flash，三个能力档先都指向它；
    # 模型 ID 以模型平台接口说明为准，拿到后只改 .env。
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model_reasoning: str = "deepseek-v4.1-flash"
    llm_model_standard: str = "deepseek-v4.1-flash"
    llm_model_light: str = "deepseek-v4.1-flash"
    # 模型目录 v1（三期 G2）：留空 = 照旧按上面三个变量单模型调用；填 YAML/JSON 文件路径或一段 JSON 时
    # 按目录选首选和备选模型，评审、知识审核、仲裁强制与生成方不同家族（app/services/model_catalog.py）
    llm_model_catalog: str = ""
    llm_connect_timeout_seconds: float = 5        # 建立连接超时
    llm_timeout_seconds: int = 120                # 等待模型回复（非流式整体 / 流式两段输出之间）的超时
    llm_call_deadline_seconds: float = 300        # #2142 单次请求墙钟总时限（非流式到读完、流式到开始输出；0 = 关），慢速吐字也会截断
    llm_total_deadline_seconds: float = 600       # #2343 一次 complete()/stream() 的整体截止（含重试、备选、续写、流式输出；0 = 关），短于任务限时 900
    llm_max_retries: int = 2                      # 连接失败、超时、429、5xx 时重试次数（流式只在开始输出前重试）
    llm_retry_backoff_seconds: float = 1.0        # 指数退避基数：1s、2s、4s……
    llm_rate_limit_cooldown_seconds: float = 30   # #2517 429 后知识后台调用的共享冷却秒数（取它与 Retry-After 的较大值，最多 300；0 = 关）
    llm_max_concurrency: int = 0                  # 四期 A31⑪：同时在途的模型调用上限（0 = 不限），满了按 对话>交付链>知识后台 排队
    llm_queue_alert: int = 20                     # 六期 #922：网关排队数达到这个数，给系统管理员出“网关排队超过阈值”卡
    llm_queue_alert_seconds: int = 120            # 六期 #922：最久的排队调用等了这么多秒，也出卡
    api_p95_alert_ms: int = 1000                  # #2043：运行状况“接口 p95 · 近 24 小时”告警线（毫秒），超过的小时标红
    llm_max_continuations: int = 3                # 输出被截断（finish_reason=length）时最多续写几次，仍不完整按失败处理
    llm_health_ttl_seconds: int = 30              # 模型可用性检查结果缓存时间
    # 自动假名化：把项目卡中登记的客户名、人名、系统名替换成占位符再发给模型，回复里再换回来。
    # 模型为公司私有化部署，默认关闭；以后接入云端模型时，标准保护必须开启（决策记录 2026-11-07）。
    llm_pseudonymize: bool = False
    # 外部模型（公司外部的云端服务，如 DeepSeek 官方 API）。决策记录 2026-11-08：只允许在开发和测试环境、
    # 只处理虚拟客户数据时使用。开启后：严格保护项目一律拒绝调用；自动假名化强制开启；审计标记 external；
    # 界面提示“勿输入真实客户信息”；生产环境（APP_ENV=prod）开启则拒绝启动。
    llm_external: bool = False
    # 六期 #2497 私有模型联网搜索两步法（决策记录 2026-12-30）：默认关；模型方接口确认前只挂空实现。
    # 开搜索只经 gateway.web_search()（知识侧 / 交付侧第一步，只带公开问题）；带项目上下文的调用恒关。
    llm_web_search: bool = False
    llm_web_search_domains: str = ""   # 知识侧官方域名白名单，逗号分隔（随模型方能力；空 = 不限定）
    # 登录免动态码（决策记录 2026-12-03，负责人：“只是在试用期上面关掉”）：只在试用机打开，测试机与生产保持双因素。
    # 开启后登录只验口令（锁定、口令策略、CSRF、会话照常），每次登录审计带 totp_skipped；APP_ENV=prod 时开启则拒绝启动。
    login_totp_disabled: bool = False
    # 对话里 Agent 自主调用工具（二期 A7，function calling；负责人 11-16：公司模型支持工具调用）。
    # 关掉时退回提问前检索注入；每次提问最多 llm_tool_max_rounds 轮工具调用，之后要求模型直接答复。
    llm_tool_calling: bool = True
    llm_tool_max_rounds: int = 4
    llm_tool_max_calls: int = 8       # 每次提问最多执行几次工具调用，超过的回错误说明并要求直接答复
    llm_model_tools: str = ""
    kb_signoff_owners: str = "SOC:zj1,IRE:zj2"  # #857：槽位认可、12 统一域复核派给谁（产品:用户名，逗号分隔）
    # 我的任务（三期 B17②）：分数 = (1 + 影响权重 × 影响) × (1 + 不确定度权重 × 不确定度)；超出每日额度的折叠。
    tasks_impact_weight: float = 1.0
    tasks_uncertainty_weight: float = 2.0
    tasks_daily_quota: int = 20         # 对话带工具时用的模型；空为按 Agent 等级选（工具调用不稳的轻量模型可换掉）
    tasks_knowledge_cap: int = 20       # 五期 A84：每人知识任务卡按排序值只显示前 N 张，其余排队由平台按序派发
    tasks_expert_week_minutes: int = 960  # 六期 A97：知识专家每周可用工时上限（分钟；负责人 2026-12-06 定每周 16 小时），超出的知识卡排队
    push_poll_seconds: float = 2.0      # 六期 A198：推送通道每个进程查一次变更快照的间隔（秒）；多进程各查各的，以库为准
    push_heartbeat_seconds: float = 15.0  # 推送通道心跳（秒），同时复核会话是否还在
    push_stream_seconds: float = 300.0  # 一条推送连接最长保持（秒），到时断开由浏览器自动重连
    tasks_store_ttl_seconds: int = 600  # 六期 A195：“我的任务”待办表兜底时长（秒），超过即重算；worker 也按它定时全量刷新
    tasks_read_stale: bool = True       # #1998：读请求遇到过期的来源不当场重算，先给旧数据（标“刷新中”）并排 tasks.refresh；从没算过的来源仍当场算
    tasks_summary_cache_seconds: int = 60  # #1998：排序结果按人缓存的最长秒数（依赖表版本号变了即失效；提醒阶段等随时间变的按它兜底）

    # 向量服务（OpenAI 兼容 /embeddings），同样只经网关调用。决策记录 2026-11-08：公司模型平台的 embedding
    # 接口就绪前，用 CPU 上的小型中文向量模型（docker compose 的 embed 服务）；就绪后只改这里并重新向量化。
    # 留空表示不启用向量检索，知识检索只用全文检索。维度必须与数据库向量列一致（迁移 0014：512）。
    embed_base_url: str = ""
    embed_api_key: str = ""
    embed_model: str = "BAAI/bge-small-zh-v1.5"
    embed_batch_size: int = 32
    # 向量检索的相似度下限（余弦相似度，0～1）：向量检索总会返回“最近的”切片，哪怕毫不相关，
    # 所以只有向量命中、全文没命中的结果，相似度低于下限就丢掉。依据查询更严，避免把弱相关条款当依据引用。
    # 默认值按 bge-small-zh-v1.5 的经验取，S2 评测（scripts/kb_eval.py）后校准。
    kb_vector_min_similarity: float = 0.5
    # 依据查询门槛：示范评测（加“标题 + 摘要”前缀后）正例最低 0.5019、负例最高 0.4486，取空隙里偏严的 0.48，
    # 两侧各留约 0.02～0.03。0.55 会误杀正例（B005），0.5 离正例只差 0.002。正式评测题扩充后重新校准。
    kb_basis_min_similarity: float = 0.48
    # 公开资料单人发布（决策记录 2026-11-13）：开启后，来源为公开资料、无需去标识的版本可由作者本人完成两项审核
    # （须同时持有知识专家、知识管理员角色），发布后标记“单人发布”，等其他知识专家补复审。项目回流等其他来源不适用。
    kb_single_reviewer_public: bool = False
    kb_poison_uploads_per_hour: int = 20      # 四期 B42 第⑤层：每人每小时投料上限，超过拒收并推卡给负责人
    kb_parse_max_mb: int = Field(20, ge=1, le=50)   # #921：投料单文件上限（MB），不超过 nginx 的 50MB，超过启动报错
    kb_ocr_enabled: bool = True               # 四期 A50：扫描件、图片本地离线文字识别（Tesseract）；引擎缺失时退回拒收
    kb_ocr_langs: str = "chi_sim+chi_tra+eng+fra+por+tha+vie+ind+msa"
    kb_ocr_primary_langs: str = "chi_sim+eng"  # 五期 #701：先用主语种，置信度不够再回退全语种
    kb_ocr_min_confidence: float = 70.0       # 平均置信度低于此值不进自动发布，转人工核对
    kb_deid_auto_pass: bool = True            # 六期 B52：去标识结论干净（通过/低、无人工项）自动通过，只推例外卡
    kb_deid_sample_rate: float = 0.2          # 六期 B52：干净的也按此比例抽检留人工确认（负责人 2026-12-05“按建议”：20%）
    kb_deid_sample_keep_days: int = 7          # 抽中件原件最多留几天，超时按机器结论通过并删原件（负责人 2026-12-05）
    kb_intake_auto_draft: bool = True        # 六期 B52②：去标识通过后知识建设与萃取 Agent 自动拆条目建草稿（不提交、不发布）
    # 起草引用校验（二期 B8）：解读、映射、案例、异议应答引用的“文件 + 条款号”在库里找不到依据原文时不能提交审核。
    # 关掉只显示“待核”、不拦提交（例如依据原文还没切条入库的过渡期）。
    kb_citation_gate: bool = True
    # 四期 B28①：知识条目可选的语种与辖区（逗号分隔，app/kb/multilang.py）。辖区默认含负责人 2026-11-16 定的
    # 7 个非洲国家（埃及、科特迪瓦、塞内加尔、南非、安哥拉、埃塞俄比亚、尼日利亚）和港、澳、泰、印尼、越、新、马
    kb_languages: str = "zh,zh-Hant,en,fr,pt,ar,th,id,vi,ms,am"
    kb_jurisdictions: str = "CN,HK,MO,TH,ID,VN,SG,MY,EG,CI,SN,ZA,AO,ET,NG"
    # 三期 F4 最小版：改稿差异转候选（app/project/revision_mining.py）。只在测试机、试用机虚拟数据上开；生产环境一律不生效
    f4_revision_mining: bool = False
    # 五期 B46 工作痕迹静默萃取（app/project/silent_mining.py）：每月归纳成候选做法，复用 F4 萃取问题派给专家；
    # 须与 F4_REVISION_MINING 同开，默认关，生产一律不生效
    silent_mining: bool = False
    # 六期 B49 当下一问（app/project/ask_now.py）：每人每周最多问几题（规则配置），跟 SILENT_MINING 同开
    ask_now_weekly_cap: int = 3
    # 依据原文自动核验发布（二期 B10，决策记录 2026-11-15）：kb-source-publish 核验通过的 SRC 由平台自动发布，
    # 每批按比例随机抽检；最近 20 次抽检不通过率超过上限时暂停自动发布、全部转人工审核，直到抽检恢复。
    kb_src_auto_publish: bool = True
    # 三期 B20：每批抽检量按统计抽样（超几何零接收）算，下面两个比例只作兜底下限；停止规则攒满 20 个样本才启用
    kb_sample_defect_max: float = 0.1
    kb_sample_confidence: float = 0.8
    kb_sample_rate_src: float = 0.0
    kb_sample_rate_src_partial: float = 0.4   # 有条款被机密级检测退回的那几份（负责人 2026-11-16）
    kb_sample_fail_max: float = 0.1
    # #2347 拍板 1 = B：停止规则触发且不通过集中在少数批次时按批次撤回（最多撤几批），不整类暂停
    kb_sample_batch_withdraw: bool = True
    kb_sample_withdraw_batches: int = 2
    # 六期 #1173 分层抽检：依据原文（auto_review=platform）的抽检交知识审核 Agent（默认关，测试 / 试用环境开）
    kb_sample_agent_src: bool = False
    kb_sample_agent_calibrate_rate: float = 0.1   # Agent 下了结论的按此比例留给知识专家复核（校准）
    kb_sample_agent_accuracy_min: float = 0.9     # 校准一致率低于此值自动退回全人工抽检
    # 四期 E3① 答案池：自动确认的事实按此比例随机进人工抽检队列；自适应调比由 F5（#473）替换 survey.spot_rate()
    survey_spot_rate: float = 0.1
    # 五期 A67 卡片上限与抽检：每份交付件最多同时出几张待处理卡，超出的可自动处理卡按推荐自动处理，按比例进抽检
    card_cap: int = 5
    card_spot_rate: float = 0.2
    # 五期 B32 专家校准（app/services/calibration.py）：按类别算专家与 Agent 判断的 Cohen's kappa，配对数够时
    # kappa ≥ OK 的类别抽检比例乘 RELAX，< LOW 的乘 TIGHTEN（封顶 1）；GOLDEN_PATH 为黄金样例基线标签 YAML（私有资料仓）
    calibration_kappa_ok: float = 0.6
    calibration_kappa_low: float = 0.4
    calibration_min_pairs: int = 20
    calibration_relax: float = 0.5
    calibration_tighten: float = 2.0
    calibration_golden_path: str = ""
    # 知识审核 Agent（二期 B11，二期开发计划第十二节第二级）：公开资料的解读、映射、方法和只含公开资料的案例、异议应答，
    # 提交后由程序规则 + 知识审核 Agent（经网关）逐项检查，全部通过的自动发布并按比例抽检，存疑的进人工队列。
    # 最近 20 次抽检不通过率超过 KB_SAMPLE_FAIL_MAX 时暂停；超过一半时抽检比例加倍。
    kb_agent_auto_publish: bool = True
    # 六期 G3（#1239，总成第六节第 7 步）：知识审核两家模型各审一遍（第二家避开第一家的家族），两家都通过才自动发布；
    # 一家通过一家存疑出裁决卡（知识专家“我的任务”里归“裁决冲突”）。关掉回到单模型审核。
    kb_dual_review: bool = True
    # #1927 后台任务分道：这些种类走长任务道（worker 单独一个线程领取），其余走日常道，长任务占槽时日常任务照常执行；
    # 长任务超过 JOB_LONG_TIMEOUT_SECONDS 秒即结束并记失败（last_error=JobTimeout，不重试、不续租）。
    job_long_kinds: str = "eval_gate.run,kb.batch_eval,kb.trial_calibration"
    job_long_timeout_seconds: int = 7200
    # #2142 限时：日常道、补全道、批量道所有种类超过 JOB_SHORT_TIMEOUT_SECONDS 秒即判失败（JobTimeout，不重试），
    # 释放槽位并写审计，卡住的任务不再堵死队列；0 = 关。JOB_TIMEOUT_OVERRIDES 按“种类=秒,…”单独设时限（0 = 该种类不限）。
    job_short_timeout_seconds: int = 900
    job_timeout_overrides: str = ""
    # #2343：超时后仍不结束的处理器线程（僵死线程）达到这个数，worker 停止领取并退出，由 compose restart 拉起（0 = 不自退）
    job_orphan_max: int = 3
    # #2106 知识补全道：这些种类（Agent 从原件补全 SRC 元数据）由 worker 另起 JOB_FILL_WORKERS 个线程并行领取，
    # 不占日常道；单线程约 20 份/小时，默认 10 个约 200 份/小时、24 小时可消化 4419 条在审 SRC；同时在途的模型调用仍受
    # LLM_MAX_CONCURRENCY 约束（知识后台优先级最低），自动发布照常受抽检与暂停约束。设 0 回到日常道串行。
    job_fill_kinds: str = "kb.source_fill"
    job_fill_workers: int = 10
    # #2110 批量道：这些批量回扫种类（单条几分钟模型调用）由 worker 另开 JOB_BULK_WORKERS 个线程并发领取，不堵日常道；
    # 并发数按私有化模型可用并发调（同时受 LLM_MAX_CONCURRENCY 限制），0 = 不开批量道、仍走日常道。
    job_bulk_kinds: str = "kb.evidence_fill"
    job_bulk_workers: int = 3
    # 六期 G3（#1239，红线 2“采集初筛在平台内经网关进行”）：采集机回传批次核对通过后、出入库清单前，交知识采集 Agent 初筛，
    # 判“丢弃”的不入库；没接模型或出错时全部放行（app/kb/collector_screen.py）。
    kb_collector_screen: bool = True
    kb_sample_rate_agent: float = 0.1                  # #1275：负责人 12-11 同意 Agent 先审、按一成抽样转人工
    # 五期 A94 批量草稿初审：公开资料的模板、制度母版（TPL / POL；公开 BMK 12-11 起、公开常见坑 PIT 12-20 起按第二级自动发布，#1848）提交后由知识审核 Agent
    # 只出初审意见，未见问题的由知识专家成批认可。打开后这四类按第二级自动发布、照常抽检（扩大决策记录 2026-11-15 ①的范围，
    # 须负责人同意后才打开）。#1275：负责人 2026-12-11 同意方法层改为 Agent 先审，默认打开；practice / golden 仍须专家认可。
    kb_prereview_auto_publish: bool = True
    # 六期 #2506（拆自 #2504，负责人 12-31“加速修复”）：公开、来源在官方白名单内的依据原文 SRC 交知识审核 Agent，
    # 程序规则（prereview.src_failures）全过才调模型，通过进候选（依据层影子期）；关掉回到只出平台初审意见、等专家认可。
    kb_src_agent_review: bool = True
    # 候选影子期（三期 B24①）：B10、B11 自动发布通过的版本先落 candidate，只供评测和影子检索，交付侧检索仍用旧的已发布版本；
    # 满 KB_CANDIDATE_DAYS 天且抽检没有判不通过的，每日计划任务自动晋级为 published。关掉回到自动发布直接 published。
    # 四期 B43 收录标准与判定（app/kb/intake_criteria.py）：知识审核 Agent 按 6 条收录标准给四种判定之一。
    # 关（默认）：判定只记录，非“收录”的一律不自动发布、转人工；开：评测达标后由负责人打开，“不收 / 合并为印证 / 退回补充”
    # 由平台直接退回，不再等人，Agent 漏答收录标准或类型问题的也不算“收录”。
    kb_intake_verdict_live: bool = False
    # 四期 B43 公开资料合规关自动为主（app/kb/compliance_auto.py，负责人 2026-11-27“1可以”）：程序规则 + 知识审核 Agent
    # 判合规，通过的平台记合规审核通过并按比例抽检；去标识没过、来源不在白名单、疑似投毒、抽检差错超门槛等例外才留给知识管理员。
    kb_compliance_auto: bool = True
    # 六期 #744：引不到条款的条目经知识审核 Agent 按控制项清单判断挂接（app/kb/control_link.py）。打开后 worker 每天排
    # 分批任务 kb.control_link_agent；默认关：存量回填要调大量模型，试用机打开前先告知负责人。
    kb_control_link_agent: bool = False
    kb_sample_rate_compliance: float = 0.1
    kb_candidate_shadow: bool = True
    kb_candidate_days: int = 7
    # #2496（负责人 2026-12-30“同意”）：依据层（SRC、REF、ENF，已由独立家族 Agent 抽检，#2308）候选影子期单独配置，默认 1 天；
    # 方法层、实践层等仍按 KB_CANDIDATE_DAYS；依据层取两者较小值（只缩短不延长，KB_CANDIDATE_DAYS=0 时仍为 0）。出问题按批次撤回（#2347），不放宽抽检闸门。
    kb_candidate_days_basis: int = 1
    # 知识入库流水线（#1222，app/kb/ingest_run.py）：worker 每日扫 KB_INGEST_DIR 下的回传批次目录，以 KB_INGEST_USER 跑
    # kb-ingest-run；两项都配了才跑。题集默认同回归评测门；比上一批下降超过 DROP_MAX 或低于 KB_EVAL_MIN_ACCURACY 整批撤回
    kb_ingest_dir: str = ""
    kb_ingest_user: str = ""
    # #1928 回传即排：worker 每隔多少秒扫一次 KB_INGEST_DIR，见到新批次就排 kb.ingest_run（不等每日）
    kb_ingest_scan_seconds: int = 900
    kb_ingest_eval_questions: str = ""
    kb_ingest_eval_drop_max: float = 0.0
    # 有无知识库对比评测（二期 B1 补充）：kb-eval --compare 用知识库的准确率达标线；开启门禁时最近一次对比评测
    # 未达标就暂停自动发布（B10、B11 两级），直到再跑一次达标
    kb_eval_min_accuracy: float = 0.9
    kb_eval_gate: bool = True
    # 五期 F7 回归评测门（app/services/eval_gate.py）：模型、检索参数在页面改动先跑平台回归评测（Agent 评测每题 3 轮多数判定
    # + 依据查询评测），不低于上一基线才生效；Agent md、产品配置随部署变更时 worker 自动补跑，退化即把 Agent 切回基线版本并记 F3 台账。
    # 评测以 regression_gate_as 账号的权限跑；评测集留空用平台回归样例 knowledge/eval/agents 与 knowledge/eval/samples.yaml
    regression_gate: bool = False
    regression_gate_as: str = ""
    regression_gate_rounds: int = 3
    regression_gate_agents: str = ""
    regression_gate_kb: str = ""
    # #1213：每次结论落一份指标摘要文件（题号、通过与否、命中类别，不含原文）；留空写系统临时目录 eval_gate_summary.json
    regression_gate_summary: str = ""
    # 知识批次页（三期 B18）发起 kb-import、kb-eval 时，资料目录和题目文件只能在这个目录下（后端容器里的只读挂载）
    kb_batch_dir: str = "/srv/knowledge/downloads"
    # 章节级装配评测集（A24 格式，逗号分隔的文件或目录，目录取其中 *.yaml），B45 缺口分流按它倒推需要日期；
    # 留空用平台回归样例 knowledge/eval/assembly_samples.yaml。真实评测集在私有资料仓，部署机指到 /srv/knowledge/downloads 下
    kb_assembly_evalsets: str = ""
    # 四格可写率目标（B70 对账口径，六期 #914 由原就绪度目标改名）：如 "SOC·银行=0.7,IRE·电力=0.6"；没配的格看板显示“未校准”
    kb_writable_targets: str = ""
    # 四期 B41 缺口闭环：一批回传导入后正文率（正文页 ÷ 非栏目页文件）低于此值或入库数为 0 推入库报警卡给知识管理员
    kb_body_rate_min: float = 0.5
    # 来源推荐 Agent 命中率（推荐的网址最终采到 ÷ 已有结果的推荐）低于此值、且样本不少于下一项时自动停用（近 90 天）
    kb_recommend_min_hit: float = 0.3
    kb_recommend_min_samples: int = 10

    # 重排服务（/rerank，交叉编码模型，决策记录 2026-11-11），同样只经网关调用。留空表示不启用：检索只用 RRF 排序，
    # 依据查询退回上面的余弦相似度门槛。docker compose 默认指向 rerank 服务（tools/rerank）。
    rerank_base_url: str = ""
    rerank_api_key: str = ""
    rerank_model: str = "BAAI/bge-reranker-v2-m3-int8"   # int8 量化版（决策记录 11-11 补充）
    # 外部重排服务（如硅基流动 Qwen3-Reranker，决策记录 2026-11-14）：与 LLM_EXTERNAL 同样只允许开发和测试环境、只处理
    # 虚拟客户数据；查询和知识片段原样发出（片段已去标识，查询先过机密级检测），不做假名化。生产环境开启即拒绝启动。
    rerank_external: bool = False
    # 送去重排的候选片段数（RRF 融合后的前 N 个）和每个片段的字数上限。CPU 上重排耗时大致与“个数 × 字数”成正比。
    kb_rerank_candidates: int = 20   # 决策记录 2026-11-16：评测 85% 未达标，回调到 20（11-13 曾为 10）
    kb_rerank_max_chars: int = 300
    # 依据查询门槛（重排分数，0～1，sigmoid 后）：启用重排时取代 KB_BASIS_MIN_SIMILARITY。初值按开发电脑上的
    # 示范评测：正例最低 0.14（B004），该查不到的题最高 0.001，取 0.05。已定（决策记录 2026-11-20）；生产换向量或重排模型后重新校准。
    kb_basis_min_rerank: float = 0.05
    # 交付流程自动推进（二期 C5，app/project/autoflow.py）：自动发起交付链、自动评审、门禁通过自动提交签署
    auto_flow: bool = True
    early_start_escalate_days: int = 30     # 四期 A32：先行启动满这么多天合同仍未签，升级提醒部门负责人（业务负责人）
    auto_run_quiet_hours: float = 2       # 最近一条证据之后这么久没有新证据才自动发起交付链
    # 判断数据埋点（顾问改 Agent 稿的幅度、确认卡选择）：只记计数和类别；等法务意见，默认关（决策记录 2026-11-18）
    judgment_capture: bool = False
    auto_review_idle_hours: float = 24    # 顾问最后一次修改之后这么久没再改才自动评审
    # 门禁通过后自动提交签署的交付件（自主度 L3）；不在其中的为 L2，由顾问看过标出的问题后提交（决策记录 2026-11-18）
    auto_submit_deliverables: str = "D2,D6,D8"   # 五期 A54：D1 改为顾问手动提交
    # 四期 A26（负责人 2026-11-25）：机械问题一键修订最多自动修几轮，超出转人工
    revise_max_rounds: int = 2
    # 写签分离豁免的交付件（对内件，起草人 / 最后修改人也能签）；其余对客户交付件阻断
    sign_separation_exempt: str = "D3"
    # 门禁 0 问题时“核对与签署合并”、项目经理可批量签的交付件
    merged_sign_deliverables: str = "D3"
    # 五期 A21：基线交付包项目（虚拟项目代号，逗号分隔）；依据变化时自动出增量版 / 更正版，见 app/project/basis_lock.py
    baseline_projects: str = "SOC-BASE,IRE-BASE"
    # 普通检索的重排分数下限：只挡掉趋近 0 分的无关结果（测试 #34：该查不到的 S011 得分 0.0003～0.0008）。
    # 比依据查询宽得多，宁可多给几条弱相关的；已定（决策记录 2026-11-20）；与 KB_BASIS_MIN_RERANK 一起，生产换向量或重排模型后重新校准。
    kb_search_min_rerank: float = 0.005

    seed_demo_data: bool = True

    # Agent md 目录（01_公共规范.md、roles/*.md）。留空时依次找 /srv/agents（镜像内）和仓库根目录的 agents/。
    # 测试机可把仓库的 agents/ 只读挂载到容器里，md 改了不用重建镜像，运行时会自动重新加载。
    agents_dir: str = ""
    # 服务产品与模块配置的上级目录（下有 products/、modules/，二期 A1）。留空时依次找 /srv（镜像内）和仓库根目录。
    catalog_dir: str = ""
    agent_history_chars: int = 24_000   # 多轮对话时随请求带上的历史消息总字数上限（从最近往前取）

    # 交付件 Word 导出模板（.docx 文件路径，决策记录 2026-11-10）。留空用内置默认模板；部署后管理员把公司模板放到
    # 部署机上（如 /srv/templates/deliverable.docx，只读挂载进容器）并在 .env 里配置，不需要改代码。
    # 配置了但文件不存在时拒绝导出，不退回默认模板。
    export_template: str = ""
    # PPT 导出模板（二期 A9，app/project/export_pptx.py）：同上，不配用内置 16:9 空白模板，配了打不开拒绝导出
    export_template_pptx: str = ""

    # 运行指标端口（core/metrics.py，docs/监控.md）：容器里设 9100，只在 docker 内部网络；0 = 不开
    metrics_port: int = 0
    # 六期 G12（BS29）：平台内“运行状况”读 Prometheus 正在触发的告警（内部网络，compose 里为 http://prometheus:9090）；
    # 留空 = 没开 monitoring，页面提示未接入
    prometheus_url: str = ""
    # ---- 备份（scripts/backup.sh 读同一个 .env 值）----
    # 备份保留天数：超过的备份自动删除；删除记录据此写明“备份中的副本最迟清除日”（完成日 + 天数）。
    backup_keep_days: int = 30
    # 六期 B78（X21）：知识健康总览默认组合“产品 × 行业 × 地域”，业务负责人在平台设置（规则与阈值）里改；
    # 留空取 knowledge/controls/health_rules_v1.yaml 的 reconcile.default_combo（r1：SOC × 银行 × 中国大陆）
    kb_health_default_combo: str = ""

    # ---- 登录与会话 ----
    session_backend: str = "redis"          # redis；memory 只用于单元测试，生产环境拒绝启动
    session_idle_minutes: int = 30          # 无操作超时
    session_absolute_hours: int = 12        # 登录后最长有效期，到期必须重新登录
    cookie_secure: bool = True              # 只经 HTTPS 发送 Cookie；测试机走 HTTP 时在 .env 里关闭
    login_max_failures: int = 5             # 连续失败次数达到后锁定
    login_lock_minutes: int = 15
    password_min_length: int = 12
    password_max_age_days: int = 180        # 口令有效期（等保自查 ②d），到期登录后只能改口令；0 = 不限
    inactive_account_days: int = 90         # 超过这么多天没登录的账号由 worker 每天自动停用（系统管理员只标出），0 关闭

    # 第一个管理员：库里还没有任何用户时，启动时按这里创建一次。也可以用命令行创建：
    #   python -m app.cli create-user --username <名字>
    # 不设默认值；创建后应从 .env 删除口令。
    bootstrap_admin_username: str = ""
    bootstrap_admin_password: str = ""
    bootstrap_admin_totp_secret: str = ""

    # 测试账号：只在 APP_ENV=dev/test 时创建，供冒烟测试和测试助手使用；生产环境配置了就拒绝启动。
    test_account_username: str = ""
    test_account_password: str = ""
    test_account_totp_secret: str = ""
    # 角色测试种子账号（六期 #1855）：知识管理员、业务负责人，只在 APP_ENV=dev/test 时创建并直接种好角色（不走审批）；
    # 生产环境配置了就拒绝启动。测试要用这两种身份就用它们，不准改库授角色。
    test_kb_admin_username: str = ""
    test_kb_admin_password: str = ""
    test_kb_admin_totp_secret: str = ""
    test_lead_username: str = ""
    test_lead_password: str = ""
    test_lead_totp_secret: str = ""
    # 第二位业务负责人（#1934）：处置终确认须由发起人以外的业务负责人确认
    test_lead2_username: str = ""
    test_lead2_password: str = ""
    test_lead2_totp_secret: str = ""

    # TOTP 密钥加密存储（core/secretbox.py）：编号:base64(32 字节)，逗号分隔，第一把加密、其余只解密；生产必须配置
    totp_keys: str = ""

    @property
    def is_prod(self) -> bool:
        return self.app_env == "prod"


@lru_cache
def get_settings() -> Settings:
    return Settings()
