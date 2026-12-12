"""#1275 第一部分：知识审核按入库批次计数（负责人 12-11 同意）。

同一入库批次的知识审核只算一张卡：拆份（F31）后的各份、未分批（batch_key 为空）的条目都不再按条数撑大
徽标、总数、分组计数与“已排队”数；卡内仍显示“N 条”。
"""
from app.project import my_tasks as mt


def _kb(i: int, batch: str = "", kind: str = "kb_content") -> mt.Task:
    return mt.Task(kind=kind, ref_id=i, title=f"v{i}", link=f"/kb/bench?v={i}", batch=batch, tab="queue")


def test_unbatched_review_items_group_into_one_card_without_batch_filter():
    out = mt._group_kb([_kb(i) for i in range(1, 8)])
    assert len(out) == 1
    card = out[0]
    assert card.count == 7 and "未分批" in card.title and "7 条" in card.title
    assert "batch=" not in card.link                         # 审批页无批次筛选，点进去看全部待审


def test_split_parts_of_one_batch_count_as_one_card():
    big = mt._group_kb([_kb(i, "M-1") for i in range(1, 31)])  # 30 条 × 5 分钟 → 拆成 10 份
    parts = mt.split_long(big)
    assert len(parts) == 10
    assert mt.card_count(parts) == 1
    assert mt.card_count(parts + mt.split_long(mt._group_kb([_kb(i, "M-2") for i in range(31, 41)]))) == 2


def test_cap_knowledge_counts_cards_not_parts():
    parts = mt.split_long(mt._group_kb([_kb(i, "M-1") for i in range(1, 31)]))
    other = mt.split_long(mt._group_kb([_kb(i, "M-2") for i in range(31, 61)]))
    shown, queued = mt.cap_knowledge(parts + other, 1)
    assert {t.batch for t in shown} == {"M-1"} and len(shown) == 10   # 一张卡的各份一起显示
    assert queued == 1                                                 # 排队的是 1 张卡，不是 10 份


def test_cap_minutes_queued_counts_distinct_cards():
    parts = mt.split_long(mt._group_kb([_kb(i, "M-1") for i in range(1, 31)]))
    shown, queued = mt.cap_knowledge(parts, 10, minutes=30)
    assert len(shown) == 2 and queued == 0                             # 同一批次已在显示，余下各份不另计排队
