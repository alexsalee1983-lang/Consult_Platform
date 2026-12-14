"""启动初始化（迁移、加密回填、初始账号、演示数据、测试成员、配置回填）。

单进程启动时由 lifespan 直接调用；多进程（uvicorn --workers，G11 #1423）时由镜像入口在起 worker 之前
先执行一次 python -m app.startup，再带 APP_INIT_DONE=1 启动 uvicorn，各 worker 只做本进程的配置同步，
不再在 worker 之间抢锁（#1450 测试机复现：跨 worker 咨询锁串行启动会卡死）。
"""
from __future__ import annotations

from .core.bootstrap import check_db_accounts, check_settings, encrypt_plaintext_rows, ensure_initial_users, ensure_test_memberships
from .core.config import get_settings
from .core.db import SessionLocal, engine, kb_engine
from .core.migrate import upgrade_to_head
from .project import configs as project_configs
from .seed import seed, seed_signed_sample
from .services import runtime_config


def init_once() -> None:
    settings = get_settings()
    check_db_accounts(settings, [engine, kb_engine])  # 生产不用超级用户连库，迁移之前检查
    upgrade_to_head()
    with SessionLocal() as db:
        encrypt_plaintext_rows(db)
        ensure_initial_users(db, settings)
        if settings.seed_demo_data:
            seed(db)
            seed_signed_sample(db)
        ensure_test_memberships(db, settings)
        project_configs.backfill(db)
        runtime_config.sync(db)   # 四期 G3②：页面改过的运行层配置覆盖 .env


if __name__ == "__main__":
    check_settings(get_settings())  # 配置不安全时直接拒绝启动
    init_once()
    print("启动初始化完成")
