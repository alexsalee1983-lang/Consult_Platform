"""#1391（#1388 3c 续）：backend / worker 容器根文件系统只读，只有 /tmp（tmpfs）可写。

容器内应用账号（uid 10001）原本就只能写 /tmp：代码、md、配置归 root；知识资料目录只读挂载；文件走 MinIO。
这里核对 compose 配置，以及几个已知写路径都落在 /tmp 下。tmpfs 不能用 docker cp 取文件，脚本和文档改用 exec cat。
"""

import re
from pathlib import Path

import yaml

from app import worker

REPO = Path(__file__).resolve().parents[2]


def _compose() -> dict:
    return yaml.safe_load((REPO / "docker-compose.yml").read_text(encoding="utf-8"))


def test_backend_and_worker_rootfs_readonly_with_tmp_tmpfs():
    services = _compose()["services"]
    for name in ("backend", "worker"):
        svc = services[name]
        assert svc.get("read_only") is True, name
        tmpfs = svc.get("tmpfs") or []
        assert any(t.split(":", 1)[0] == "/tmp" for t in tmpfs), name  # nosec B108  只核对 compose 配置里的 tmpfs 挂载点，不读写文件


def test_known_write_paths_under_tmp():
    # worker 心跳文件（容器健康检查读它）
    assert worker.ALIVE_FILE.as_posix().startswith("/tmp/")  # nosec B108  断言路径前缀，不读写文件
    hc = " ".join(_compose()["services"]["worker"]["healthcheck"]["test"])
    assert "/tmp/worker.alive" in hc  # nosec B108  断言健康检查命令文本，不读写文件


def test_no_docker_cp_from_container_tmp():
    """docker cp 读不到 tmpfs 里的文件：脚本和文档不得再用 compose cp backend:/tmp/...。"""
    bad = []
    for p in [*REPO.joinpath("scripts").rglob("*.sh"), *REPO.joinpath("docs").rglob("*.md"),
              *REPO.joinpath(".github").rglob("*.yml")]:
        text = p.read_text(encoding="utf-8", errors="ignore")
        if re.search(r"(compose|docker) cp\s+\S*(backend|worker)\S*:/tmp/", text):
            bad.append(p.relative_to(REPO).as_posix())
    assert not bad, bad
