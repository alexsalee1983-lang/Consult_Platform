"""G11 第 0 批（#1423）：nginx 压缩与静态长缓存、后端多进程下的指标。

nginx 只做配置文本检查（nginx -t、真实响应头由测试机 compose 冒烟验证）；
指标用两个子进程模拟 uvicorn 多 worker，核对计数按目录汇总、指标端口只由一个进程开。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_INC = (ROOT / "frontend" / "nginx" / "app.inc").read_text(encoding="utf-8")


def _location(name: str) -> str:
    m = re.search(r"\nlocation " + re.escape(name) + r" \{(.*?)\n\}", APP_INC, re.S)
    assert m, f"缺少 location {name}"
    return m.group(1)


def _server_headers() -> set[str]:
    top = re.sub(r"\nlocation .*?\n\}", "", APP_INC, flags=re.S)
    return {line.strip() for line in top.splitlines() if line.strip().startswith("add_header ")}


def test_gzip_on_for_json_js_css() -> None:
    assert re.search(r"^gzip on;", APP_INC, re.M)
    types = re.search(r"^gzip_types ([^;]+);", APP_INC, re.M)
    assert types and {"application/json", "application/javascript", "text/css"} <= set(types.group(1).split())
    assert re.search(r"^gzip_min_length 1024;", APP_INC, re.M)


def test_assets_long_cache_keeps_security_headers() -> None:
    body = _location("/assets/")
    assert "expires 1y;" in body
    assert re.search(r'add_header Cache-Control "public, immutable" always;', body)
    headers = _server_headers()
    assert any("Content-Security-Policy" in h for h in headers)
    missing = [h for h in headers if h not in body]
    assert not missing, f"/assets 里写了 add_header，server 级安全头不再继承，须逐条重复：{missing}"


def test_index_not_cached() -> None:
    assert "expires -1;" in _location("= /index.html")


_CHILD = """
import os, sys
from app.core import metrics
metrics.HTTP_REQUESTS.labels("GET", "/api/x", "200").inc()
print(metrics.start_server(int(sys.argv[1])))
"""


def test_multiprocess_metrics_aggregate(tmp_path: Path) -> None:
    mp = tmp_path / "mp"
    env = {**os.environ, "PROMETHEUS_MULTIPROC_DIR": str(mp), "PYTHONIOENCODING": "utf-8"}
    backend = ROOT / "backend"
    for _ in range(2):  # 端口 0：只测汇总，不开端口
        r = subprocess.run([sys.executable, "-c", _CHILD, "0"], cwd=backend, env=env,
                           capture_output=True, text=True, encoding="utf-8", check=False)
        assert r.returncode == 0, r.stderr
    r = subprocess.run([sys.executable, "-c",
                        "from prometheus_client import generate_latest\n"
                        "from app.core import metrics\n"
                        "print(generate_latest(metrics.exposition_registry()).decode())"],
                       cwd=backend, env=env, capture_output=True, text=True, encoding="utf-8", check=False)
    assert r.returncode == 0, r.stderr
    assert re.search(r'cp_http_requests_total\{[^}]*route="/api/x"[^}]*\} 2\.0', r.stdout), r.stdout[-2000:]


def test_workers_skip_init_when_entry_did_it(monkeypatch) -> None:
    """#1450：多进程时入口先跑 python -m app.startup，worker 带 APP_INIT_DONE=1 只同步配置、不再初始化。"""
    import asyncio

    from app import main
    from app.services import runtime_config

    called: list[str] = []
    monkeypatch.setattr(main, "init_once", lambda: called.append("init"))
    monkeypatch.setattr(runtime_config, "sync", lambda db: called.append("sync"))  # noqa: ARG005
    monkeypatch.setattr(main, "start_server", lambda port: None)  # noqa: ARG005

    async def run(flag: str | None) -> None:
        if flag is None:
            monkeypatch.delenv("APP_INIT_DONE", raising=False)
        else:
            monkeypatch.setenv("APP_INIT_DONE", flag)
        async with main.lifespan(main.app):
            pass

    asyncio.run(run("1"))
    assert called == ["sync"]
    called.clear()
    asyncio.run(run(None))
    assert called == ["init"]


def test_dockerfile_inits_once_before_workers() -> None:
    text = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "python -m app.startup && APP_INIT_DONE=1 exec uvicorn app.main:app" in text


def test_runtime_config_follow_syncs_periodically(monkeypatch) -> None:
    """多进程下别的进程改了运行层配置，本进程靠 follow 定时追上；出错不中断循环。"""
    import asyncio

    from app.services import runtime_config

    calls: list[int] = []

    def fake_sync(db) -> None:  # noqa: ANN001
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("库暂时不可用")

    monkeypatch.setattr(runtime_config, "sync", fake_sync)

    async def run() -> None:
        task = asyncio.create_task(runtime_config.follow(0.01))
        await asyncio.sleep(0.2)
        task.cancel()

    asyncio.run(run())
    assert len(calls) >= 3


def test_runtime_config_follow_syncs_and_survives_errors(monkeypatch) -> None:
    """多进程：每个进程定时追库里最新的运行层配置；出错只记日志、下一轮再追。"""
    import asyncio

    import pytest

    from app.services import runtime_config

    calls: list[int] = []

    def fake_sync(db) -> None:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("db down")
        if len(calls) >= 3:
            raise asyncio.CancelledError

    monkeypatch.setattr(runtime_config, "sync", fake_sync)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(runtime_config.follow(0))
    assert len(calls) == 3
