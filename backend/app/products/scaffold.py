"""六期 A19 产品工厂第二刀：product-new 脚手架（docs/产品工厂范围稿.md 3.2）。

生成 status: draft 的产品配置骨架（D1～D8、通用链、输出包）和合同检查、调研题库、虚拟客户素材三个占位文件，
只写新文件、从不覆盖。占位文件带 PLACEHOLDER 标记，就绪自检（readiness.py）把带标记的文件当作“还缺”。
按必要性阶梯，不自动改 app/kb/meta.py（代码）和 agents/*.md（须负责人同意），只在 MANUAL 里列成手工清单。
"""
from __future__ import annotations

from pathlib import Path
from string import Template

from ..kb import meta
from . import config

PLACEHOLDER = "产品工厂占位"
MANUAL = (
    "app/kb/meta.py 的 PRODUCTS 登记代号（同步 agents/01_公共规范.md 第 7 节）——代码改动，走 PR",
    "agents/roles/*.md 里已有“## 产品：”段的角色各加“## 产品：$code”段——须负责人同意",
    "knowledge/controls/v0.yaml 加 product: $code 的控制项与检查点，domains 加本产品评估域（与 baseline.domains 一致）",
    "products/$stem.yaml 补 baseline（评估域、框架）、大纲、链步骤指令、槽位与门禁；上线时 status 改 ready（负责人审批）",
    "运行层配置 KB_SIGNOFF_OWNERS、KB_WRITABLE_TARGETS、BASELINE_PROJECTS 加本产品（部署机 .env）",
)

