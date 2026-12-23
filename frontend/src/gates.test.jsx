// 六期 工序 v2 5.7（issue 1503）：统一三关口 + 合同映射——会后关口页清单与放行、合同映射清单逐条对照与手改、
// 驾驶舱商务与付款按关口分组、旧“结项关口两项”无残留。只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};
vi.mock("./api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => (stub[k] || (() => new Promise(() => {})))(...a) }),
}));
const { default: MeetingGate } = await import("./components/MeetingGate.jsx");
const { default: DeliveryBrief } = await import("./components/DeliveryBrief.jsx");
const { payByGate } = await import("./delivery.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function mount(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  await flush();
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = null; for (const k in stub) delete stub[k]; });

const G = (id, name, title, after, status, checks, payments = [], extra = {}) => ({
  id, name, title, after, status, status_name: { open: "未满足", ready: "可放行", passed: "已放行" }[status], checks,
  released: status === "passed" ? { by: "经理甲", at: "2027-01-10T02:00:00" } : null, payments, clauses: [],
  allowed_actions: status === "ready" ? ["release"] : [], blocked_reason: "", ...extra,
});
const PAY = (id, text, gate, met = false) => ({ id, kind: "payment", kind_name: "付款节点", text, gate, auto_gate: gate, manual: false, met });
const VIEW = (g3 = "ready") => ({
  gates: [
    G("1", "关口 ①", "确认单与授权书签回", "启动会后", "passed", [{ key: "scope_signed", label: "范围与计划确认单签回", met: true, detail: "" }], [PAY("p-1", "首付款 30%（合同签订后）", "1", true)]),
    G("2", "关口 ②", "差距分析报告客户确认", "中期汇报会后", "open", [{ key: "gap_confirmed", label: "差距分析报告客户确认", met: false, detail: "", to: "deliverables/D4" }], [PAY("p-2", "中期款 40%", "2")]),
    G("3", "关口 ③", "验收单签回", "结项汇报会后", g3, [{ key: "acceptance_signed", label: "验收单签回", met: g3 !== "open", detail: "签字日期 2027-02-25" }], [PAY("p-3", "尾款 30%（验收后）", "3", g3 !== "open")]),
  ],
  map: [
    { id: "a-1", kind: "acceptance", kind_name: "验收条款", text: "签署验收单", gate: "3", auto_gate: "3", manual: false, met: g3 !== "open" },
    PAY("p-1", "首付款 30%（合同签订后）", "1", true), PAY("p-9", "质保金 5%", "", false),
  ],
  unmapped: [PAY("p-9", "质保金 5%", "", false)],
  map_revision: 2, map_revisions: [{ revision: 2, actor: "经理甲", created_at: "2027-01-05T02:00:00" }],
  choices: [{ id: "1", name: "关口 ①", after: "启动会后" }, { id: "2", name: "关口 ②", after: "中期汇报会后" },
    { id: "3", name: "关口 ③", after: "结项汇报会后" }, { id: "opt-n4", name: "可选关口", after: "方案评审会后" }],
  accepted_on: null, deletion_due_on: null, allowed_actions: ["edit_map"], blocked_reason: "",
});
const btn = (c, t) => [...c.querySelectorAll("button")].find((x) => x.textContent === t);

test("关口 ③：只留“验收单签回”一项，可放行时放行按钮可点，放行后显示验收日", async () => {
  stub.gates = async () => VIEW("ready");
  const released = [];
  stub.releaseGate = async (code, gid) => { released.push([code, gid]); return { ...VIEW("passed"), accepted_on: "2027-02-25", deletion_due_on: "2027-08-25" }; };
  const c = await mount(<MeetingGate code="BANK-A" gid="3" />);
  const sec = c.querySelector('[data-gate="3"]');
  expect([...sec.querySelectorAll("[data-check]")].map((x) => x.textContent)).toEqual([expect.stringContaining("验收单签回")]);
  expect(sec.textContent).not.toContain("处置确认书");                  // 旧“结项关口两项”作废
  expect(btn(c, "通过关口 ③").disabled).toBe(false);
  await act(async () => btn(c, "通过关口 ③").click());
  await flush();
  expect(released).toEqual([["BANK-A", "3"]]);
  expect(c.textContent).toContain("验收日 2027-02-25，收尾倒计时由此起算");
});

