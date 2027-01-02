"""#2633：核对审计只按编号取（不读全表），无编号不查库。"""
from app.core import audit
from app.core.db import SessionLocal
from app.kb import link_pool


def test_checked_codes_only_matches_given() -> None:
    with SessionLocal() as db:
        assert link_pool.checked_codes(db, set()) == set()
        audit.record(db, actor="t", action=link_pool.CHECK_ACTION, result="ok", checkpoint="CP-2633-A")
        audit.record(db, actor="t", action=link_pool.CHECK_ACTION, result="ok", checkpoint="CP-2633-B")
        db.commit()
        assert link_pool.checked_codes(db, {"CP-2633-A", "CP-2633-C"}) == {"CP-2633-A"}
