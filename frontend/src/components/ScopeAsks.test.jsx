// 六期 去老代码⑥（issue 924）：老需求页删后，待确认的客户要求与变更单在 交付管理 › 变更 办（接口打桩，只用虚拟客户 BANK-A）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
const stub = {};
vi.mock("../api.js", async (orig) => ({ ...(await orig()), api: new Proxy({}, { get: (_, k) => stub[k] }) }));
const { default: ScopeAsks } = await import("./ScopeAsks.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; calls.length = 0; for (const k of Object.keys(stub)) delete stub[k]; });
async function render() {
  el = document.createElement("div");
  document.body.appendChild(el);
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><ScopeAsks code="BANK-A" /></MemoryRouter>); });
  return el;
}
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

function stubAll() {
  stub.customizations = async () => ({ items: [
    { id: 3, code: "C-3", text: "统一称“安全运营中心”", source_name: "合同", status: "active", status_name: "生效" },
    { id: 4, code: "C-4", text: "报告加英文摘要", source_name: "顾问对话", status: "pending_pm", status_name: "待项目经理确认", card_id: 41 }] });
  stub.changeOrders = async () => ({ items: [
    { id: 7, code: "CO-7", request: "加做一次复测", affects: ["D6"], status: "draft", status_name: "待项目经理确认" },
    { id: 8, code: "CO-8", request: "旧需求", affects: [], status: "effective", status_name: "已生效" }] });
  stub.resolve = async (...a) => { calls.push(["resolve", ...a]); return {}; };
  stub.decideChangeOrder = async (...a) => { calls.push(["decide", ...a]); return {}; };
}

test("待你确认只列待定的客户要求，可确认或不采纳；生效的不列", async () => {
  stubAll();
  const c = await render();
  const ask = c.querySelector('section[aria-label="待你确认"]');
  expect(ask.textContent).toContain("报告加英文摘要");
  expect(ask.textContent).not.toContain("安全运营中心");
  const ok = [...ask.querySelectorAll("button")].find((b) => b.textContent === "确认");
  await act(async () => { ok.click(); });
  await tick();
  expect(calls).toEqual([["resolve", 41, { choice: "A" }]]);
});

test("变更单：项目经理确认走 decide 接口；已生效的只显示状态", async () => {
  stubAll();
  const c = await render();
  const sec = c.querySelector('section[aria-label="变更单"]');
  expect(sec.textContent).toContain("加做一次复测");
  expect(sec.textContent).toContain("已生效");
  const ok = [...sec.querySelectorAll("button")].find((b) => b.textContent === "确认");
  await act(async () => { ok.click(); });
  await tick();
  expect(calls).toEqual([["decide", "BANK-A", 7, "confirm"]]);
  expect(c.textContent).not.toContain("Agent");
});

test("取数失败显示“没取到 · 重试”，不当成没有待确认", async () => {
  stubAll();
  stub.customizations = async () => { throw new Error("x"); };
  const c = await render();
  expect(c.textContent).toContain("重试");
  expect(c.textContent).not.toContain("没有待你确认的");
});

test("都处理完：两块都给空状态", async () => {
  stub.customizations = async () => ({ items: [] });
  stub.changeOrders = async () => ({ items: [] });
  const c = await render();
  expect(c.textContent).toContain("没有待你确认的");
  expect(c.textContent).toContain("没有变更单");
});

test("六期 1199 第17项：变更单标题用“变更单（第 N 份）”，有 code 也不露 CO-id", async () => {
  stubAll();
  stub.changeOrders = async () => ({ items: [
    { id: 7, code: "CO-7", request: "加做一次复测", affects: [], verdict: "formal", status: "agreement", status_name: "待补充协议" }] });
  stub.clientFiles = async () => ({ exports: [] });
  const c = await render();
  await tick();
  expect(c.textContent).toContain("变更单（第 1 份）");
  expect(c.textContent).not.toContain("CO-7");
});
