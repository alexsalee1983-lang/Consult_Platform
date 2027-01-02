// issue 2621 第二批（v10.2 普查 rules-*）：kind 只一个“规则集 r#”签、页签下只读锁条、
// 规则项改值与版本回退折叠保留（演示是只读锁条 + 表）。只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["knowledge_admin"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "lead1", roles } }) }));
const { default: SettingsRules } = await import("./SettingsRules.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><SettingsRules /></MemoryRouter>); });
  await act(async () => {});
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = el = null; for (const k in stub) delete stub[k]; roles = ["knowledge_admin"]; });

const VIEW = (mode) => ({
  version: "r7", file_version: "r1", mode, can_propose: mode === "propose", can_approve: mode === "approve",
  writable_default: { product: "SOC", industry: "", region: "" },
  items: [{ key: "reconcile.discovery.window_days", label: "零命中聚类看近几天", value: 90, default: 90, since: "" }],
  pending: [],
  history: [{ id: 7, status: "applied", ruleset: "r7", rollback_to: null, reason: "银行试算", requested_by: "kadmin",
    decided_by: "lead2", items: [{ key: "reconcile.discovery.window_days", label: "零命中聚类看近几天", value: 90, old_value: 60 }] }],
});

test("页头：只有一个“规则集 r7”签，不再有模式签", async () => {
  stub.settingsRules = vi.fn(async () => VIEW("propose"));
  const c = await render("/settings/rules?tab=kb");
  expect(c.querySelector(".cap").textContent).toBe("账户区 · 知识管理员、业务负责人、项目经理");   // CX12：cap 写所在区 · 可见角色；“账户区 › 规则与阈值”由全局面包屑给
  expect(c.querySelector("h1").textContent).toBe("规则与阈值");
  expect(c.querySelector('[aria-label="规则集"]').textContent).toBe("规则集 r7");
  expect(c.querySelectorAll(".u-chip.info, .chip-info").length).toBe(0);
});

test("页签下锁条：项目经理写“只读”，知识管理员写提议口径", async () => {
  roles = ["project_lead"];
  stub.settingsRules = vi.fn(async () => VIEW("readonly"));
  let c = await render("/settings/rules?tab=dlv");
  const note = c.querySelector('[aria-label="本页权限"]');
  expect(note.textContent).toContain("只读");
  expect(note.querySelector("svg")).toBeTruthy();
  const tabs = c.querySelector('[role="tablist"]');
  expect(tabs.compareDocumentPosition(note) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  act(() => root.unmount()); el.remove();
  roles = ["knowledge_admin"];
  stub.settingsRules = vi.fn(async () => VIEW("propose"));
  c = await render("/settings/rules?tab=kb");
  expect(c.querySelector('[aria-label="本页权限"]').textContent).toContain("提议");
});

test("知识规则：规则项改值折叠保留，输入框仍在", async () => {
  stub.settingsRules = vi.fn(async () => VIEW("propose"));
  const c = await render("/settings/rules?tab=kb");
  const d = c.querySelector('details[aria-label="规则项"]');
  expect(d).toBeTruthy();
  expect(d.open).toBe(false);
  expect(d.querySelector("summary").textContent).toContain("提议");
  expect(d.querySelector('input[aria-label="零命中聚类看近几天"]')).toBeTruthy();
  expect(c.querySelector('section[aria-label="知识规则固定项"]')).toBeTruthy();   // 演示的固定项表仍平铺
});

test("版本与审批：版本历史与回退折叠保留", async () => {
  stub.settingsRules = vi.fn(async () => VIEW("propose"));
  const c = await render("/settings/rules?tab=ver");
  const d = c.querySelector('details[aria-label="版本历史"]');
  expect(d).toBeTruthy();
  expect(d.querySelector("summary").textContent).toBe("版本历史与回退");
  expect(d.querySelector('select[aria-label="回退到"]')).toBeTruthy();
});
