// #1205（#1196 拆单）：已做后端、前端未接的接口逐条接上——月度计划（B50/B73）、回流学习汇总（B51）、
// 回归评测门（F7）、Agent × 工具授权矩阵；使用统计接口（B29 kb-usage）已由知识全景取代、前端不再封装。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
const PLAN = {
  month: "2026-12", plan: true, revision: 2, target: 4, done: 1, open: 3, dropped: 0, progress: 25, experts: 2,
  planned_minutes: 180, capacity_minutes: 960, can_adjust: true, next_count: 1,
  weeks: [{ week: 1, end: "2026-12-07", planned: 2, done: 1 }, { week: 2, end: "2026-12-14", planned: 4, done: null }],
  items: [
    { gap_id: 11, key: "SOC:GOV:依据", tier: "红格", layer: "依据", domain: "治理与战略", week: 1, minutes: 15, status: "done", pinned: false, who: "", who_kind: "" },
    { gap_id: 12, key: "SOC:OPS:方法", tier: "橙格", layer: "方法", domain: "安全监测与运营", week: 2, minutes: 30, status: "open", pinned: true, who: "陈岩", who_kind: "human" },
    { gap_id: 14, key: "SOC:GOV:方法", tier: "橙格", layer: "方法", domain: "治理与战略", week: 2, minutes: 30, status: "open", pinned: false, who: "平台在补", who_kind: "agent" },
  ],
  next: [{ gap_id: 13, key: "SOC:IR:实践" }],
};
const api = {
  kbMonthPlan: () => Promise.resolve(PLAN),
  kbMonthPlanOutcome: (m) => { calls.push(["outcome", m]); return Promise.resolve({ month: m, plan: true, done: 3, target: 5, progress: 60, dropped: 1 }); },
  kbMonthPlanPriority: (...a) => { calls.push(["priority", ...a]); return Promise.resolve({ revision: 3, rank: 1 }); },
  kbRevisionMonthly: () => Promise.resolve({ month: "2026-12", history: [{ month: "2026-11", candidates: 2 }], summary: {
    sections: [{ topic: "D3:风险清单", projects: 3, count: 7 }], masters: [], cards: [], self_decided: [],
    calibration: { judged: 10, rate: 80 } } }),
  evalGate: () => Promise.resolve({ enabled: true,
    baseline: { at: "2026-12-01T08:00:00", metrics: { agent_pass_rate: 0.9, redline_failed: 0, kb_accuracy: 0.85 } },
    recent: [{ verdict: "regressed", trigger: "runtime", version: 4, at: "2026-12-10T09:30:00",
      metrics: { agent_pass_rate: 0.8, redline_failed: 1, kb_accuracy: 0.85 }, reasons: ["红线未通过 1 题，基线 0 题"] }] }),
  agentGrants: () => Promise.resolve([
    { agent: "report-writer", name: "报告撰写", side: "delivery", enabled: true, ready: true, tools: ["kb.search", "doc.write"],
      prompt_version: "v3", md_notes: [], reason: "" },
    { agent: "kb-builder", name: "知识建设", side: "knowledge", enabled: true, ready: false, tools: [], prompt_version: "",
      md_notes: ["md 列了 kb.write，授权表没有"], reason: "缺提示词" },
  ]),
};
vi.mock("../api.js", async (orig) => ({ ...(await orig()), api }));

