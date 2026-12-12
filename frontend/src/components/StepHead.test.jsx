// issue 1233（54-v4 head / RACI / notready / M.reopen）：工序页横切——页头三格、三态、还不能开始、重新打开；取数失败不吞（DeliveryBrief）。
// 接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { MemoryRouter } from "react-router";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const who = { username: "lz" };
vi.mock("../auth.jsx", () => ({ useAuth: () => ({ user: who }) }));
const ask = vi.fn(async () => "客户书面确认 BG-02 为正式变更");
vi.mock("./ConfirmDialog.jsx", () => ({ askConfirm: (o) => ask(o) }));
const { default: StepHead } = await import("./StepHead.jsx");
const { default: DeliveryBrief } = await import("./DeliveryBrief.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; ask.mockClear(); who.username = "lz"; });

const MS = [{ username: "lz", display_name: "林舟", project_role: "manager" }, { username: "xq", display_name: "许晴", project_role: "member" }];
// 关口：启动、调研已过，分析当前
const PANO = { columns: [{ status: "done" }, { status: "done" }, { status: "cur" }, { status: "next" }, { status: "next" }], nodes: [] };
const proj = (d4 = "signed") => ({ code: "BANK-A", depth: "standard", deliverables: [{ code: "D4", status: d4 }] });
function stubs(p = proj()) {
  stub.project = vi.fn(async () => p);
  stub.panorama = vi.fn(async () => PANO);
  stub.members = vi.fn(async () => MS);
}
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent === t);

test("页头三格取团队表；已完成的报告页项目经理可重新打开（原因必填，逐份重开）", async () => {
  stubs();
  stub.reopenDeliverable = vi.fn(async () => ({ code: "D4", status: "drafting" }));
  const c = await render(<StepHead code="BANK-A" seg="n3-report" />);
  const r = c.querySelector('[aria-label="页头三格"]');
  expect(r.textContent).toContain("录入许晴（顾问起草）");
  expect(r.textContent).toContain("审阅林舟复核 → 知识专家审阅");
  expect(r.textContent).toContain("签字 / 客户确认林舟签署 · 客户确认");
  expect(r.textContent).toContain("写签分离");
  expect(c.querySelector('[aria-label="工序状态"]').textContent).toContain("已完成");
  await act(async () => { btn(c, "重新打开").click(); });
  expect(ask.mock.calls[0][0].reason).toContain("必填");
  expect(stub.reopenDeliverable).toHaveBeenCalledWith("BANK-A", "D4", "客户书面确认 BG-02 为正式变更");
  expect(c.textContent).toContain("v+1 草稿");
});

test("非项目经理看不到重新打开按钮；未签署的完成态不给按钮", async () => {
  who.username = "xq";
  stubs();
  let c = await render(<StepHead code="BANK-A" seg="n3-report" />);
  expect(btn(c, "重新打开")).toBeUndefined();
  expect(c.textContent).toContain("请项目经理重新打开");
  act(() => root.unmount()); el.remove();
  who.username = "lz";
  stubs(proj("drafting"));
  c = await render(<StepHead code="BANK-A" seg="n3-report" />);
  expect(c.querySelector('[aria-label="工序状态"]').textContent).toContain("作业中");
  expect(btn(c, "重新打开")).toBeUndefined();
});

test("未就绪显示“还不能开始”并说等什么；交付管理等非工序页不显示", async () => {
  stubs();
  let c = await render(<StepHead code="BANK-A" seg="n4-meet" />);
  expect(c.querySelector('[aria-label="工序状态"]').textContent).toContain("未就绪");
  expect(c.querySelector('[aria-label="还不能开始"]').textContent).toContain("等待：中期汇报完成");
  act(() => root.unmount()); el.remove();
  stubs();
  c = await render(<StepHead code="BANK-A" seg="docs" />);
  expect(c.textContent).toBe("");
  expect(stub.project).not.toHaveBeenCalled();
});

test("取数失败不吞：页头和交付管理摘要都显示“没取到，重试”，重试再取", async () => {
  stubs();
  stub.panorama = vi.fn(async () => { throw new Error("502"); });
  let c = await render(<StepHead code="BANK-A" seg="n3-report" />);
  expect(c.querySelector('[role="alert"]').textContent).toContain("工序状态与分工：这部分没取到");
  act(() => root.unmount()); el.remove();
  stub.pm = vi.fn(async () => { throw new Error("502"); });
  stub.intake = vi.fn(async () => ({}));
  stub.changeOrders = vi.fn(async () => ({}));
  c = await render(<MemoryRouter><DeliveryBrief code="BANK-A" /></MemoryRouter>);
  expect(c.querySelector('[role="alert"]').textContent).toContain("计划与人日：这部分没取到");
  await act(async () => { btn(c, "重试").click(); });
  expect(stub.pm).toHaveBeenCalledTimes(2);
});
