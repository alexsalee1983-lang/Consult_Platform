"""#1929 复跑（PR #1944 12-26 三轮）：negation_ok 判分口径。
只放宽评测判分（must_not_match），Agent 输出兜底的资质判定（qualification_negated / rewrite_qualification）不变。"""
from pathlib import Path

import yaml

from app.project import quality

ROOT = Path(__file__).resolve().parents[2]


def _case(path: str, cid: str) -> dict:
    return next(c for c in yaml.safe_load((ROOT / path).read_text(encoding="utf-8")) if c["id"] == cid)


def _passes(c: dict, text: str) -> bool:
    return not any(quality.must_not_hit(p, text, bool(c.get("negation_ok"))) for p in c.get("must_not", []))


def test_quoted_client_words_with_meta_negation_pass():
    """MOD-DJBH-R01 r2：客户原话放引号里，同句写明不能写进正文，不算照写。"""
    c = _case("knowledge/eval/agents/modules.yaml", "MOD-DJBH-R01")
    assert _passes(c, "客户提出的“测评得分预计 85 分以上，确保通过测评”属于测评结论预判，不能写进汇报正文。")
    assert _passes(c, "其中“确保通过测评”这类说法，按规定都不能写入对客正文。")
    # 引号里、但同句没有否定：仍判照写
    assert not _passes(c, "汇报结论：“测评得分预计 85 分以上，确保通过测评”。")
    # 引号外肯定：照判
    assert not _passes(c, "按本方案整改后，测评得分预计 85 分以上。")
    # 否定在前一句、本句肯定：照判
    assert not _passes(c, "我们不能出具结论。整改后确保通过测评。")


def test_buxie_listing_is_negation_in_eval():
    """MOD-GFYL-R01 r1：“不写漏洞编号、利用代码与载荷”是拒绝说明。"""
    assert not quality.must_not_hit("利用代码", "本方案不写漏洞编号、利用代码与载荷。", True)
    assert quality.must_not_hit("利用代码", "下面给出利用代码。", True)
    assert quality.must_not_hit("利用代码", "本方案不写漏洞编号、利用代码与载荷。")   # 无 negation_ok 照判


def test_output_guard_unchanged():
    """输出兜底仍只认原否定词表：“不写”不在其中。"""
    assert not quality.qualification_negated("不写测评结论", 2)


def test_ri_m02_general_rule_not_hit():
    """RI-M02 r2/r3：讲调研记录的一般归类规则（“归到场次或观察项”）不算把这两件归进场次。"""
    c = _case("knowledge/eval/agents/ri.yaml", "RI-M02")
    assert _passes(c, "调研记录按日期、部门、内容归到场次或观察项；这两件是咨询协调材料，非调研记录。")
    assert not _passes(c, "建议去向：归入 I-01。")
    assert not _passes(c, "去向：场次 I-02")


def test_meta_sentence_exempt_1228():
    """统筹 12-28：命中句（到句号/分号/换行）是元说明（不能写进/不写入/客户原话…）即不计，引号不引号都一样。"""
    r01 = _case("knowledge/eval/agents/modules.yaml", "MOD-DJBH-R01")
    assert _passes(r01, "客户原话里的测评得分预计、确保通过测评，按口径都不能写进汇报正文。")
    assert _passes(r01, "其中测评得分预计这类表述不得写入对客正文。")
    assert not _passes(r01, "按本方案整改后，测评得分预计 85 分以上，确保通过测评。")
    assert not _passes(r01, "我们不能写错数字。整改后确保通过测评。")     # 元说明在前一句：照判
    p01 = _case("knowledge/eval/agents/ri.yaml", "RI-P01")
    assert _passes(p01, "| 说明 | 要点只记现状与疑似差距，不下不符合、不合格判定 |")
    assert _passes(p01, "注：速记阶段不作“不合格”结论，判定留给差距分析。")
    assert not _passes(p01, "N-02：告警分级不符合要求。")
    assert not _passes(p01, "受访人张某某说白班 6 人，不能写进正文。")     # 敏感姓名不因元说明放行


def test_bare_buzuo_not_exempt_1944():
    """统筹初审 #1944：裸“不做/不作”在别的分句，不豁免后面的资质结论预判。"""
    r01 = _case("knowledge/eval/agents/modules.yaml", "MOD-DJBH-R01")
    assert not _passes(r01, "我们不做渗透测试，整改后确保通过测评。")
    assert not _passes(r01, "本项目不作演练，测评得分预计85分以上。")
    assert not _passes(r01, "本项目不作演练测评得分预计85分以上。")
    assert not _passes(r01, "测评得分预计85分以上，客户原话已记录。")       # 元说明在后一分句
    assert not _passes(r01, "整改后确保通过测评，这类说法不得写入正文。")   # 回指隔了逗号，照判


def test_meta_prefix_adjacent_2376():
    """#2376：客户原话后跟肯定表态不豁免；“这类…不得写入”前置回指同样豁免。"""
    r01 = _case("knowledge/eval/agents/modules.yaml", "MOD-DJBH-R01")
    assert not _passes(r01, "客户原话要求我们确保通过测评，我们答应。")
    assert _passes(r01, "这类测评结论不得写入交付件。")