_PRODUCT = Template("""\
# $name（六期 A19 product-new 生成的骨架，$PLACEHOLDER：status 为 draft，不出现在立项弹窗）
# 格式见 docs/接口约定.md 第二节。资质边界：只做差距分析、符合性初判、整改建议，不出具测评、密评或认证结论。
# 补齐顺序：baseline → deliverables 大纲 → chain 指令与槽位 → gates → outputs 增减；每步后跑
#   python -m app.cli catalog-check && python -m app.cli product-check $code
code: $code
name: $name
domain: $domain
status: draft            # 上线改 ready：须先登记 app/kb/meta.py PRODUCTS，走 PR 由负责人审批
expert_review: pending   # 专家复核后改 done
modules: []              # 可挂模块代号；模块 yaml 的 products 要同时写上本产品
# unified_domains: []    # 覆盖的统一域（knowledge/controls/domains_v1.yaml 的 key），有控制项后再写
deliverables:
- {code: D1, title: 启动包, stage: 启动, client_facing: true, review_profile: light,
   outline: [项目范围与目标, 评估方法与依据, 工作计划, 沟通与保密机制]}
- {code: D2, title: 调研包, edit: tool, stage: 调研, client_facing: true, review_profile: light,
   outline: [资料清单, 客户自评, 现场访谈]}
- {code: D3, title: 事实清单, edit: tool, stage: 调研, client_facing: false,
   outline: [已确认事实（按评估域）, 待补证据与矛盾点]}
- {code: D4, title: 现状评估报告, stage: 分析, client_facing: true,
   outline: [评估范围与方法, 现状概述, 主要差距与问题, 整改建议方向]}   # 待补：按评估域分章
- {code: D5, title: 方案设计, stage: 设计, client_facing: true,
   outline: [设计原则, 目标, 重点任务, 保障措施]}
- {code: D6, title: 配套文件包, stage: 设计, client_facing: true,
   outline: [文件体系框架, 配套文件, 落地风险提示]}
- {code: D7, title: 实施路线图与项目清单, stage: 设计, client_facing: true,
   outline: [分阶段目标, 建设项目清单, 投入量级, 前置条件与依赖]}
- {code: D8, title: 高层汇报, stage: 验收, client_facing: true,
   outline: [现状与主要差距, 目标与重点任务, 路线图与投入, 需要管理层决策的事项]}
baseline:
  domains: []      # 待补：评估域（与 knowledge/controls/v0.yaml 的 domains.$code、题库 domains 一致）
  frameworks: []   # 待补：对照框架（法规、标准名称）
  basis: []
# 通用链（同 NSG 的 D1～D8 链型）：D1、D2 由程序生成，不在链里；指令只是通用写法，待按产品改写。
chain:
- key: facts
  number: 3
  name: 整理事实清单
  agent: research-interview
  inputs: [evidence]
  output: D3
  query: '{product_name} 现状 事实 调研'
  instruction: 任务：交付链第 {number} 步。根据下面的本项目证据，按评估域（{domains}）分章整理 D3 事实清单，每条带证据编号；另起一章列“待补证据与矛盾点”。只写证据里有的事实，不推测现状。
- key: gap
  number: 4
  name: 差距分析
  agent: compliance-basis
  inputs: [D3]
  output: ''
  query: '{product_name} 差距分析 要求'
  instruction: 任务：交付链第 {number} 步。以下面的 D3 事实清单为输入，对照评估基线（{frameworks}，依据只能来自知识库检索结果，没有的标【依据待核实】）做差距分析：按评估域输出差距分析表（能力项、现状、要求与依据、差距、证据充分性）。证据不足的项发“证据不足”确认卡。用“差距分析、符合性初判”的说法，不出具测评或认证结论。
- key: draft
  number: 4
  name: 现状评估报告初稿
  agent: report-writer
  inputs: [run:gap, D3]
  output: D4
  query: '{product_name} 现状评估报告 差距 建议'
  instruction: 任务：交付链第 {number} 步。根据下面的差距分析和 D3 事实清单起草 D4 现状评估报告初稿，结论必须来自差距分析并标注证据编号和依据；D4 交给客户，不写内部工作内容（差距编号、确认卡、“测试”“内部”等字样）。
- key: design
  number: 5
  name: 方案设计
  agent: solution-policy-designer
  inputs: [run:gap, D3]
  output: ''
  query: '{product_name} 方案 目标 重点任务'
  instruction: 任务：交付链第 {number} 步。根据下面的差距分析和 D3 事实清单设计方案：原则、可度量目标、重点任务（对应差距和证据编号）、保障措施，最后写实施路线图草案。证据里没有的范围和投入不要假设，发“范围确认”确认卡；有两个以上可行路线时发“方案取舍”确认卡。
- key: policy
  number: 6
  name: 配套文件起草
  agent: solution-policy-designer
  inputs: [run:design, D3]
  output: D6
  query: '{product_name} 制度 规程 模板'
  instruction: 任务：交付链第 {number} 步。根据下面的方案设计起草 D6 配套文件包：文件体系框架、配套文件、落地风险提示。条款可执行（谁、何时、做什么、留什么记录）；部门名称只用事实清单里出现过的，不清楚时发“范围确认”确认卡。
- key: design_doc
  number: 7
  name: 方案成稿
  agent: report-writer
  inputs: [run:design, run:gap]
  output: D5
  query: '{product_name} 方案 目标 重点任务 保障措施'
  instruction: 任务：交付链第 {number} 步。根据下面的方案设计和差距分析，按大纲分章起草 D5，取舍以顾问已确认事项为准，保留证据编号和依据标注；不写内部工作内容。
- key: roadmap
  number: 7
  name: 实施路线图成稿
  agent: report-writer
  inputs: [run:design, run:gap]
  output: D7
  query: '{product_name} 实施路线图 建设项目'
  instruction: 任务：交付链第 {number} 步。根据下面方案设计里的路线图草案和差距分析，起草 D7 实施路线图与项目清单：分阶段目标、建设项目（名称、目标、责任方、前置条件、投入量级、优先级）；不清楚的写成待确认事项，不写内部工作内容。
- key: briefing
  number: 7
  name: 高层汇报起草
  agent: report-writer
  inputs: [D4, D5, D7]
  output: D8
  query: '{product_name} 高层汇报 管理层 决策'
  instruction: 任务：交付链第 {number} 步。根据下面的 D4、D5、D7 起草 D8 高层汇报：结论先行，只用这三份文件里已有的结论并标注来源；用“差距分析、整改建议”的说法，不出具测评或认证结论。
gates: []   # 待补：required_sections / forbidden_terms / coverage / min_sources
strict:
  card_items: []   # 待补：严格保护摘要卡条目（一般同评估域）
# 输出包默认值（同 NSG 通用写法，自检 backend/tests/test_product_outputs.py）；按产品增减组件。
outputs:
  D1:
  - {id: D1-C01, name: 范围确认单, kind: doc, format: docx, gen: program, to: [客户], default: true, client_signs: true}
  - {id: D1-C02, name: 工作计划与里程碑（表 + 甘特）, kind: data, format: xlsx, gen: program, to: [客户, 项目组], default: true}
  - {id: D1-C03, name: 启动会 PPT, kind: deck, format: pptx, gen: program, to: [客户, 项目组], default: true}
  - {id: D1-C04, name: 资料需求初单, kind: form, format: xlsx, gen: program, to: [客户], default: true}
  D2:
  - {id: D2-C01, name: 资料清单, kind: form, format: xlsx, gen: program, to: [客户], default: true}
  - {id: D2-C02, name: 客户自评, kind: form, format: xlsx, gen: program, to: [客户], default: true, per: persona}
  - {id: D2-C03, name: 现场访谈, kind: doc, format: docx, gen: program, to: [客户, 项目组], default: true}
  D3:
  - {id: D3-C01, name: 事实清单表（带证据编号）, kind: data, format: xlsx, gen: mixed, to: [项目组], default: true, truth: true}
  - {id: D3-C02, name: 证据缺口与补证请求, kind: form, format: xlsx, gen: program, to: [客户, 项目组], default: true}
  - {id: D3-C03, name: 事实清单文稿, kind: doc, format: docx, gen: mixed, to: [项目组], default: true}
  D4:
  - {id: D4-C01, name: 发现表, kind: data, format: xlsx, gen: mixed, to: [客户, 项目组], default: true, truth: true}
  - {id: D4-C02, name: 现状评估报告, kind: doc, format: docx, gen: mixed, to: [客户], default: true}
  - {id: D4-C03, name: 分析汇报 PPT, kind: deck, format: pptx, gen: mixed, to: [客户], default: true}
  D5:
  - {id: D5-C01, name: 重点任务清单, kind: data, format: xlsx, gen: model, to: [客户], default: true, truth: true}
  - {id: D5-C02, name: 方案文本, kind: doc, format: docx, gen: mixed, to: [客户], default: true}
  D6:
  - {id: D6-C01, name: 配套文件, kind: doc, format: docx, gen: mixed, to: [客户], default: true, per: document}
  - {id: D6-C02, name: 文件与差距映射, kind: data, format: xlsx, gen: program, to: [客户, 项目组], default: true}
  D7:
  - {id: D7-C01, name: 建设项目清单, kind: data, format: xlsx, gen: mixed, to: [客户, 项目组], default: true, truth: true}
  - {id: D7-C02, name: 短中长期路线图（甘特）, kind: data, format: xlsx, gen: program, to: [客户, 管理层], default: true}
  - {id: D7-C03, name: 实施路线图报告, kind: doc, format: docx, gen: mixed, to: [客户], default: true}
  D8:
  - {id: D8-C01, name: 高层汇报 PPT, kind: deck, format: pptx, gen: mixed, to: [管理层], default: true}
  - {id: D8-C02, name: 一页纸摘要, kind: doc, format: docx, gen: mixed, to: [管理层], default: true}
  closeout:
  - {id: R-C01, name: 项目复盘, kind: doc, format: docx, gen: program, to: [项目组], default: true}
  - {id: R-C02, name: 经验沉淀候选包, kind: data, format: platform, gen: program, to: [知识中心], default: true}
""")

