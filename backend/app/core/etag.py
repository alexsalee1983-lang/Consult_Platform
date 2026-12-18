"""ETag / 304（六期 A251，总成 2.7 第 3 条）：GET /api/ 的 200 JSON 响应带强 ETag（响应体摘要），
请求带 If-None-Match 且命中时回 304、不回响应体。前端“先显示、后刷新”拿缓存渲染后回源校验，未变就不重渲染。

只处理 GET、/api/ 开头、状态 200、application/json、没有 Cache-Control: no-store 的响应；下载、流式、出错一律原样放行。
响应头加 Cache-Control: private, no-cache：浏览器可以存，但每次都要回源校验，不会拿过期数据当真。
ETag 是响应体的 blake2b 摘要（不含任何原文），各账号响应体不同 ETag 就不同。
"""
from __future__ import annotations

import hashlib


def _tags(header: str) -> set[str]:
    return {t.strip().removeprefix("W/") for t in header.split(",") if t.strip()}


class ETagMiddleware:
    def __init__(self, app) -> None:  # noqa: ANN001
        self.app = app

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001
        if scope["type"] != "http" or scope["method"] != "GET" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        inm = next((v.decode("latin-1") for k, v in scope.get("headers", []) if k == b"if-none-match"), "")
        start: dict | None = None
        chunks: list[bytes] = []

        async def wrapped(message) -> None:  # noqa: ANN001
            nonlocal start
            if message["type"] == "http.response.start":
                headers = {k.lower(): v for k, v in message.get("headers", [])}
                if (message["status"] == 200 and headers.get(b"content-type", b"").startswith(b"application/json")
                        and b"no-store" not in headers.get(b"cache-control", b"") and b"etag" not in headers):
                    start = message   # 先攒着，等响应体齐了算 ETag
                    return
                await send(message)
                return
            if start is None or message["type"] != "http.response.body":
                await send(message)
                return
            chunks.append(message.get("body", b""))
            if message.get("more_body", False):
                return
            body = b"".join(chunks)
            tag = '"' + hashlib.blake2b(body, digest_size=12).hexdigest() + '"'
            keep = [(k, v) for k, v in start.get("headers", []) if k.lower() != b"cache-control"]
            extra = [(b"etag", tag.encode()), (b"cache-control", b"private, no-cache")]
            if inm and (tag in _tags(inm) or inm.strip() == "*"):
                keep = [(k, v) for k, v in keep if k.lower() not in (b"content-length", b"content-type")]
                await send({"type": "http.response.start", "status": 304, "headers": keep + extra})
                await send({"type": "http.response.body", "body": b""})
                return
            await send({**start, "headers": keep + extra})
            await send({"type": "http.response.body", "body": body})

        await self.app(scope, receive, wrapped)
