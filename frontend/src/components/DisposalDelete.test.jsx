// 六期 #965：资料删除两步——项目经理在收尾“处置”发起（前三步完成后，输代号 + 勾声明），业务负责人终确认。接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: DisposalDelete } = await import("./DisposalDelete.jsx");
const { default: Deletions } = await import("../pages/Deletions.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.trim() === text);
function type(node, value) {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(node, value);
  node.dispatchEvent(new Event("input", { bubbles: true }));
}
const steps = (done) => ["accept", "retro", "archive"].map((key, i) => ({ key, name: ["验收", "复盘", "归档"][i], done }));

test("前三步未完成：发起资料删除不可点", async () => {
  stub.disposal = vi.fn(async () => ({ steps: steps(false), can_request_delete: false, deletion: null }));
  const c = await render(<DisposalDelete code="BANK-A" isManager />);
  expect(c.textContent).toContain("验收、复盘、归档完成后才能发起处置");
  expect(btn(c, "发起资料删除").disabled).toBe(true);
});

test("非项目经理只看分工说明", async () => {
  stub.disposal = vi.fn(async () => ({ steps: steps(true), can_request_delete: true, deletion: null }));
  const c = await render(<DisposalDelete code="BANK-A" isManager={false} />);
  expect(btn(c, "发起资料删除")).toBeUndefined();
  expect(c.textContent).toContain("由项目经理发起，业务负责人终确认");
});

test("项目经理输代号 + 勾声明后发起", async () => {
  stub.disposal = vi.fn(async () => ({ steps: steps(true), can_request_delete: true, deletion: null }));
  stub.requestDisposalDelete = vi.fn(async () => ({ id: 1, status: "pending" }));
  const c = await render(<DisposalDelete code="BANK-A" isManager />);
  await act(async () => btn(c, "发起资料删除").click());
  expect(btn(c, "发起").disabled).toBe(true);
  await act(async () => type(c.querySelector("input[aria-label='项目代号']"), "BANK-A"));
  expect(btn(c, "发起").disabled).toBe(true);                     // 还没勾声明
  await act(async () => c.querySelector("input[type=checkbox]").click());
  expect(btn(c, "发起").disabled).toBe(false);
  await act(async () => btn(c, "发起").click());
  expect(stub.requestDisposalDelete).toHaveBeenCalledWith("BANK-A", "BANK-A", true);
});

test("业务负责人终确认要再输代号 + 勾声明", async () => {
  const row = { id: 7, project_code: "BANK-A", status: "pending", tier: "standard", kind: "closeout",
    requested_by: "pm1", due_by: "2027-03-26", overdue: false, flowback_allowed: true };
  stub.deletions = vi.fn(async () => [row]);
  stub.deletion = vi.fn(async () => ({ ...row, pending_counts: { evidences: 3 }, flowback_suggested: [] }));
  stub.confirmDeletion = vi.fn(async () => ({}));
  const c = await render(<Deletions />);
  expect(c.textContent).toContain("结项处置（项目经理发起）");
  await act(async () => btn(c, "查看").click());
  const sel = c.querySelector("select");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set.call(sel, "none");
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(btn(c, "确认删除").disabled).toBe(true);
  await act(async () => type(c.querySelector("input[placeholder='BANK-A']"), "BANK-A"));
  expect(btn(c, "确认删除").disabled).toBe(true);
  await act(async () => c.querySelector("input[type=checkbox]").click());
  expect(btn(c, "确认删除").disabled).toBe(false);
  await act(async () => btn(c, "确认删除").click());
  expect(stub.confirmDeletion).toHaveBeenCalledWith(7, "none", [], "BANK-A", true);
});
