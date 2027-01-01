// #2189（60-v10 kopsk）：来源与采集补“采集量 · 近 8 周”堆叠柱（详情档 300～400px，总成 2.5）与结论句；
// 运营指标到期环旁补“看待复核”链接（去审核台待复审页签）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "km1", roles: ["knowledge_admin"] } }),
}));

const { default: KbSources } = await import("./KbSources.jsx");
const { default: KbOpsMetrics } = await import("./KbOpsMetrics.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

async function show(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter>{node}</MemoryRouter>);
  });
}

const wk = (week, passed, rejected = 0, rb = 0) => ({ week, start: "2026-11-16", passed, rejected, rejected_batches: rb });
const WEEKS = [wk("W47", 120), wk("W48", 140, 12, 1), wk("W49", 96), wk("W50", 180), wk("W51", 150, 8, 1), wk("W52", 90), wk("W01", 160), wk("W02", 74)];

test("来源与采集：采集量近 8 周堆叠柱用详情档，结论句数整批拒收批次", async () => {
  Object.assign(stub, { kbReturnsWeekly: () => Promise.resolve(WEEKS) });
  await show(<KbSources />);
  const box = el.querySelector('[aria-label="采集量近 8 周"]');
  expect(box.textContent).toContain("采集量 · 近 8 周");
  const svg = box.querySelector("svg");
  expect(svg.getAttribute("class")).toBe("ch-detail");
  expect(svg.getAttribute("aria-label")).toContain("W47～W02");
  expect(box.querySelectorAll("rect")).toHaveLength(10);         // 8 周通过 + 2 周拒收
  expect(box.textContent).toContain("近 8 周 2 批整批拒收");
  expect(box.textContent).toContain("通过");
  expect(box.textContent).toContain("整批拒收");
});

test("来源与采集：近 8 周全部通过、没有回传各有结论句", async () => {
  Object.assign(stub, { kbReturnsWeekly: () => Promise.resolve(WEEKS.map((w) => ({ ...w, rejected: 0, rejected_batches: 0 }))) });
  await show(<KbSources />);
  expect(el.querySelector('[aria-label="采集量近 8 周"]').textContent).toContain("近 8 周回传 1010 份，全部核对通过");
  act(() => root.unmount()); el.remove();
  Object.assign(stub, { kbReturnsWeekly: () => Promise.resolve(WEEKS.map((w) => ({ ...w, passed: 0, rejected: 0, rejected_batches: 0 }))) });
  await show(<KbSources />);
  expect(el.querySelector('[aria-label="采集量近 8 周"]').textContent).toContain("近 8 周没有采集回传批次");
});

test("运营指标：到期环标题旁有“看待复核”，去审核台待复审", async () => {
  Object.assign(stub, {
    kbOpsMetrics: () => Promise.resolve({ by_source: {}, retired: 0, published: 0, published_30d: 0, in_review: 0, drafts: 0,
      review_due: 0, review_due_30d: 0, searches_30d: 0, zero_hit_searches_30d: 0,
      renew: { days: 30, handled: 35, renewed: 34, flagged: 1, by_rule: 30, by_agent: 4, pending: 0 } }),
    kbHealthOverview: () => Promise.resolve({}),
  });
  await show(<KbOpsMetrics />);
  const sec = el.querySelector('[aria-label="到期复核"]');
  expect(sec.textContent).toContain("到期：自动续期 34 · 待复核 1");
  const a = [...sec.querySelectorAll("a")].find((x) => x.textContent === "看待复核");
  expect(a.getAttribute("href")).toBe("/kb/card/version?tab=recheck");
});

// #2456 B：专家一致率接 /api/kb/stats 的 expert_agreement（依据层家族 Agent 抽检；非依据层人工抽检另列）
const OPS = { by_source: {}, published: 0, published_30d: 0, in_review: 0, drafts: 0, review_due: 0, review_due_30d: 0,
  zero_hit_searches_30d: 0, searches_30d: 0, retired: 0 };

test("运营指标：专家一致率显示依据层 Agent 抽检一致率，人工抽检另列", async () => {
  Object.assign(stub, {
    kbOpsMetrics: () => Promise.resolve({ ...OPS, expert_agreement: { days: 30,
      basis: { checked: 200, agree: 182, unsure: 3, rate: 91 }, manual: { checked: 10, agree: 9, rate: 90 } } }),
    kbHealthOverview: () => Promise.resolve({}),
  });
  await show(<KbOpsMetrics />);
  const box = el.querySelector('[aria-label="专家一致率"]');
  expect(box.querySelector(".kpi-v").textContent).toBe("91%");
  expect(box.textContent).toContain("依据层家族 Agent 抽检 200 条，与原审一致 182 条（拿不准 3 条不计）");
  expect(box.textContent).toContain("经验 / 方法层人工抽检：90%（9 / 10 条通过）");
});

test("运营指标：专家一致率无样本显示暂无数据，不编数字", async () => {
  Object.assign(stub, {
    kbOpsMetrics: () => Promise.resolve({ ...OPS, expert_agreement: { days: 30,
      basis: { checked: 0, agree: 0, unsure: 0, rate: null }, manual: { checked: 0, agree: 0, rate: null } } }),
    kbHealthOverview: () => Promise.resolve({}),
  });
  await show(<KbOpsMetrics />);
  const box = el.querySelector('[aria-label="专家一致率"]');
  expect(box.querySelector(".kpi-v").textContent).toBe("—");
  expect(box.textContent).toContain("暂无数据");
});
