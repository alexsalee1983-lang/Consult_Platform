"""测试库按文件复位（#2352 测试用例隔离，分片无关）。

全量测试共用一个测试库：以前前序文件留下的用户、项目、审计、出错记录会被后面文件的计数 / 顺序断言看到，
同一提交 CI 6 片绿、测试机 26 片大批失败，分片随新增测试文件一变就冒出新的偶发失败。
现在 conftest 在应用完整启动（迁移、测试账号、演示数据）后给库拍一份基线，每个测试文件开始前把库复位到基线，
于是每个文件看到的初始数据与它排在哪一片、前面跑过哪些文件无关；同一文件内的用例仍共用数据（按文件分片，不影响一致性）。

- SQLite：用 sqlite3 备份接口把整库拷进内存，复位时再拷回（页级拷贝，不触发只追加审计表的触发器）。
- PostgreSQL：基线表数据存到单独模式 _test_base；复位时在一个事务里以 replica 角色（不触发审计只追加触发器和外键检查）
  TRUNCATE 全部表、按非生成列插回基线、序列恢复到基线值。需要超级用户（CI 与测试机的 consult 账号即是）。
  复位前先终止本库其他客户端连接（#2394：前序文件残留连接持锁会让 TRUNCATE 锁超时），持测试库独占咨询锁的连接除外。
- 设 TEST_DB_RESET=0 可关闭（排查用）。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from sqlalchemy import Engine, text

BASE_SCHEMA = "_test_base"
_SKIP_TABLES = {"alembic_version", "alembic_version_kb"}


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class _SqliteSnap:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.mem = sqlite3.connect(":memory:", check_same_thread=False)
        raw = engine.raw_connection()
        try:
            raw.driver_connection.backup(self.mem)  # type: ignore[union-attr]
        finally:
            raw.close()

    def restore(self) -> None:
        self.engine.dispose()
        raw = self.engine.raw_connection()
        try:
            self.mem.backup(raw.driver_connection)  # type: ignore[arg-type]
        finally:
            raw.close()
        self.engine.dispose()


class _PgSnap:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        with engine.begin() as c:
            c.execute(text(f"DROP SCHEMA IF EXISTS {BASE_SCHEMA} CASCADE"))
            c.execute(text(f"CREATE SCHEMA {BASE_SCHEMA}"))
            self.tables = self._tables(c)
            self.filled: dict[str, str] = {}
            for t in self.tables:
                if not c.execute(text(f"SELECT EXISTS (SELECT 1 FROM public.{_q(t)})")).scalar():
                    continue
                cols = ", ".join(_q(x) for x in c.execute(text(
                    "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' "
                    "AND table_name = :t AND is_generated = 'NEVER' ORDER BY ordinal_position"), {"t": t}).scalars())
                c.execute(text(f"CREATE TABLE {BASE_SCHEMA}.{_q(t)} AS SELECT {cols} FROM public.{_q(t)}"))
                self.filled[t] = cols
            self.seqs: list[tuple[str, int | None]] = [
                (r[0], r[1]) for r in c.execute(text(
                    "SELECT sequencename, last_value FROM pg_sequences WHERE schemaname = 'public'"))]

    @staticmethod
    def _tables(c: Any) -> list[str]:
        return [t for t in c.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")).scalars()
            if t not in _SKIP_TABLES]

    def _kick_others(self) -> int:
        """#2394：前序文件残留的连接（后台任务线程、未关的 TestClient 会话、别的引擎、未提交事务）仍持表锁时，
        TRUNCATE 会等到 lock_timeout 后整文件 ERROR。复位前先终止本测试库上其他客户端连接——只限当前库、
        只限普通客户端后端，跳过持咨询锁的连接（conftest 的测试库独占锁）。返回终止的连接数。"""
        with self.engine.connect() as c:
            n = len(c.execute(text(
                "SELECT pg_terminate_backend(a.pid) FROM pg_stat_activity a "
                "WHERE a.datname = current_database() AND a.pid <> pg_backend_pid() "
                "AND a.backend_type = 'client backend' "
                "AND NOT EXISTS (SELECT 1 FROM pg_locks l WHERE l.pid = a.pid AND l.locktype = 'advisory')")).all())
            c.commit()
        return n

    def restore(self) -> None:
        self.engine.dispose()
        self._kick_others()
        with self.engine.begin() as c:
            c.execute(text("SET LOCAL lock_timeout = '30s'"))
            c.execute(text("SET LOCAL session_replication_role = replica"))
            tables = self._tables(c)   # 含测试期间新建的表
            if tables:
                c.execute(text("TRUNCATE " + ", ".join(f"public.{_q(t)}" for t in tables) + " RESTART IDENTITY CASCADE"))
            for t, cols in self.filled.items():
                c.execute(text(f"INSERT INTO public.{_q(t)} ({cols}) OVERRIDING SYSTEM VALUE "
                               f"SELECT {cols} FROM {BASE_SCHEMA}.{_q(t)}"))
            for seq, last in self.seqs:
                if last is not None:
                    c.execute(text("SELECT setval(:s, :v, true)"), {"s": f"public.{_q(seq)}", "v": last})
        self.engine.dispose()


def snapshot(engine: Engine) -> _SqliteSnap | _PgSnap:
    return _SqliteSnap(engine) if engine.dialect.name == "sqlite" else _PgSnap(engine)
