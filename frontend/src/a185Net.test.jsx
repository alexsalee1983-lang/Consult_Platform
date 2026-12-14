// issue 1426（A185 第 1 批 BS03/BS09/BS05）：请求超时与可取消、断网提示条、取数失败与“空”分开。只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { api, GET_TIMEOUT_MS, NET_EVENT, withSignal } from "./api.js";
import { NET_DOWN_TEXT, NET_UP_TEXT, NetBanner, useFails } from "./components/common.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const realFetch = globalThis.fetch;
let root, el;
afterEach(() => {
  globalThis.fetch = realFetch;
  vi.useRealTimers();
  if (root) act(() => root.unmount());
  el?.remove();
  root = el = null;
});
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
// 挂起直到被 abort 的 fetch
const hanging = () => vi.fn((_, init) => new Promise((_, reject) => {
  init.signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
}));

test("GET 默认 20 秒超时，抛中文 ApiError(0)", async () => {
  vi.useFakeTimers();
  globalThis.fetch = hanging();
  const p = api.projects().catch((e) => e);
  await vi.advanceTimersByTimeAsync(GET_TIMEOUT_MS + 10);
  const e = await p;
  expect(e.status).toBe(0);
  expect(e.message).toMatch(/网络慢.*20 秒/);
  expect(e.cancelled).toBeFalsy();
});

test("修改类请求不设超时（避免重复提交），带 signal", async () => {
  vi.useFakeTimers();
  globalThis.fetch = hanging();
  let settled = false;
  api.createProject({ code: "BANK-A-01" }).then(() => {}, () => {}).finally(() => { settled = true; });
  await vi.advanceTimersByTimeAsync(GET_TIMEOUT_MS * 3);
  expect(settled).toBe(false);
  expect(globalThis.fetch.mock.calls[0][1].signal).toBeTruthy();
});

test("网络不通转成中文，不再出英文 Failed to fetch，并广播连接中断", async () => {
  globalThis.fetch = vi.fn(async () => { throw new TypeError("Failed to fetch"); });
  const seen = [];
  const f = (e) => seen.push(e.detail.ok);
  window.addEventListener(NET_EVENT, f);
  const e = await api.projects().catch((x) => x);
  window.removeEventListener(NET_EVENT, f);
  expect(e.status).toBe(0);
  expect(e.message).toMatch(/网络不通/);
  expect(e.message).not.toMatch(/Failed/);
  expect(seen).toEqual([false]);
});

test("withSignal 让这次调用可取消：取消抛 cancelled，不算失败", async () => {
  globalThis.fetch = hanging();
  const ctl = new AbortController();
  const p = withSignal(ctl.signal, () => api.projects()).catch((e) => e);
  ctl.abort();
  const e = await p;
  expect(e.cancelled).toBe(true);
});

test("断网条：连续 2 次连不上才显示，恢复后显示已恢复再收起", async () => {
  vi.useFakeTimers();
  const box = await render(<NetBanner upMs={1000} />);
  const net = (ok) => act(() => { window.dispatchEvent(new CustomEvent(NET_EVENT, { detail: { ok } })); });
  net(false);
  expect(box.textContent).toBe("");
  net(false);
  expect(box.textContent).toBe(NET_DOWN_TEXT);
  net(true);
  expect(box.textContent).toBe(NET_UP_TEXT);
  await act(async () => { await vi.advanceTimersByTimeAsync(1100); });
  expect(box.textContent).toBe("");
  act(() => { window.dispatchEvent(new Event("offline")); });
  expect(box.textContent).toBe(NET_DOWN_TEXT);
  act(() => { window.dispatchEvent(new Event("online")); });
  expect(box.textContent).toBe(NET_UP_TEXT);
});

function Probe({ h }) {
  const { bad, load } = useFails();
  h.bad = bad;
  h.load = load;
  return null;
}

test("useFails：卸载即取消在飞请求，结果丢弃、不标失败；失败才标记", async () => {
  globalThis.fetch = hanging();
  const h = { got: [] };
  await render(<Probe h={h} />);
  let done;
  act(() => { done = h.load("p", () => api.projects(), (x) => h.got.push(x)); });
  expect(globalThis.fetch.mock.calls[0][1].signal.aborted).toBe(false);
  act(() => root.unmount());
  root = null;
  await done;
  expect(globalThis.fetch.mock.calls[0][1].signal.aborted).toBe(true);
  expect(h.got).toEqual([]);
  expect(h.bad.p).toBeFalsy();

  globalThis.fetch = vi.fn(async () => new Response("{}", { status: 500 }));
  await render(<Probe h={h} />);
  await act(async () => { await h.load("q", () => api.projects(), (x) => h.got.push(x)); });
  expect(h.bad.q).toBe(true);
  expect(h.got).toEqual([]);
});
