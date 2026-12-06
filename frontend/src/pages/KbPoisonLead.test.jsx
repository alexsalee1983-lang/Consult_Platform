// 六期 A92：负责人从任务卡（/kb/poison?id=）直达事件审批；列表为空用公共 EmptyState。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", () => ({ useAuth: () => ({ user: { username: "lead2", roles: ["consultant", "project_lead"] } }) }));
const { default: KbPoison } = await import("./KbPoison.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; window.history.replaceState(null, "", "/"); });

const INC = { id: 9, trigger_label: "人工报告", scope_label: "批次", scope_value: "B-TEST-09", submitter: "u1",
  status: "proposed", status_label: "待咨询业务负责人批准", escalated: false, items: 1, frozen: 1,
  proposal: "clear", proposal_label: "清除", proposed_by: "kadmin", created_at: "2026-12-01T02:00:00Z" };

test("负责人从任务卡带 ?id= 进来，直接打开该事件并能批准", async () => {
  window.history.replaceState(null, "", "/kb/poison?id=9");
  stub.kbPoisonList = vi.fn(async () => [INC]);
  stub.kbPoisonDetail = vi.fn(async () => ({ ...INC, affected: [], submitter_record: null }));
  stub.kbPoisonDecide = vi.fn(async () => ({ ...INC, status: "closed" }));
  const c = await render(<KbPoison />);
  expect(c.querySelector("h1").textContent).toBe("投毒事件处置");
  expect(stub.kbPoisonDetail).toHaveBeenCalledWith(9);
  const approve = [...c.querySelectorAll("button")].find((b) => b.textContent === "批准");
  expect(approve).toBeTruthy();
  await act(async () => approve.click());
  expect(stub.kbPoisonDecide).toHaveBeenCalledWith(9, true, "");
});

test("没有事件时显示公共空状态", async () => {
  stub.kbPoisonList = vi.fn(async () => []);
  const c = await render(<KbPoison />);
  expect(c.querySelector(".empty").textContent).toContain("没有事件");
  expect(stub.kbPoisonDetail).toBeUndefined();
});
