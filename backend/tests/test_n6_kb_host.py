"""#2265 N6-1：测试机环境 K（常驻知识生产）的资源限值做成仓库配置项。

核对 deploy/kb-host/ 下的 compose 覆盖文件和 env 示例：限 CPU、内存（取值来自环境变量，可在 .env 调），
CPU 权重低于 PR 测试环境；env 示例固定项目名 cp-kb、端口 8580/8581/8582、模型并发上限非 0；
测试交接规范环境表有 K 行且写明不测 PR、清理绝对不删。
"""

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
KB_HOST = REPO / "deploy" / "kb-host"
LIMITED = ("postgres", "backend", "worker", "embed", "rerank")


def _env() -> dict[str, str]:
    out: dict[str, str] = {}
    for line in (KB_HOST / "env.kb-host.example").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Z0-9_]+)=(.*)$", line.strip())
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def test_override_limits_cpu_and_memory_from_env():
    base = yaml.safe_load((REPO / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    over = yaml.safe_load((KB_HOST / "docker-compose.override.yml").read_text(encoding="utf-8"))["services"]
    for name in LIMITED:
        assert name in base, name
        limits = over[name]["deploy"]["resources"]["limits"]
        assert str(limits["cpus"]).startswith("${KB_HOST_"), name
        assert str(limits["memory"]).startswith("${KB_HOST_"), name
        # CPU 争用时让 PR 测试环境优先（Docker 默认权重 1024）
        assert int(str(over[name]["cpu_shares"])) < 1024, name
    assert set(over) <= set(base)


def test_env_example_project_ports_and_model_concurrency():
    env = _env()
    assert env["COMPOSE_PROJECT_NAME"] == "cp-kb"
    assert (env["WEB_PORT"], env["BACKEND_DEBUG_PORT"], env["WEB_TLS_PORT"]) == ("8580", "8581", "8582")
    assert int(env["LLM_MAX_CONCURRENCY"]) > 0
    for name in LIMITED:
        key = name.upper()
        assert f"KB_HOST_{key}_CPUS" in env and f"KB_HOST_{key}_MEMORY" in env, name
    assert env["APP_ENV"] == "test"  # 不是生产：外部模型只处理虚拟数据与公开资料


def test_handoff_spec_lists_env_k():
    text = (REPO / "docs" / "测试交接规范.md").read_text(encoding="utf-8")
    row = next(line for line in text.splitlines() if line.startswith("| K |"))
    assert "~/cp-kb" in row and "8580 / 8581 / 8582" in row
    assert "不测 PR" in row and "绝对不删" in row
