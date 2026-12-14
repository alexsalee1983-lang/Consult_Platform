// 六期 A151：删除记录对审计员只读可见、负责人可导出；删除页加载态与档位色；保留期到期提示有去处。接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["consultant", "project_lead"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "lead1", roles } }) }));
const { default: Deletions } = await import("./Deletions.jsx");
const { default: AuditDeletions } = await import("./AuditDeletions.jsx");
const { default: Retention } = await import("../components/Retention.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["consultant", "project_lead"]; });

const ROW = { id: 7, project_code: "BANK-A", tier: "strict", kind: "early", status: "done", requested_by: "pm1",
  due_by: "2026-12-01", overdue: false, flowback_allowed: true };

test("删除页：加载中、档位色复用 TIER、已删除的可导出删除记录", async () => {
  const c = await render(<Deletions />);
  expect(c.textContent).toContain("加载中…");
  act(() => root.unmount()); el.remove();
  stub.deletions = vi.fn(async () => [ROW, { ...ROW, id: 8, project_code: "GRID-B", tier: "standard", status: "pending" }]);
  stub.exportDeletions = vi.fn(async () => ({ name: "删除记录-BANK-A.docx" }));
  const c2 = await render(<Deletions />);
  expect(c2.textContent).not.toContain("加载中…");
  const chips = [...c2.querySelectorAll(".u-chip")].map((x) => `${x.className}|${x.textContent}`);
  expect(chips).toContain("u-chip c-v|严格保护");
  expect(chips).toContain("u-chip c-c|标准保护");
  const exports = [...c2.querySelectorAll("button")].filter((b) => b.textContent === "导出删除记录");
  expect(exports).toHaveLength(1);                               // 只有已删除的那条
  await act(async () => exports[0].click());
  expect(stub.exportDeletions).toHaveBeenCalledWith("BANK-A");  // 按项目导出，交给该项目的客户
  expect(c2.textContent).toContain("已导出 删除记录-BANK-A.docx");
});

test("审计员删除记录：逾期标红、发起人=确认人标注、不显示资料内容", async () => {
  stub.auditDeletions = vi.fn(async () => [
    { id: 1, project_code: "BANK-A", kind_name: "保留期到期", status_name: "待确认", requested_on: "2026-11-01",
      due_by: "2026-11-30", completed_on: null, requested_by: "platform", confirmed_by: "", same_person: false,
      overdue: true, backups_purged_by: null },
    { id: 2, project_code: "MFG-C", kind_name: "客户书面要求提前删除", status_name: "已删除", requested_on: "2026-11-02",
      due_by: "2026-11-16", completed_on: "2026-11-10", requested_by: "lead-x", confirmed_by: "lead-x", same_person: true,
      overdue: false, backups_purged_by: "2026-12-10" },
  ]);
  const c = await render(<AuditDeletions />);
  const r1 = c.querySelector('[aria-label="删除记录 1"]'), r2 = c.querySelector('[aria-label="删除记录 2"]');
  expect(r1.querySelector(".u-chip.c-r").textContent).toBe("逾期");
  expect(r1.textContent).toContain("平台");
  expect(r2.querySelector(".u-chip.c-r")).toBeNull();
  expect(r2.querySelector(".u-chip.c-a").textContent).toBe("发起人=确认人");
  expect(r2.textContent).toContain("2026-12-10");
  expect(c.querySelectorAll("button")).toHaveLength(0);         // 只读
});

const P = { code: "BANK-A", accepted_on: "2026-05-01", retention_months: 6, deletion_due_on: "2026-11-01",
  days_to_deletion: -7, flowback_allowed: true };

test("保留期已到期：负责人看到“→ 去确认删除”，顾问看不到", async () => {
  stub.projectDeletions = vi.fn(async () => []);
  stub.members = vi.fn(async () => []);
  const c = await render(<Retention p={{ ...P, retention_state: "due" }} />);
  const a = [...c.querySelectorAll("a")].find((x) => x.textContent === "→ 去确认删除");
  expect(a.getAttribute("href")).toBe("/projects?tab=deletions");
  act(() => root.unmount()); el.remove();
  roles = ["consultant"];
  const c2 = await render(<Retention p={{ ...P, retention_state: "due" }} />);
  expect(c2.textContent).not.toContain("去确认删除");
});

test("保留期即将到期：提前导出交付件链到交付管理 › 交付件（issue 910 走查）", async () => {
  stub.projectDeletions = vi.fn(async () => []);
  stub.members = vi.fn(async () => []);
  const c = await render(<Retention p={{ ...P, retention_state: "due_soon", days_to_deletion: 10 }} />);
  const a = [...c.querySelectorAll("a")].find((x) => x.textContent.includes("交付件导出"));
  expect(a.getAttribute("href")).toBe("/project/BANK-A/docs");
});

test("工作项1150 D18：项目经理在验收与保留期里导出本项目删除记录，普通成员看不到", async () => {
  roles = ["consultant"];
  stub.projectDeletions = vi.fn(async () => [{ ...ROW, kind: "early" }]);
  stub.members = vi.fn(async () => [{ username: "lead1", project_role: "manager" }]);
  stub.exportDeletions = vi.fn(async () => ({ name: "删除记录-BANK-A.docx" }));
  const c = await render(<Retention p={{ ...P, retention_state: "due" }} />);
  const b = [...c.querySelectorAll("button")].find((x) => x.textContent === "导出删除记录");
  await act(async () => b.click());
  expect(stub.exportDeletions).toHaveBeenCalledWith("BANK-A");
  act(() => root.unmount()); el.remove();
  stub.members = vi.fn(async () => [{ username: "lead1", project_role: "member" }]);
  const c2 = await render(<Retention p={{ ...P, retention_state: "due" }} />);
  expect(c2.textContent).not.toContain("导出删除记录");
});

test("删除确认书（1170）：终确认后在资料删除页经对客文件工作台导出，显示登记版本；审计员不能导出", async () => {
  const row = { ...ROW, status: "confirmed", certificate_no: "DC-0108-07" };
  stub.deletions = vi.fn(async () => [row]);
  stub.deletion = vi.fn(async () => ({ ...row, flowback_suggested: [] }));
  stub.deletionCertificateExports = vi.fn(async () => ({ exports: [
    { kind: "deletion", ref: "7", version: 1, at: "2027-01-08T10:00:00", actor: "lead1", sha256: "abcdef0123" }] }));
  stub.deletionCertificate = vi.fn(async () => ({ name: "删除确认书-DC-0108-07.docx", version: 2 }));
  const c = await render(<Deletions />);
  const view = [...c.querySelectorAll("button")].find((b) => b.textContent === "查看");
  await act(async () => view.click());
  const bench = c.querySelector('[aria-label="删除确认书 DC-0108-07 工作台"]');
  expect(bench).toBeTruthy();
  expect(stub.deletionCertificateExports).toHaveBeenCalledWith(7);  // 负责人不是项目成员：不走项目外发登记
  expect(bench.textContent).toContain("v1");
  expect(bench.querySelector('input[type="file"]')).toBeNull();     // 只导出，不导入
  const btn = [...bench.querySelectorAll("button")].find((b) => b.textContent.startsWith("导出"));
  await act(async () => btn.click());
  expect(stub.deletionCertificate).toHaveBeenCalledWith(7);
  expect(bench.textContent).toContain("已导出 删除确认书-DC-0108-07.docx（v2，已自动登记）");

  act(() => root.unmount()); el.remove();
  const c2 = await render(<Deletions readOnly />);
  const v2 = [...c2.querySelectorAll("button")].find((b) => b.textContent === "查看");
  await act(async () => v2.click());
  const b2 = c2.querySelector('[aria-label="删除确认书 DC-0108-07 工作台"]');
  expect([...b2.querySelectorAll("button")].find((b) => b.textContent.startsWith("导出")).disabled).toBe(true);
});