_CONTRACT = Template("""\
# $name 澄清题选项与工期对照（$PLACEHOLDER，product-new 生成；写好后删掉本行标记）
# 格式照 products/contract/nsg.yaml；规则与通用题见 checks.yaml。
product: $code
weeks: {typical: 0, min: 0, source: 待补}
deliverables_min: [D1, D2, D3, D4, D5, D6, D7, D8]
questions: []
""")

_QUESTION_BANK = Template("""\
# $name 调研题库（$PLACEHOLDER，product-new 生成；写好后删掉本行标记）
# 格式见 docs/题库格式.md，照 knowledge/question_bank/nsg.yaml；正文在资料仓 Consult_Knowledge/question_bank/。
# domains 须与 products/$stem.yaml 的 baseline.domains、knowledge/controls/v0.yaml 的 domains.$code 一致。
product: $code
version: v1
status: draft
expert_review: pending
domains: []
catalog: v0
scope: sample
questions: []
""")

_VIRTUAL_CLIENTS = Template("""\
# $name 虚拟客户素材（$PLACEHOLDER）

只放虚拟客户（BANK-A、GRID-B、MFG-C 等）的素材，不得出现真实客户信息；照 knowledge/virtual-clients/nsg/：
纪要 `notes-*.md`、现场观察 `obs-*.md`、资料 `doc-*.txt`。放好第一份素材后删掉本文件。
""")


def files(code: str) -> dict[str, Template]:
    stem = code.lower()
    return {f"products/{stem}.yaml": _PRODUCT, f"products/contract/{stem}.yaml": _CONTRACT,
            f"knowledge/question_bank/{stem}.yaml": _QUESTION_BANK,
            f"knowledge/virtual-clients/{stem}/README.md": _VIRTUAL_CLIENTS}


def manual(code: str) -> list[str]:
    return [Template(m).substitute(code=code, stem=code.lower()) for m in MANUAL]


def new(code: str, *, name: str, domain: str, base: Path | None = None) -> list[Path]:
    """在 base（缺省 catalog_dir）下写骨架，返回写出的文件；参数不合规或任一文件已存在时抛 ValueError、一个都不写。"""
    if not config.PRODUCT_CODE.match(code):
        raise ValueError(f"产品代号 {code!r} 应为 2～6 位大写字母")
    if code == "GEN":
        raise ValueError("GEN 是通用知识的元数据取值，不能作为产品")
    if domain not in meta.DOMAINS:
        raise ValueError(f"domain {domain!r} 不是知识库一级目录代号（{'/'.join(meta.DOMAINS)}）")
    name = name.strip()
    if not name or len(name) > 64 or any(c in name for c in "\n:#{}[]"):
        raise ValueError("name 应为不超过 64 字的单行文字，不含 : # { } [ ]")
    base = base or config.catalog_dir()
    targets = {base / rel: tpl for rel, tpl in files(code).items()}
    exists = [p for p in targets if p.exists()]
    if exists:
        raise ValueError("已存在，不覆盖：" + "；".join(p.relative_to(base).as_posix() for p in exists))
    values = {"code": code, "stem": code.lower(), "name": name, "domain": domain, "PLACEHOLDER": PLACEHOLDER}
    for path, tpl in targets.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(tpl.substitute(values), encoding="utf-8", newline="\n")
    return list(targets)
