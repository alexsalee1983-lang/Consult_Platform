"""六期 #1588 G1～G4（总成 v3.5 附录 E，负责人 12-17 同意）：kb-collector 按 v3.5 改口径。"""
from pathlib import Path

MD = Path(__file__).resolve().parents[2] / "agents" / "roles" / "kb-collector.md"


def _text() -> str:
    return MD.read_text(encoding="utf-8")


def test_g1_runs_in_platform_decides_ingest_not_download() -> None:
    text = _text()
    assert "已核对哈希的下载结果" in text
    assert "是否进入切条入库" in text
    assert "不决定下载" in text
    assert "只决定是否进入下载队列" not in text
    assert "不进入库清单" not in text


def test_g2_input_is_gap_list_with_package_no() -> None:
    text = _text()
    assert "对账缺口清单" in text
    assert "检查点 × 层 × 行业 × 地域 × 原因" in text
    assert "下发包号" in text


def test_g3_revision_outputs_affected_published_entries() -> None:
    text = _text()
    assert "受影响已发布条目（文号、版本）" in text
    assert "变化监测" in text


def test_g4_ref_code_law_version_draft_reference() -> None:
    text = _text()
    assert "ref_code" in text
    assert "法律版本标识" in text
    assert "标“参考”" in text
