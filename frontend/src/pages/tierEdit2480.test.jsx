// issue 2480（总成附录 C 交付设置“改审阅级”，项目经理行内编辑写版本；2.7 乐观锁）：接口打桩，只用虚拟客户（BANK-A）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { DeliverySettingsPage } = await import("./Delivery.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const P = (allowed) => ({ code: "BANK-A", service: "数据安全差距分析", tier: "standard", phase: 1, week: 3, confirmations: [],
  allowed_actions: allowed, deliverables: [{ code: "D4", title: "现状评估报告", status: "draft" }, { code: "D9", title: "旧件", dropped: true }] });
const VIEW = { deliverable: "D4", level: "glance", level_name: "看", base: "glance", source: "rule", raised: "", rev: 3, by: "", at: "" };

async function open(p) {
  stub.project = async () => p;
  stub.customizations = async () => ({ items: [] });
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={["/project/BANK-A/settings?tab=custom"]}>
    <Routes><Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes></MemoryRouter>); });
  await tick(); await tick();
  return el.querySelector('[aria-label="审阅分级"]');
}

test("issue 2480 项目经理：每件一行，只能往上选，保存带所读版本号", async () => {
  stub.reviewTier = vi.fn(async () => VIEW);
  stub.raiseReviewTier = vi.fn(async () => ({ ...VIEW, level: "review", level_name: "审", raised: "review", rev: 4, by: "u1" }));
  const s = await open(P(["manage"]));
  expect(stub.reviewTier).toHaveBeenCalledTimes(1);   // 已撤的件不列
  expect(s.textContent).toContain("现状评估报告");
  const sel = s.querySelector('select[aria-label="D4 审阅级"]');
  expect([...sel.options].map((o) => o.value)).toEqual(["glance", "review", "sign"]);   // 只能升不能降
  const save = s.querySelector("button");
  expect(save.disabled).toBe(true);
  await act(async () => { sel.value = "review"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  await act(async () => { s.querySelector("button").click(); });
  await tick();
  expect(stub.raiseReviewTier).toHaveBeenCalledWith("BANK-A", "D4", "review", 3);
  expect(s.textContent).toContain("审");
  expect(s.textContent).toContain("v4");
  expect(s.querySelector('[role="status"]').textContent).toContain("已改");
});

test("issue 2480 版本冲突：提示别人改过并重新取数，不覆盖", async () => {
  stub.reviewTier = vi.fn(async () => VIEW);
  stub.raiseReviewTier = vi.fn(async () => { const e = new Error("审阅级已被他人更新"); e.status = 409; throw e; });
  const s = await open(P(["manage"]));
  const sel = s.querySelector('select[aria-label="D4 审阅级"]');
  await act(async () => { sel.value = "sign"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  await act(async () => { s.querySelector("button").click(); });
  await tick();
  expect(s.querySelector('[role="status"]').textContent).toContain("已被他人更新");
  expect(stub.reviewTier).toHaveBeenCalledTimes(2);
});

test("issue 2480 非项目经理只读：无下拉、无保存", async () => {
  stub.reviewTier = vi.fn(async () => VIEW);
  const s = await open(P([]));
  expect(s.textContent).toContain("看");
  expect(s.querySelector("select")).toBeNull();
  expect(s.querySelector("button")).toBeNull();
});
