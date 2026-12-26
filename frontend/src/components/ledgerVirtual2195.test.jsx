// 六期 issue 2195（总成 2.7 长列表虚拟化）：回收台账超 100 行接入 useVirtual，只渲染可见窗口，上下占位行撑高。接口打桩，只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => (stub[k] || (() => new Promise(() => {})))(...a) }),
}));
const { Ledger } = await import("./CollectSummary.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={["/project/BANK-A/n2-run?tab=collect&f=all"]}><Ledger code="BANK-A" /></MemoryRouter>); });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const item = (i) => ({ code: `R-${i}`, name: `资料 ${i}`, provider: i % 2 ? "科技部" : "运维部", status: "stored", overdue: false, due_on: "2027-01-05" });

test("台账 300 行只渲染可见窗口，上下用占位行撑高，滚动容器限高", async () => {
  stub.materials = async () => ({ items: Array.from({ length: 300 }, (_, i) => item(i)), refusal: "" });
  const c = await render();
  const tb = c.querySelector('[aria-label="回收台账清单"] tbody');
  const real = tb.querySelectorAll("tr:not([aria-hidden])");
  expect(real.length).toBeGreaterThan(0);
  expect(real.length).toBeLessThan(60);
  expect(tb.querySelector("tr.vpad[aria-hidden]")).toBeTruthy();
  expect(c.querySelector(".tbl-wrap[data-vbox]")).toBeTruthy();
  expect(tb.querySelector("tr.grp").textContent).toContain("300");
});

test("台账不超 100 行不虚拟化：全部渲染、无占位行", async () => {
  stub.materials = async () => ({ items: Array.from({ length: 40 }, (_, i) => item(i)), refusal: "" });
  const c = await render();
  const tb = c.querySelector('[aria-label="回收台账清单"] tbody');
  expect(tb.querySelectorAll("tr:not(.grp)").length).toBe(40);
  expect(tb.querySelector("tr.vpad")).toBeNull();
  expect(c.querySelector("[data-vbox]")).toBeNull();
});
