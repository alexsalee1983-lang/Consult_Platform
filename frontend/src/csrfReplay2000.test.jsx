// #2000：别的标签页重新登录后本页 CSRF 令牌过期——发消息先取回新令牌再重放一次；换了账号或仍失败提示刷新。只用虚拟数据。
import { afterEach, expect, test, vi } from "vitest";
import { api, sendMessage, setCsrfToken } from "./api.js";

const sse = (text) => new Response(`event: delta\ndata: ${JSON.stringify({ text })}\n\nevent: done\ndata: {"ok":true}\n\n`, { status: 200 });
const json = (status, body) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const CSRF403 = () => json(403, { detail: "请求缺少有效的 CSRF 令牌，请刷新页面后重试" });

// 服务端：会话令牌为 server.token，用户为 server.user；带错令牌的修改类请求 403
function server(state) {
  const calls = [];
  vi.stubGlobal("fetch", vi.fn(async (url, init = {}) => {
    const h = init.headers || {};
    calls.push({ url, method: init.method || "GET", token: h["X-CSRF-Token"] });
    if (url === "/api/auth/me") return json(200, { username: state.user, csrf_token: state.token });
    if (h["X-CSRF-Token"] !== state.token) return CSRF403();
    return url.includes("/messages") ? sse("好") : json(200, { ok: true });
  }));
  return calls;
}
afterEach(() => { vi.unstubAllGlobals(); setCsrfToken(""); });

test("令牌轮换后发消息：取回新令牌重放一次，成功", async () => {
  setCsrfToken("old", "u1");
  const calls = server({ user: "u1", token: "new" });
  const parts = [];
  const done = await sendMessage(7, "你好", (t) => parts.push(t));
  expect(done).toEqual({ ok: true });
  expect(parts).toEqual(["好"]);
  expect(calls.filter((c) => c.url.includes("/messages")).map((c) => c.token)).toEqual(["old", "new"]);
});

test("send()：修改类请求同样刷新令牌重放一次", async () => {
  setCsrfToken("old", "u1");
  const calls = server({ user: "u1", token: "new" });
  await expect(api.logout()).resolves.toEqual({ ok: true });
  expect(calls.filter((c) => c.method === "POST").map((c) => c.token)).toEqual(["old", "new"]);
});

test("仍失败或换了账号：不重放，提示登录状态已变化", async () => {
  setCsrfToken("old", "u1");
  let calls = server({ user: "u2", token: "new" });   // 别的标签页登录了另一个账号
  await expect(sendMessage(7, "你好", () => {})).rejects.toThrow("登录状态已变化，请刷新页面后重试");
  expect(calls.filter((c) => c.url.includes("/messages"))).toHaveLength(1);
  vi.unstubAllGlobals();
  setCsrfToken("same", "u1");
  calls = server({ user: "u1", token: "same" });
  vi.mocked(fetch).mockImplementation(async (url) => (url === "/api/auth/me" ? json(200, { username: "u1", csrf_token: "same" }) : CSRF403()));
  await expect(sendMessage(7, "你好", () => {})).rejects.toThrow("登录状态已变化");
});

test("令牌为空不发空的 X-CSRF-Token 头", async () => {
  const calls = server({ user: "u1", token: "t" });
  await sendMessage(7, "你好", () => {});
  expect(calls[0].token).toBeUndefined();
  expect(calls.filter((c) => c.url.includes("/messages")).at(-1).token).toBe("t");
});
