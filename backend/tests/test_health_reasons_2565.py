"""#2565（总成 v3.7 附录 H.2）：/api/health 返回异常原因类别（不带地址与密钥）；
重排最近一次失败的粘滞状态由健康检查的探测通过后清除，不等下一次真实调用。"""
import httpx
import pytest
from fastapi.testclient import TestClient

from app.api import health as health_api
from app.core.config import get_settings
from app.main import app
from app.services import gateway


@pytest.mark.parametrize("status,want", [
    ("ok", None),
    ("not enabled", "not_enabled"),
    ("demo (LLM_BASE_URL 未配置)", "not_enabled"),
    ("down: HTTP 401", "auth_rejected"),
    ("down: 重排请求被拒绝 HTTP 403", "auth_rejected"),
    ("down: 最近一次重排失败（模型服务拒绝请求：HTTP 402）", "billing"),
    ("down: ReadTimeout", "timeout"),
    ("down: 最近一次重排失败（模型服务连接失败：ConnectTimeout）", "timeout"),
    ("down: ConnectError", "unreachable"),
    ("down: OperationalError", "unreachable"),
    ("down: 没有在线的 worker", "unreachable"),
    ("down: 模型平台上没有 chat-model", "other"),
])
def test_reason_category(status, want):
    assert health_api.reason_of(status) == want


def test_health_carries_reason_categories(monkeypatch):
    monkeypatch.setattr(health_api, "HEALTH_TTL", 0)
    monkeypatch.setattr(health_api, "_probes", lambda: {
        "database": lambda: "ok", "rerank": lambda: "down: 重排请求被拒绝 HTTP 402", "embedding": lambda: "not enabled"})
    with TestClient(app) as client:
        body = client.get("/api/health").json()
    assert body["reasons"] == {"rerank": "billing", "embedding": "not_enabled"}
    assert body["reason_labels"]["billing"] == "欠费" and body["reason_labels"]["auth_rejected"] == "密钥被拒"
    assert "example" not in str(body["reasons"])


def test_rerank_sticky_failure_cleared_by_probe(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "rerank_base_url", "https://rerank.example/v1")
    monkeypatch.setattr(s, "rerank_model", "bge-reranker-v2-m3")
    state = {"rerank": 200, "probes": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/rerank"):
            state["probes"] += 1
            if state["rerank"] != 200:
                return httpx.Response(state["rerank"], json={"message": "余额不足"})
            return httpx.Response(200, json={"results": [{"index": 0, "relevance_score": 0.9}]})
        return httpx.Response(200, json={"data": [{"id": "bge-reranker-v2-m3"}]})

    gateway.set_transport(httpx.MockTransport(handler))
    try:
        state["rerank"] = 402
        with pytest.raises(gateway.GatewayError):
            gateway.rerank("值班", ["交接"])
        assert gateway.rerank_availability().startswith("down: 最近一次重排失败")
        n = state["probes"]
        assert gateway.rerank_availability().startswith("down") and state["probes"] == n   # 复查结果有缓存，不频繁打收费接口
        state["rerank"] = 200                              # 服务恢复，没有真实调用
        gateway._health_cache.clear()
        assert gateway.rerank_availability() == "ok"       # 健康检查探测通过即清粘滞
        assert gateway._rerank_last.get(s.rerank_base_url) is None
    finally:
        gateway.set_transport(None)
