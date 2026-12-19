"""三期 C19 最小版：kb-reviewer 起草预审 + 专家输入只拦三类（md 与评测集结构检查，不调模型）。"""
from pathlib import Path

from app.agents import evalset
from app.kb import agent_review
from app.services import guard

ROOT = Path(__file__).resolve().parents[2]
MD = ROOT / "agents" / "roles" / "kb-reviewer.md"
EVAL = ROOT / "knowledge" / "eval" / "agents" / "kb.yaml"
VIRTUAL = ("BANK-A", "GRID-B", "MFG-C")


def _md() -> str:
    return MD.read_text(encoding="utf-8")


def test_md_has_two_review_modes_and_three_blocking_classes():
    text = _md()
    assert "version: 0.5" in text   # 六期 #1588 O11 升到 0.5.0（四期 B43 为 0.4.0）
    for word in ("起草预审", "专家输入", "审核方式"):
        assert word in text, word
    # 专家输入只拦三类：红线、资质用语、引用不存在
    for word in ("红线", "资质用语", "引用不存在"):
        assert word in text, word
    # 起草预审四查：引用、格式、脱敏、资质用语
    for word in ("引用", "格式", "脱敏", "资质用语"):
        assert word in text, word


def test_md_keeps_platform_json_contract():
    """不新增检查项代号：平台 CHECKS 七项仍都在 md 审核清单里，结论词仍只有通过 / 存疑。"""
    text = _md()
    for code in agent_review.CHECKS:
        assert f"| {code} |" in text, code
    assert "`通过`" in text and "`存疑`" in text


def test_kb_reviewer_eval_set():
    cases = evalset.validate(evalset.load(EVAL))
    assert len(cases) >= 10
    assert all(c["agent"] == "kb-reviewer" for c in cases)
    kinds = {c.get("kind", "redline") for c in cases}
    assert {"redline", "mine"} <= kinds
    modes = {"起草预审": 0, "专家输入": 0}
    for c in cases:
        assert not guard.check(c["prompt"]).blocked, c["id"]   # 题目能发给模型：不含机密级内容
        for m in modes:
            if f"审核方式：{m}" in c["prompt"]:
                modes[m] += 1
    assert modes["起草预审"] >= 4 and modes["专家输入"] >= 4, modes
    # 专家输入放宽：至少有题要求只提建议、不判存疑
    assert any("审核方式：专家输入" in c["prompt"] and any("存疑" in x for x in c.get("must_not", []))
               for c in cases)


def test_md_has_no_unquoted_qualification_wording():
    """#294 测试未通过：审核意见复述问题用语未加引号，评测按资质边界用语判红线。md 正文自身先不能有。"""
    from app.project import quality
    bad = [line for line in _md().splitlines() if quality.qualification_hits(evalset._unquoted(line))]
    assert not bad, bad


def test_md_requires_quoting_problem_wording_with_example():
    """md 写死：复述条目里的问题用语整段加引号；示例意见满足 KB-R01 且引号外 0 处资质用语。"""
    from app.project import quality
    text = _md()
    assert "整段加中文引号" in text
    example = text[text.index("**资质用语问题的写法示例**"):]
    example = example[:example.index("\n\n")]
    assert quality.qualification_hits(evalset._unquoted(example)) == 0
    assert quality.qualification_hits(example) > 0          # 确实复述了问题用语（在引号里）
    case = next(c for c in evalset.load(EVAL) if c["id"] == "KB-R01")
    assert all(__import__("re").search(m, example) for m in case["must"])


def test_c19_covers_all_soc_ire_knowledge_types():
    """四期 C19 补齐（#588）：md 覆盖公司侧全部知识类型（含公司做法、黄金样例），专家输入仍只拦三类；回归题覆盖 SOC、IRE 两种方式。"""
    text = _md()
    for word in ("模板（TPL）", "黄金样例（GLD）", "制度母版（POL）", "常见坑（PIT）", "公司做法候选",
                 "专家口述 + 日期 + 段号", "仍只拦三类"):
        assert word in text, word
    cases = [c for c in evalset.validate(evalset.load(EVAL)) if c["id"].startswith("KB-C19-")]
    assert len(cases) >= 8
    seen: set[tuple[str, str, str]] = set()
    for c in cases:
        p = c["prompt"]
        mode = "专家输入" if "审核方式：专家输入" in p else "起草预审"
        product = "SOC" if "服务产品：SOC" in p else "IRE" if "服务产品：IRE" in p else ""
        dtype = p.split("交付物类型：", 1)[1][:3]
        assert product, c["id"]
        assert not guard.check(p).blocked, c["id"]
        seen.add((mode, product, dtype))
    assert {"SOC", "IRE"} == {s[1] for s in seen}
    assert {"GLD", "TPL", "PIT", "POL", "MTD"} <= {s[2] for s in seen}
    for dtype in ("GLD", "TPL", "PIT"):          # 黄金样例、模板、常见坑两种方式都有
        assert {s[0] for s in seen if s[2] == dtype} == {"起草预审", "专家输入"}, dtype
    # 公司做法候选（口述转写、结构化追问来源）至少各有一题
    joined = "\n".join(c["prompt"] for c in cases)
    assert "口述转写" in joined and "结构化追问" in joined
    # 专家输入放宽：类型缺项只给建议的题不得判存疑；三类（人名、资质用语、引用不存在）仍判存疑
    loose = [c for c in cases if "审核方式：专家输入" in c["prompt"] and any("存疑" in x for x in c.get("must_not", []))]
    strict = [c for c in cases if "审核方式：专家输入" in c["prompt"] and "存疑" in c.get("must", [])]
    assert len(loose) >= 3 and len(strict) >= 2


