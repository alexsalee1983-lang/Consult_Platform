// #2455（60-v10 health / gap）：健康总览、月度计划、缺口与补齐的“结论：……”一句与 KPI 附注；纯函数 + 小组件，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { expect, test } from "vitest";
import { trialText, heatConclusion, trendConclusion } from "./KbHealthOverview.jsx";
import { PlanLine, planConclusion } from "./KbHealthPlan.jsx";
import { flowConclusion, flowLinks, kpiNotes, sankey } from "./KbGaps.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

async function render(el) {
  const div = document.createElement("div");
  await act(async () => createRoot(div).render(<MemoryRouter>{el}</MemoryRouter>));
  return div;
}

test("30 天趋势结论：可写率首尾差按百分点写，需求已定义率同句带上", () => {
  expect(trendConclusion([{ rate: 63, defined_rate: 82 }, { rate: 71, defined_rate: 88 }]))
    .toBe("30 天可写率 +8 个百分点，需求已定义率 +6 个百分点。");
  expect(trendConclusion([{ rate: 70 }, { rate: 68 }])).toBe("30 天可写率 -2 个百分点。");
  expect(trendConclusion([{ rate: 70 }, { rate: 70 }])).toBe("30 天可写率持平。");
  expect(trendConclusion([{ rate: 70 }])).toBe("");
});

test("热力图结论：四态格数 + 先补最差的一格（不能写优先，带主要原因）", () => {
  const d = {
    domains: [{ key: "GOV", name: "治理与战略" }, { key: "IRM", name: "事件响应" }, { key: "AI", name: "量子与 AI 安全" }],
    cells: [{ product: "SOC", domains: { GOV: { writable: 3 }, IRM: { weak: 1, writable: 1, reasons: { stale: 1 } }, AI: {} } },
      { product: "DSG", domains: { GOV: { blocked: 2, reasons: { missing: 2 } }, IRM: { writable: 1 }, AI: {} } }],
  };
  const s = heatConclusion(d);
  expect(s).toContain("可写 2 格 · 勉强 1 格 · 不能写 1 格 · 未定义 2 格");
  expect(s).toContain("先补“DSG × 治理与战略”");
  expect(heatConclusion({ domains: d.domains, cells: [{ product: "SOC", domains: { GOV: { writable: 1 } } }] }))
    .toContain("已定义的格都可写");
  expect(heatConclusion({ domains: [], cells: [] })).toBe("");
});

test("试写校准并进页脚一句“每月试写校准偏差 x%（阈值 5%）”，超阈值标出", () => {
  expect(trialText({ last: { date: "2026-12-01", deviated: 1, judged: 30, rate: 3.3 }, threshold: 5, pending: 0 })).toBe("每月试写校准偏差 3.3%（阈值 5%）");
  expect(trialText({ last: { date: "2026-12-01", deviated: 3, judged: 6, rate: 50 }, threshold: 5, pending: 1 })).toBe("每月试写校准偏差 50%（阈值 5%） · 超过阈值");
  expect(trialText({ last: null, pending: 0 })).toBe("尚未试写校准");
  expect(trialText(null)).toBe("");
});

test("月度计划：结论句比较实际与计划累积，曲线两条（计划虚线 + 实际）", async () => {
  const d = { target: 52, weeks: [{ week: 1, end: "2027-01-08", planned: 12, done: 14 }, { week: 2, end: "2027-01-15", planned: 24, done: null },
    { week: 3, end: "2027-01-22", planned: 38 }, { week: 4, end: "2027-01-31", planned: 52 }] };
  expect(planConclusion(d)).toBe("本月计划补齐 52 格，截至第 1 周已补 14 格，略快于计划（计划 12 格）。");
  expect(planConclusion({ ...d, weeks: [{ week: 1, planned: 12, done: 8 }] })).toContain("慢于计划");
  expect(planConclusion({ ...d, weeks: [{ week: 1, planned: 12, done: 12 }] })).toContain("与计划持平");
  expect(planConclusion({ target: 52, weeks: [{ week: 1, planned: 12 }] })).toBe("本月计划补齐 52 格，还没有完成记录。");
  const c = await render(<PlanLine weeks={d.weeks} />);
  const svg = c.querySelector('svg[aria-label^="计划 vs 实际累积"]');
  expect(svg).toBeTruthy();
  expect(svg.querySelectorAll("polyline").length).toBe(2);
  expect(svg.querySelector("polyline[stroke-dasharray]")).toBeTruthy();
});

test("缺口与补齐：KPI 附注“本周 -N”“待认可 N（后补清单，不阻塞）”，流向结论句", () => {
  expect(kpiNotes({ week_delta: -9, pending: 2 })).toEqual({ open: "本周 -9", human: "待认可（后补清单，不阻塞）2" });
  expect(kpiNotes({ week_delta: 3, pending: 0 }).open).toBe("本周 +3");
  expect(kpiNotes({ week_delta: 0 }).open).toBe("本周持平");
  expect(kpiNotes({}).open).toBe("");
  const s = flowConclusion({ flow: { pool: 10, agent: 5, review: 1, human: 3, pending: 2 },
    rows: [{ origin_label: "项目试写" }, { origin_label: "项目试写" }, { origin_label: "检索落空" }], pending_rows: [{ origin_label: "检索落空" }, { origin_label: "项目试写" }] });
  expect(s).toBe("项目试写带来的缺口最多；平台在补 6 条，卡在人身上 3 条，待认可 2 条已按勉强发布、不阻塞。");
});

// issue 2617（v10.2 缺口与补齐“流向”）：桑基图 来源 → 卡在哪；条带按数量分、左右节点合计一致；老后端无 links 时退回缺口池三条
test("流向桑基图：来源 → 卡在哪按 links 画，右栏按 Agent / 等投料 / 卡在人身上 / 待认可排序；无 links 退回缺口池", () => {
  const links = [{ from: "写稿缺槽", to: "person", n: 3 }, { from: "写稿缺槽", to: "agent", n: 1 }, { from: "定时巡检", to: "agent", n: 4 }];
  const g = sankey(links);
  expect(g.left.map((n) => [n.name, n.v])).toEqual([["写稿缺槽", 4], ["定时巡检", 4]]);
  expect(g.right.map((n) => [n.name, n.v])).toEqual([["Agent 自动补", 5], ["卡在人身上", 3]]);
  expect(g.bands).toHaveLength(3);
  expect(g.bands.every((b) => b.d.startsWith("M") && b.d.endsWith("Z"))).toBe(true);
  expect(flowLinks({ agent: 2, review: 1, human: 3, pending: 0 })).toEqual([{ from: "缺口池", to: "agent", n: 3 }, { from: "缺口池", to: "person", n: 3 }]);
  expect(flowLinks({ links: [{ from: "其他", to: "feed", n: 0 }] })).toEqual([]);
});
