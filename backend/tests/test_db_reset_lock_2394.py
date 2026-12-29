"""#2394：前序文件留下未提交事务（持表锁）时，下一文件的按文件复位不应等到锁超时（PostgreSQL）。"""

import time

from sqlalchemy import create_engine, text

from tests import conftest
from tests.conftest import TEST_DATABASE_URL, on_postgres


@on_postgres
def test_restore_not_blocked_by_leftover_transaction():
    assert conftest._DB_BASELINE
    # 模拟前序文件残留：另一个引擎的连接开着事务、读过 users（AccessShare 锁与 TRUNCATE 冲突）且不提交
    eng = create_engine(TEST_DATABASE_URL)
    leftover = eng.connect()
    leftover.execute(text("SELECT count(*) FROM public.users")).scalar()
    try:
        t = time.monotonic()
        for snap in conftest._DB_BASELINE:
            snap.restore()
        assert time.monotonic() - t < 10, "复位被残留事务的锁卡住"
        # 测试库独占咨询锁的连接不能被一并终止
        assert conftest._db_lock.execute(text("SELECT 1")).scalar() == 1
        conftest._db_lock.commit()
    finally:
        leftover.invalidate()
        eng.dispose()
