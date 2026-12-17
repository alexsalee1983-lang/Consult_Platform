// 六期 A143：指标看板一屏经营盘、质量事件改版（投毒处置并入页签）。接口一律打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()),
  useAuth: () => ({ user: { username: "lead", roles: ["project_lead"] } }) }));
const { default: Indicators } = await import("./Indicators.jsx");
const { default: QualityIncidents } = await import("./QualityIncidents.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const M = (key, name, value, extra = {}) => ({ key, name, category: "", basis: "口径", target: "趋势", value, unit: "份",
  status: "trend", note: "", detail: {}, ...extra });
const DATA = {
  days: 30, prev_qualified: 4,
  metrics: [
    M("qualified_deliverables", "合格交付件数", 7),
    M("fabricated_clauses", "编造条款号次数", 0, { status: "ok", unit: "次" }),
    M("eval_accuracy", "依据查询评测准确率", 0.94, { status: "ok", unit: "比例" }),
    M("gate_first_pass", "门禁一次通过率", 0.82, { unit: "比例" }),
    M("client_review_rounds", "客户评审轮次", null, { status: "na", note: "随客户评审登记" }),
    M("agent_runs", "Agent 与后台运行失败数", 3, { unit: "次" }),
  ],
  series: { buckets: ["a", "b", "c"], qualified_cum: [1, 4, 7], first_pass: [0.8, null, 0.85], draft_hours: [null, null, null] },
  ledger: { auto: 78, manual: 15, spot_checks: 7, spot_errors: 0 },
  automation: { spot: { rate: 0.1, state: "normal", streak: 46 },
    soc_manual: { label: "SOC", status: "ok", value: 1, threshold: 3, projects: 1 },
    fact_auto: { label: "事实", status: "ok", value: 0.9, threshold: 0.8, auto: 9, manual: 1 },
    spot_error: { label: "抽检", status: "ok", value: 0, threshold: 0.05, checks: 10 },
    daily_manual: { label: "日均", status: "ok", value: 2, threshold: 5 } },
  cards: [],
  sign_calibration: { rate: 81, judged: 21, consistent: 17 },
  kb_board: { sign_edit_rate: 23.4, feedback_flags: 4, zero_hit_proposals: 2, expert_agreement: null },
};
const LEAK = { id: 27, no: "QE-0108-01", category: "cross_project_leak", category_label: "客户信息跨项目泄露", status: "grade", level: "P1",
  contain_due: new Date(Date.now() + 80 * 60 * 1000).toISOString(), contained_at: null, overdue: false,
  ref_kind: "deliverable", ref_id: "DLV-A143", project: "BANK-A", reported_by: "u1", created_at: new Date().toISOString(), root_cause: null };

