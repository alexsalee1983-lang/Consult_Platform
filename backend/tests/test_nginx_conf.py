"""前端 nginx 登录按来源地址限流的配置检查（白盒 W-10，#1310）。

跑 frontend/nginx/select-conf.sh（NGINX_ETC 指到临时目录），核对阈值配置项填进了生成的配置、
非法值拒绝启动、登录 location 仍带 limit_req。nginx -t 与真实 429 由测试机 compose 验证。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

NGINX = Path(__file__).resolve().parents[2] / "frontend" / "nginx"
COMPOSE = Path(__file__).resolve().parents[2] / "docker-compose.yml"


def _bash() -> str:
    bash = os.environ.get("GOLIVE_BASH") or shutil.which("bash")
    if not bash or (os.name == "nt" and not os.environ.get("GOLIVE_BASH")):
        pytest.skip("需要 bash（CI 上跑；Windows 设 GOLIVE_BASH 指向 Git Bash）")
    return bash


def _run(tmp_path: Path, tls: bool = False, **env: str) -> subprocess.CompletedProcess[str]:
    etc = tmp_path / "etc"
    (etc / "sites").mkdir(parents=True)
    (etc / "conf.d").mkdir()
    for name in ("app.inc", "http.conf", "https.conf"):
        shutil.copy(NGINX / name, etc / "sites" / name)
    if tls:
        (etc / "tls").mkdir()
        (etc / "tls" / "server.crt").write_text("x", encoding="utf-8")
        (etc / "tls" / "server.key").write_text("x", encoding="utf-8")
    full = {k: v for k, v in os.environ.items() if not k.startswith("LOGIN_RATE_")}
    full.update(NGINX_ETC=etc.as_posix(), APP_ENV="dev", **env)
    return subprocess.run([_bash(), (NGINX / "select-conf.sh").as_posix()], env=full,
                          capture_output=True, text=True, encoding="utf-8", check=False)


def _out(tmp_path: Path) -> tuple[str, str]:
    etc = tmp_path / "etc"
    return ((etc / "conf.d" / "default.conf").read_text(encoding="utf-8"),
            (etc / "app.inc").read_text(encoding="utf-8"))


def test_default_thresholds(tmp_path: Path) -> None:
    r = _run(tmp_path)
    assert r.returncode == 0, r.stderr
    conf, app = _out(tmp_path)
    assert "zone=login_per_ip:10m rate=20r/m;" in conf
    assert "limit_req_status 429;" in conf
    assert re.search(r"location = /api/auth/login \{\s*limit_req zone=login_per_ip burst=20 nodelay;", app)
    assert "__" not in conf.split("server_name")[0] and "__LOGIN" not in app


@pytest.mark.parametrize("tls", [False, True])
def test_configured_thresholds(tmp_path: Path, tls: bool) -> None:
    r = _run(tmp_path, tls=tls, LOGIN_RATE_PER_MIN="60", LOGIN_RATE_BURST="5", WEB_TLS_PORT="443")
    assert r.returncode == 0, r.stderr
    conf, app = _out(tmp_path)
    assert "rate=60r/m;" in conf and "burst=5 nodelay;" in app
    assert "__LOGIN" not in conf and "__HTTPS_PORT_SUFFIX__" not in conf
    assert ("listen 443 ssl" in conf) is tls


@pytest.mark.parametrize("var,val", [("LOGIN_RATE_PER_MIN", "0"), ("LOGIN_RATE_PER_MIN", "abc"),
                                     ("LOGIN_RATE_BURST", "-1"), ("LOGIN_RATE_BURST", "5r")])
def test_bad_threshold_refuses_start(tmp_path: Path, var: str, val: str) -> None:
    r = _run(tmp_path, **{var: val})
    assert r.returncode != 0
    assert var in r.stderr


def test_compose_passes_thresholds() -> None:
    text = COMPOSE.read_text(encoding="utf-8")
    assert "LOGIN_RATE_PER_MIN: ${LOGIN_RATE_PER_MIN:-20}" in text
    assert "LOGIN_RATE_BURST: ${LOGIN_RATE_BURST:-20}" in text
