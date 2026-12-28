"""issue 2275 N9：隐藏页“校验码”是 64 位十六进制摘要，偶尔含 11 位数字串（像手机号）或 16 位以上数字串（像卡号），
不能被机密级检测当成个人信息整份拒收（CI 偶发 KeyError 'type' 的根因：导入 422）。"""
from __future__ import annotations

from app.project import client_excel as ce
from app.project import unified_import as ui
from app.services import guard


def _hash_trips_guard() -> tuple[list[ce.Item], str]:
    for n in range(20000):
        its = [ce.Item(code="O-1", domain="观察", text=f"观察项 {n}（CP-9）", required=False)]
        h = ce.items_hash(its)
        if guard.check(h).blocked:
            return its, h
    raise AssertionError("找不到会误判的校验码")


def test_checksum_in_meta_sheet_not_scanned_as_personal_info():
    its, h = _hash_trips_guard()
    data = ce.build("session", "S1", "DLV-1", its)
    text, _ = ui._text("xlsx", data)
    assert h not in text
    assert not guard.check(text).blocked


def test_rest_of_meta_sheet_still_scanned():
    its = [ce.Item(code="O-1", domain="观察", text="观察项", required=False)]
    data = ce.build("session", "S1", "管理口令 password=Abc12345!", its)
    assert guard.check(ui._text("xlsx", data)[0]).blocked