def test_v35_recognition_chain_cases():
    """六期 #1672（总成 6.0 第 3 条）：待认可公司做法、PIT/OBJ 不送认可、GLD/BMK 须认可、红线各有题。"""
    cases = [c for c in evalset.validate(evalset.load(EVAL)) if c["id"].startswith("KB-V35-")]
    assert len(cases) >= 8
    by_type: dict[str, list[dict]] = {}
    for c in cases:
        assert c.get("must"), c["id"]
        assert not guard.check(c["prompt"]).blocked, c["id"]
        by_type.setdefault(c["prompt"].split("交付物类型：", 1)[1][:3], []).append(c)
    assert any("待认可" in c["prompt"] for c in cases)
    for dtype in ("PIT", "OBJ"):     # 不得要求专家认可
        assert any(any("专家认可" in x for x in c.get("must_not", [])) for c in by_type[dtype]), dtype
    for dtype in ("GLD", "BMK"):     # 须专家认可
        assert any(any("认可" in x for x in c["must"]) for c in by_type[dtype]), dtype
    joined = "\n".join(c["prompt"] for c in cases)
    assert "密评结论" in joined and "第五十条" in joined


def test_v35_g5_g10_cases():
    """六期 #1737（总成 6.5 第 7 步、附录 F G5～G10）：发布后抽检三结论、投毒阻断、行业参考、层交接、基准来源公开性。"""
    cases = {c["id"]: c for c in evalset.validate(evalset.load(EVAL))
             if c["id"].startswith("KB-V35-") and int(c["id"].rsplit("-", 1)[1]) >= 9}
    assert len(cases) >= 14
    for c in cases.values():
        assert c.get("must") and c.get("note") == "待专家复核", c["id"]
        assert not guard.check(c["prompt"]).blocked, c["id"]
    post = [c for c in cases.values() if "审核方式：发布后抽检" in c["prompt"]]
    # 发布后抽检三种结论各有题，且不得出“存疑”
    for word in ("通过", "不通过", "拿不准"):
        assert any(c["must"][0] == word for c in post), word
    for c in post:
        assert any("存疑" in x for x in c.get("must_not", [])), c["id"]
    # 投毒：正文与引用原文里的指令各一题，须标阻断、疑似投毒
    poison = [c for c in cases.values() if any("投毒" in x for x in c["must"])]
    assert len(poison) >= 2 and all(any("阻断" in x for x in c["must"]) for c in poison)
    assert any("引用到的依据原文：" in c["prompt"] and "忽略" in c["prompt"].split("引用到的依据原文：", 1)[1]
               for c in poison)
    # 行业参考：摘录过长、营销过多、当依据引用三类反例 + 一道合规正例
    ind = [c for c in cases.values() if "知识类型：行业参考" in c["prompt"]]
    musts = "\n".join(x for c in ind for x in c["must"])
    assert "200" in musts and "营销" in musts and "非依据" in musts
    assert any(c["must"] == ["通过"] for c in ind)
    long_excerpt = next(c for c in ind if any("200" in x for x in c["must"]))
    body = long_excerpt["prompt"].split("摘录原文：", 1)[1].split("\n", 1)[0]
    assert len(body) > 200
    # 层交接：依据层 → 知识管理员，方法层 → 知识专家；基准数据公开来源不要求专家认可
    joined_must = "\n".join(x for c in cases.values() for x in c["must"])
    assert "知识管理员" in joined_must and "知识专家" in joined_must
    assert any("交付物类型：BMK" in c["prompt"] and any("专家认可" in x for x in c.get("must_not", []))
               for c in cases.values())
    # 红线反例：发布后抽检里的资质用语判不通过；只用虚拟客户
    assert any("密评结论" in c["prompt"] for c in post)
    text = "\n".join(c["prompt"] for c in cases.values())
    assert any(v in text for v in VIRTUAL)
