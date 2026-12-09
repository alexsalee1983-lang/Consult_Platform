// #857：槽位认可、统一域复核页。接口一律打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", () => ({ useAuth: () => ({ user: { username: "zj-test", roles: ["knowledge_expert"] } }) }));
const { default: KbSignoff } = await import("./KbSignoff.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
const Tasks = () => <div>我的任务页 {useLocation().state?.notice}</div>;
const at = (path) => <MemoryRouter initialEntries={[path]}><Routes>
  <Route path="/my-tasks" element={<Tasks />} /><Route path="*" element={<KbSignoff />} /></Routes></MemoryRouter>;
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));
const pick = async (sel, value) => act(async () => {
  Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set.call(sel, value);
  sel.dispatchEvent(new Event("change", { bubbles: true }));
});

const DATA = {
  cards: [{ ref_id: 11, product: "SOC", deliverable: "D4", assignee: "zj-test", slots: [
    { id: "d4-a", chapter: "SOC.D4.ch1", type: "MTD", query: "虚拟检索词甲", need: 2, required: false, checkpoint: "SOC.MET.02", layer: "方法" },
    { id: "d4-b", chapter: "SOC.D4.ch2", type: "PIT", query: "虚拟检索词乙", need: 1, required: false, checkpoint: "SOC.MET.03", layer: "实践" }] }],
  domains: { pending: true, mine: true, reviewers: ["zj-test"], items: [{ key: "GOV", name: "治理与战略" }, { key: "NET", name: "网络与边界" }] },
};

test("槽位认可：逐条下结论后提交，只交已选的", async () => {
  stub.kbSignoff = vi.fn(async () => DATA);
  stub.kbSignSlots = vi.fn(async () => ({ signed: 1 }));
  const c = await render(at("/kb/signoff?card=11"));
  expect(c.textContent).toContain("SOC D4 · 2 个待认可");
  expect(btn(c, "提交结论").disabled).toBe(true);
  await pick(c.querySelector('select[aria-label="d4-a 结论"]'), "accept");
  await act(async () => btn(c, "提交结论").click());
  expect(stub.kbSignSlots).toHaveBeenCalledWith(11, [{ id: "d4-a", decision: "accept" }]);
  expect(c.textContent).toContain("SOC D4");                 // 还有槽位没结论：留在本卡
});

test("A156：单卡进来的槽位卡全部有结论后回我的任务并提示已收 1 张", async () => {
  let left = DATA;
  stub.kbSignoff = vi.fn(async () => left);
  stub.kbSignSlots = vi.fn(async () => { left = { ...DATA, cards: [] }; return { signed: 2 }; });
  const c = await render(at("/kb/signoff?card=11"));
  await pick(c.querySelector('select[aria-label="d4-a 结论"]'), "accept");
  await pick(c.querySelector('select[aria-label="d4-b 结论"]'), "accept");
  await act(async () => btn(c, "提交结论").click());
  expect(c.textContent).toContain("我的任务页 已收 1 张");
});

test("统一域复核：改名带新名称，全部域一次提交", async () => {
  stub.kbSignoff = vi.fn(async () => DATA);
  stub.kbReviewDomains = vi.fn(async () => ({ reviewed: 2 }));
  const c = await render(at("/kb/signoff?domains=1"));
  await pick(c.querySelector('select[aria-label="NET 结论"]'), "rename");
  const input = c.querySelector('input[aria-label="NET 新名称"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, "网络与通信");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => btn(c, "提交复核").click());
  expect(stub.kbReviewDomains).toHaveBeenCalledWith([{ key: "GOV", decision: "accept" }, { key: "NET", decision: "rename", name: "网络与通信" }]);
  expect(c.textContent).toContain("我的任务页 已收 1 张");     // A156：从复核卡进来的，提交后回我的任务
});

test("B76 统一域复核：驳回要写理由，理由随结论提交", async () => {
  stub.kbSignoff = vi.fn(async () => DATA);
  stub.kbReviewDomains = vi.fn(async () => ({ reviewed: 2 }));
  const c = await render(at("/kb/signoff?domains=1"));
  await pick(c.querySelector('select[aria-label="NET 结论"]'), "reject");
  expect(btn(c, "提交复核").disabled).toBe(true);
  const input = c.querySelector('input[aria-label="NET 理由"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, "与边界防护重叠");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => btn(c, "提交复核").click());
  expect(stub.kbReviewDomains).toHaveBeenCalledWith([{ key: "GOV", decision: "accept" }, { key: "NET", decision: "reject", note: "与边界防护重叠" }]);
});
