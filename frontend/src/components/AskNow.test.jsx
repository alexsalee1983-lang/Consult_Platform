// 六期 B49② 当下一问：操作成功后收到事件才取待答题；点选项即答并关闭；没题不弹；答不上不报错。虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { ASK_NOW_EVENT } = await import("../api.js");
const { default: AskNow } = await import("./AskNow.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><AskNow /></MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const Q = { id: 5, trigger: "override", trigger_name: "没按推荐选", question: "“范围确认”类确认卡你没按 Agent 推荐选，主要原因是？",
  options: ["客户实际情况与推荐前提不符", "公司惯例做法不同", "推荐依据过时或不准确", "跳过"], status: "asked" };

test("收到事件才取题；点选项即答并关闭", async () => {
  let n = 0;
  stub.askNowPending = () => { n += 1; return Promise.resolve({ question: Q }); };
  const sent = [];
  stub.askNowAnswer = (id, i) => { sent.push([id, i]); return Promise.resolve({}); };
  const c = await render();
  expect(n).toBe(0);
  expect(c.querySelector("dialog")).toBeNull();
  await act(async () => { window.dispatchEvent(new Event(ASK_NOW_EVENT)); });
  await tick();
  const dlg = c.querySelector('dialog[aria-label="当下一问"]');
  expect(dlg.textContent).toContain("范围确认");
  expect([...dlg.querySelectorAll("button")].map((b) => b.textContent)).toContain("跳过");
  await act(async () => { [...dlg.querySelectorAll("button")].find((b) => b.textContent === "公司惯例做法不同").click(); });
  await tick();
  expect(sent).toEqual([[5, 1]]);
  expect(c.querySelector("dialog")).toBeNull();
});

test("没有待答题不弹；作答失败也静默关闭", async () => {
  stub.askNowPending = () => Promise.resolve({ question: null });
  const c = await render();
  await act(async () => { window.dispatchEvent(new Event(ASK_NOW_EVENT)); });
  await tick();
  expect(c.querySelector("dialog")).toBeNull();
  stub.askNowPending = () => Promise.resolve({ question: Q });
  stub.askNowAnswer = () => Promise.reject(new Error("网络中断"));
  await act(async () => { window.dispatchEvent(new Event(ASK_NOW_EVENT)); });
  await tick();
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "跳过").click(); });
  await tick();
  expect(c.querySelector("dialog")).toBeNull();
});
