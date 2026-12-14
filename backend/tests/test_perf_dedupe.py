"""#1422 A182 第 0 批：后端去重复计算。

① 服务产品配置指纹限频：TTL 内多次 catalog() 不再 glob+stat；TTL 过后、换目录时重新按文件指纹算。
② /api/health 探测结果进程内缓存（命中缓存不再探测），各探测并行。
③ GET /api/projects/health 一次给出本人各项目的健康卡，只含本人所在项目（SQL 条数不随项目数增长见 test_n1_bounded）。
"""
import time
from pathlib import Path

from app.api import health as health_api
from app.main import app
from app.products import config

from .conftest import create_user, logged_in_client


def test_catalog_stamp_ttl_skips_stat(monkeypatch):
    monkeypatch.setattr(config, "STAMP_TTL", 3.0)
    monkeypatch.setattr(config, "_stamp_memo", None)
    config.catalog()
    calls = {"n": 0}
    real = Path.glob

    def counting(self, *a, **k):
        calls["n"] += 1
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "glob", counting)       # 走查 R4：每次 catalog() 原本 4 次 glob + 逐文件 stat
    for _ in range(20):
        config.catalog()
    assert calls["n"] == 0


def test_catalog_stamp_refreshes_after_ttl(monkeypatch):
    monkeypatch.setattr(config, "STAMP_TTL", 3.0)
    monkeypatch.setattr(config, "_stamp_memo", None)
    base = config.catalog_dir()
    fresh = config._stamp(base)
    monkeypatch.setattr(config, "_stamp_memo", (str(base), time.monotonic(), ("stale",)))
    assert config._stamp(base) == ("stale",)                  # TTL 内直接用上次的指纹
    monkeypatch.setattr(config, "_stamp_memo", (str(base), time.monotonic() - 10, ("stale",)))
    assert config._stamp(base) == fresh                       # 过期后重新按文件指纹算


def test_catalog_stamp_keyed_by_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "STAMP_TTL", 3.0)
    monkeypatch.setattr(config, "_stamp_memo", None)
    real = config._stamp(config.catalog_dir())
    (tmp_path / "products").mkdir()
    other = config._stamp(tmp_path)
    assert other != real and other[0] == str(tmp_path)


def test_health_cached(monkeypatch):
    monkeypatch.setattr(health_api, "HEALTH_TTL", 10.0)
    monkeypatch.setattr(health_api, "_memo", None)
    calls = {"n": 0}

    def probe() -> str:
        calls["n"] += 1
        return "ok"

    monkeypatch.setattr(health_api, "_redis", probe)
    first = health_api.health()
    for _ in range(5):
        assert health_api.health()["checks"] == first["checks"]
    assert calls["n"] == 1
    monkeypatch.setattr(health_api, "_memo", (time.monotonic() - 11, first["checks"]))
    health_api.health()
    assert calls["n"] == 2


def test_health_probes_parallel(monkeypatch):
    monkeypatch.setattr(health_api, "HEALTH_TTL", 0)

    def slow() -> str:
        time.sleep(0.4)
        return "ok"

    for name in ("_redis", "_worker"):
        monkeypatch.setattr(health_api, name, slow)
    monkeypatch.setattr(health_api.storage, "health", slow)
    t = time.monotonic()
    health_api.health()
    assert time.monotonic() - t < 1.0      # 串行至少 1.2 秒


def test_projects_health_bulk_members_only():
    member = create_user({"consultant"}, projects={"BANK-A": "member"})
    client = logged_in_client(app, member)
    try:
        r = client.get("/api/projects/health")
        assert r.status_code == 200
        body = r.json()
        assert set(body) == {"BANK-A"}
        one = client.get("/api/projects/BANK-A/health").json()
        assert body["BANK-A"]["light"] == one["light"]
        assert [x["axis"] for x in body["BANK-A"]["lights"]] == [x["axis"] for x in one["lights"]]
    finally:
        client.close()