test("合同映射清单：逐条对照满足 / 未满足，项目经理可改挂在哪个关口（带修订号）", async () => {
  stub.gates = async () => VIEW("open");
  const sets = [];
  stub.setGateMap = async (...a) => { sets.push(a); return VIEW("open"); };
  const c = await mount(<MeetingGate code="BANK-A" gid="3" />);
  expect(btn(c, "通过关口 ③").disabled).toBe(true);
  const m = c.querySelector('[aria-label="合同映射清单"]');
  const rows = [...m.querySelectorAll("tbody tr")].map((r) => [r.cells[1].textContent, r.cells[3].textContent]);
  expect(rows).toEqual([["签署验收单", "未满足"], ["首付款 30%（合同签订后）", "满足"], ["质保金 5%", "未满足"]]);
  expect(m.textContent).toContain("修订 2");
  const sel = m.querySelector('[data-entry="p-9"] select');
  expect(sel.value).toBe("");
  await act(async () => {
    const set = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set;
    set.call(sel, "3");
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await flush();
  expect(sets).toEqual([["BANK-A", "p-9", "3", 2]]);
});

test("合同映射清单：非项目经理只读；可选关口没映射时会后页不出现", async () => {
  stub.gates = async () => ({ ...VIEW("open"), allowed_actions: [] });
  const c = await mount(<><MeetingGate code="BANK-A" gid="3" /><MeetingGate code="BANK-A" gid="opt-n4" /></>);
  expect(c.querySelectorAll('[aria-label="合同映射清单"] select').length).toBe(0);
  expect(c.querySelector('[data-gate="opt-n4"]')).toBeNull();
  expect(c.querySelector('[data-gate="3"]')).toBeTruthy();
});

test("驾驶舱商务与付款：按关口分组，未映射的付款节点单列", async () => {
  expect(payByGate(null)).toBeNull();
  const g = payByGate(VIEW("ready"));
  expect(g.rows.map((x) => [x.id, x.pays])).toEqual([["1", ["首付款 30%（合同签订后）"]], ["2", ["中期款 40%"]], ["3", ["尾款 30%（验收后）"]]]);
  expect(g.unmapped).toEqual(["质保金 5%"]);

  stub.pm = async () => ({ plan: { week: 3, phase: "调研" }, summary: { finish: {}, change_candidates: 0, risks: 0, issues: 0 }, issues: { items: [] } });
  stub.intake = async () => ({ card: { fields: { amount: { value: "48 万元" } } } });
  stub.changeOrders = async () => ({ items: [], summary: {} });
  stub.gates = async () => VIEW("ready");
  const c = await mount(<DeliveryBrief code="BANK-A" />);
  const s = c.querySelector('section[aria-label="交付管理摘要"]');
  await act(async () => [...s.querySelectorAll('[aria-label="交付管理小页签"] button')][1].click());
  const rows = [...s.querySelectorAll("tbody tr")].map((r) => [...r.cells].map((x) => x.textContent));
  expect(rows).toEqual([
    ["合同金额", "48 万元 · 立项后只读", "—"],
    ["首付款 30%（合同签订后）", "关口 ① · 确认单与授权书签回（启动会后）", "已放行"],
    ["中期款 40%", "关口 ② · 差距分析报告客户确认（中期汇报会后）", "未满足"],
    ["尾款 30%（验收后）", "关口 ③ · 验收单签回（结项汇报会后）", "可放行"],
    ["质保金 5%", "未映射到关口", "待映射"],
  ]);
  expect(s.querySelectorAll("select, input, textarea").length).toBe(0);   // 驾驶舱只读
});

test("会后关口挂在启动会、中期汇报会、方案评审会（可选）、结项汇报会；源码无旧结项两项写法", () => {
  const src = readFileSync(join(import.meta.dirname, "pages", "ProjectPages.jsx"), "utf8");
  for (const [seg, gid] of [["n1-meet", "1"], ["n3-meet", "2"], ["n4-meet", "opt-n4"], ["n5-meet", "3"]]) {
    expect(src).toMatch(new RegExp(`"${seg}": \\{[^}]*gate: "${gid}"`));
  }
  const gate = readFileSync(join(import.meta.dirname, "components", "MeetingGate.jsx"), "utf8");
  expect(gate).not.toMatch(/结项关口|2 \/ 2|处置确认书/);
});