test("经营盘：北极星、三条红线（泄漏链到质量事件）、四格、暂无数据一行、验收与口径默认收起", async () => {
  stub.indicators = vi.fn(async () => DATA);
  stub.qualityIncidents = vi.fn(async () => ({ items: [LEAK], summary: {} }));
  stub.kbHealthOverview = vi.fn(async () => ({ writable_rate_all: 63, basis_rate: 92, defined_rate: 88,
    banners: [{ kind: "basis_rate", text: "依据层可用率 92% 低于 95%" }] }));
  const c = await render(<Indicators />);
  expect(stub.indicators).toHaveBeenCalledWith(30);
  expect(c.textContent).toContain("北极星 · 合格交付件数");
  expect(c.textContent).toContain("▲ 比上一个 30 天多 3 份");
  const leak = c.querySelector('a[data-light="bad"]');
  expect(leak.getAttribute("href")).toBe("/quality-incidents?id=27");
  expect(leak.textContent).toContain("泄漏事件 1 起未关闭");
  expect(c.querySelectorAll('[data-light="ok"]').length).toBe(2);
  for (const t of ["质量 · 门禁一次通过率", "效率 · 初稿时长", "知识 · 可写率", "自动化 · 谁在做", "63%", "自动 78%"]) {
    expect(c.textContent).toContain(t);
  }
  // 六期 A131：知识格八项（v3.3 第四节），可写率等三个率与健康总览同一份对账；依据层低于阈值（总览有横幅）标红
  const k8 = c.querySelector('[aria-label="知识八项"]');
  const tiles = Object.fromEntries([...k8.querySelectorAll("[data-k]")].map((x) => [x.dataset.k, x]));
  expect(Object.keys(tiles)).toEqual(["writable", "basis", "defined", "calibration", "sign_edit", "feedback", "zero_hit", "expert"]);
  const val = (k) => tiles[k].querySelector("b").textContent;
  expect([val("writable"), val("basis"), val("defined"), val("calibration"), val("sign_edit")])
    .toEqual(["63%", "92%", "88%", "81%", "23.4%"]);
  expect([val("feedback"), val("zero_hit"), val("expert")]).toEqual(["4 条", "2 张", "—"]);
  expect(tiles.basis.dataset.tone).toBe("bad");
  expect(tiles.writable.dataset.tone).toBeUndefined();
  expect(tiles.expert.textContent).toContain("口径待定");
  expect(c.textContent).toContain("暂无数据 1 项：客户评审轮次（随客户评审登记）");
  const d = c.querySelector("details");
  expect(d.open).toBe(false);
  expect(d.textContent).toContain("自动化验收");
  expect(c.innerHTML).not.toMatch(/#[0-9a-fA-F]{3,6}\b/);      // 颜色只用令牌
  const tab = [...c.querySelectorAll('[role="tab"]')].find((b) => b.textContent === "近 90 天");
  await act(async () => tab.click());
  expect(stub.indicators).toHaveBeenLastCalledWith(90);
});

test("质量事件：分级计数带遏制倒计时、根因环形、八步进度条；投毒处置为页签", async () => {
  const closed = { ...LEAK, id: 21, no: "QE-1230-01", level: "P3", status: "closed", category: "fact_mismatch", root_cause: "knowledge" };
  stub.qualityIncidents = vi.fn(async () => ({ items: [LEAK, closed], summary: { open: 1, by_level: { P1: 1 }, overdue: 0 } }));
  stub.kbPoisonList = vi.fn(async () => [{ id: 7, status: "frozen", status_label: "待核实", trigger_label: "人工报告",
    scope_label: "批次", scope_value: "B-TEST-01", items: 1, created_at: "2026-12-01T02:00:00Z" }]);
  const c = await render(<QualityIncidents />, "/quality-incidents");
  expect(stub.qualityIncidents).toHaveBeenCalledWith("", "");
  const p1 = c.querySelector('[data-level="P1"]');
  expect(p1.textContent).toMatch(/1P1 未关闭遏制剩 1 小时 (19|20) 分/);
  expect(c.textContent).toContain("近 90 天根因");
  expect(c.textContent).toContain("2 起");
  const row = [...c.querySelectorAll("tbody tr")].find((r) => r.textContent.includes("QE-0108-01"));
  expect(c.textContent).not.toMatch(/#2\d/);                 // 54-v4 P17：编号统一 QE-月日-序号
  expect([...row.querySelectorAll("[data-step]")].map((x) => x.dataset.step).join(","))
    .toBe("d,d,c,todo,todo,todo,todo,todo");
  expect(c.textContent).not.toContain("QE-1230-01");                 // 默认只看未关闭
  const poison = [...c.querySelectorAll('[role="tab"]')].find((b) => b.textContent.startsWith("投毒处置"));
  expect(poison.textContent).toBe("投毒处置1");
  await act(async () => poison.click());
  expect(c.textContent).toContain("B-TEST-01");
  expect(c.textContent).not.toContain("知识 · 投毒防护");     // 嵌入时不重复页头
});

test("A221：Agent 运行结果面板（横条与表格，低于 98.5% 标琥珀）；平台管理无 Agent 页签", async () => {
  const rows = [
    { code: "qa-reviewer", name: "质量评审", runs: 310, success_rate: 1, avg_seconds: 9, anomalies: 0 },
    { code: "compliance-basis", name: "依据与差距分析", runs: 1240, success_rate: 0.976, avg_seconds: 64, anomalies: 5 },
    { code: "kb-builder", name: "知识建设与萃取", runs: 0, success_rate: null, avg_seconds: null, anomalies: 0 },
  ];
  stub.indicators = vi.fn(async () => ({ ...DATA, agent_results: { days: 7, rows } }));
  stub.qualityIncidents = vi.fn(async () => ({ items: [], summary: {} }));
  stub.kbHealthOverview = vi.fn(async () => null);
  const el = await render(<Indicators />);
  const p = el.querySelector('[aria-label="Agent 运行结果"]');
  expect(p.textContent).toContain("Agent 运行结果 · 近 7 天");
  const bars = [...p.querySelectorAll("svg .ag-bar")];
  expect(bars).toHaveLength(3);
  expect(bars.map((b) => b.getAttribute("fill"))).toEqual(["var(--ok)", "var(--amber)", "var(--ok)"]);   // 97.6% 标琥珀
  expect(bars[1].getAttribute("width")).toBe(String(280 * 0.976));
  const tr = [...p.querySelectorAll("tbody tr")].map((r) => [...r.cells].map((c) => c.textContent));
  expect(tr[1]).toEqual(["依据与差距分析", "1,240", "97.6%", "64 秒", "5"]);
  expect(tr[2]).toEqual(["知识建设与萃取", "0", "—", "—", "0"]);
  const { ADMIN_TABS } = await import("../systemTabs.js");
  expect(ADMIN_TABS.some((t) => /Agent/.test(t.label))).toBe(false);
});