const { MonthPlan, RevisionMonthly, prevMonth } = await import("./KbHealthPlan.jsx");
const { AgentGrants, EvalGate } = await import("./AdminRegistry.jsx");
const real = await vi.importActual("../api.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = null; calls.length = 0; });

test("api.js 封装了四个接口，kb-usage 不再封装", () => {
  for (const k of ["kbMonthPlan", "kbMonthPlanOutcome", "kbMonthPlanPriority", "kbRevisionMonthly", "evalGate", "agentGrants"]) {
    expect(typeof real.api[k], k).toBe("function");
  }
  expect(real.api.kbUsage).toBeUndefined();
});

test("月度计划：明细上方按 域 · 层 汇总重点（格、目标、由谁），明细保留（v10 health 月度计划，issue 2444）", async () => {
  const c = await render(<MonthPlan />);
  const s = c.querySelector('[aria-label="月度计划"]');
  const sum = s.querySelector('[aria-label="按重点汇总"]');
  expect(sum).toBeTruthy();
  expect([...sum.querySelectorAll("thead th")].map((th) => th.textContent)).toEqual(["重点", "格", "目标", "由谁"]);
  const rows = [...sum.querySelectorAll("tbody tr")].map((tr) => [...tr.querySelectorAll("td")].map((td) => td.textContent));
  expect(rows).toEqual([
    ["治理与战略 · 依据", "1", "12-07 前补齐 · 已完成 1 / 1", "—"],
    ["安全监测与运营 · 方法", "1", "12-14 前补齐 · 已完成 0 / 1", "陈岩"],
    ["治理与战略 · 方法", "1", "12-14 前补齐 · 已完成 0 / 1", "平台在补"],
  ]);
  const detail = s.querySelector('[aria-label="计划条目"]');
  expect(detail).toBeTruthy();
  expect(sum.compareDocumentPosition(detail) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();   // 汇总在明细上方
});

test("上月：跨年取 12 月", () => {
  expect(prevMonth("2027-01")).toBe("2026-12");
  expect(prevMonth("2026-12")).toBe("2026-11");
});

test("月度计划：进度、按周累积、条目与上月完成；知识管理员调优先级须写理由", async () => {
  const c = await render(<MonthPlan />);
  const s = c.querySelector('[aria-label="月度计划"]');
  expect(s.textContent).toContain("目标 4 格");
  expect(s.textContent).toContain("已完成 1（25%）");
  expect(s.textContent).toContain("上月（2026-11）完成 3 / 5 格（60%）");
  expect(calls).toContainEqual(["outcome", "2026-11"]);
  expect(s.querySelector('[aria-label="按周累积"]').textContent).toContain("—");
  expect(s.textContent).toContain("SOC:OPS:方法");
  expect(s.textContent).toContain("已置顶");
  expect(s.textContent).toContain("下月候补 1 格：SOC:IR:实践");
  const tbl = s.querySelector('[aria-label="计划条目"]');
  expect(tbl.querySelector("thead").textContent).toContain("由谁");     // #1730：月度计划“由谁”列
  expect(tbl.textContent).toContain("陈岩");
  expect(tbl.textContent).toContain("平台在补");
  const btns = [...s.querySelectorAll("button")].filter((b) => b.textContent === "调优先级");
  expect(btns).toHaveLength(2);                         // 只有未完成的条目能调
  await act(async () => btns[0].click());
  const ok = [...s.querySelectorAll("button")].find((b) => b.textContent === "排入计划");
  expect(ok.disabled).toBe(true);                       // 没写理由不能提交
  const input = s.querySelector('[aria-label="调整理由"]');
  await act(async () => {
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    set.call(input, "客户下周要用");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(ok.disabled).toBe(false);
  await act(async () => ok.click());
  expect(calls).toContainEqual(["priority", 12, 1, "客户下周要用"]);
});

test("月度计划：业务角色只读，没有调整列", async () => {
  const keep = api.kbMonthPlan;
  api.kbMonthPlan = () => Promise.resolve({ ...PLAN, can_adjust: false });
  try {
    const c = await render(<MonthPlan />);
    expect(c.textContent).not.toContain("调优先级");
  } finally {
    api.kbMonthPlan = keep;
  }
});

test("月度计划未生成：空态", async () => {
  const keep = api.kbMonthPlan;
  api.kbMonthPlan = () => Promise.resolve({ month: "2026-12", plan: false, can_adjust: false });
  try {
    const c = await render(<MonthPlan />);
    expect(c.textContent).toContain("本月计划还没生成");
  } finally {
    api.kbMonthPlan = keep;
  }
});

test("回流学习汇总：主题与计数、签署一致率、往月候选", async () => {
  const c = await render(<RevisionMonthly />);
  const s = c.querySelector('[aria-label="回流学习月度汇总"]');
  expect(s.textContent).toContain("章节常被改");
  expect(s.textContent).toContain("D3:风险清单");
  expect(s.textContent).toContain("一致率 80%");
  expect(s.textContent).toContain("2026-11 新候选 2 条");
});

test("回归评测门：开关、基线、退化结论与理由", async () => {
  const c = await render(<EvalGate />);
  const s = c.querySelector('[aria-label="回归评测门"]');
  expect(s.textContent).toContain("已开启");
  expect(s.textContent).toContain("Agent 通过率 90%");
  expect(s.textContent).toContain("退化");
  expect(s.textContent).toContain("运行配置改动（版本 4）");
  expect(s.textContent).toContain("红线未通过 1 题，基线 0 题");
});

test("授权矩阵只读：工具、就绪状态与 md 差异提示，没有可改控件", async () => {
  const c = await render(<AgentGrants />);
  const s = c.querySelector('[aria-label="Agent 工具授权"]');
  expect(s.textContent).toContain("报告撰写");
  expect(s.textContent).toContain("kb.search、doc.write");
  expect(s.textContent).toContain("未就绪");
  expect(s.textContent).toContain("md 列了 kb.write，授权表没有");
  expect(s.querySelectorAll("button, input, select")).toHaveLength(0);
});
