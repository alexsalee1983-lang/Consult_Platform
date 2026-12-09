"""六期 #1110：死接口对账脚本的核心函数在真实应用上返回结构化结果。"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load():
    spec = importlib.util.spec_from_file_location("route_audit", ROOT / "scripts" / "route_audit.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_audit_returns_structured_result():
    from app.main import app

    res = _load().audit(app)
    assert set(res) == {"total", "frontend", "tests_only", "unreferenced"}
    assert res["total"] == len(res["frontend"]) + len(res["tests_only"]) + len(res["unreferenced"]) > 100
    assert ("GET", "/api/my-tasks") in res["frontend"]
    assert all(isinstance(m, str) and p.startswith("/api/") for m, p in res["unreferenced"])


def test_segment_matching_treats_params_as_wildcards():
    mod = _load()
    assert mod._same(mod._segments("/api/projects/{code}/pm"), mod._segments("/api/projects/${code}/pm?x=1"))
    assert not mod._same(mod._segments("/api/a/b"), mod._segments("/api/a"))
