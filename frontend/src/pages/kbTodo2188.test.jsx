// issue 2188（总成 6.0 第 1 条）：产品页、版本与审批接入“待你处理（N）”；版本与审批待审表放首屏，审批流程降为表头上方一行文字链。
// 接口一律打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { pendingFor } from "../kbPending.js";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "lead1", roles: ["business_lead"] } }) }));
const { default: SettingsRules } = await import("./SettingsRules.jsx");
const { default: KbProduct } = await import("./KbProduct.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = el = null; for (const k in stub) delete stub[k]; });

const t = (kind, i, link = "/my-tasks") => ({ kind, ref_id: i, title: `${kind} 卡 ${i}`, link, count: 1 });
const TASKS = [t("template_approval", 1, "/settings/rules?tab=tpl"), t("template_layout", 2, "/kb/card/layout?ref=2"),
  t("approval", 3, "/settings/rules?approval=3"), t("rule_change", 4), t("slot_signoff", 5), t("domain_review", 6), t("extraction", 7)];
const before = (c, a, b) => c.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING && a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING;

test("版本与审批：待我审 / 批 / 认可的模板与规则变更；产品页：槽位认可与域复核", () => {
  expect(pendingFor("ver", TASKS).shown.map((x) => x.kind)).toEqual(["template_approval", "template_layout", "approval", "rule_change"]);
  expect(pendingFor("product", TASKS).shown.map((x) => x.kind)).toEqual(["slot_signoff", "domain_review"]);
  expect(pendingFor("ver", []).next).toBeTruthy();
  expect(pendingFor("product", []).next).toBeTruthy();
});

test("版本与审批：待你处理在最上，待审候选表放首屏（在规则集版本之前），审批流程是表头上方一行文字链", async () => {
  stub.myTasks = vi.fn(async () => ({ tasks: TASKS }));
  stub.settingsRules = vi.fn(async () => ({ version: "r2", file_version: "r1", mode: "approve", can_propose: false, can_approve: false,
    writable_default: {}, items: [], pending: [], history: [] }));
  stub.companyTemplateCandidates = vi.fn(async () => ({ mode: "approve", candidates: [
    { id: 9, label: "问卷 v2", origin_name: "项目里改过", project_count: 2, note: "改 2 处", stage: "reviewed", needs_expert: false }] }));
  stub.templatePacks = vi.fn(async () => ({ packs: [] }));
  const c = await render(<SettingsRules />, "/settings/rules?tab=ver");
  const todo = c.querySelector("[aria-label='待你处理']");
  expect(todo.textContent).toContain("待你处理（4）");
  expect([...todo.querySelectorAll("a")].map((a) => a.getAttribute("href"))).toContain("/settings/rules?approval=3");
  const cand = c.querySelector("section[aria-label='版本与审批']");
  const vers = c.querySelector("section[aria-label='规则集版本']");
  expect(before(c, todo, cand)).toBeTruthy();
  expect(cand.compareDocumentPosition(vers) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  const flow = cand.querySelector("[aria-label='审批链']");
  expect(flow.compareDocumentPosition(cand.querySelector("table")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  const bs = [...flow.querySelectorAll("button")];
  expect(bs.length).toBe(5);
  for (const b of bs) expect(b.className).toContain("ghost");
});

test("产品页：页头下、指标前出待你处理；无待办写无事可做 · 下一步", async () => {
  stub.myTasks = vi.fn(async () => ({ tasks: [t("extraction", 1)] }));
  stub.kbProduct = vi.fn(async () => ({ code: "SOC", name: "SOC 运营体系设计", coverage: { rate: 50, covered: 1, total: 2 },
    baseline: { version: "v0" }, in_use: 0, tabs: { scope: [], roles: [], questions: [], observe: [], docs: [], outputs: [] }, samples: [] }));
  stub.kbPanorama = vi.fn(async () => ({ options: { products: [] } }));
  const c = await render(<KbProduct code="SOC" />, "/kb/panorama?view=product&product=SOC");
  const todo = c.querySelector("[aria-label='待你处理']");
  expect(todo.textContent).toContain("待你处理（0）");
  expect(todo.textContent).toContain("无事可做 · 下一步：");
  expect(todo.compareDocumentPosition(c.querySelector("[aria-label='产品指标']")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});
