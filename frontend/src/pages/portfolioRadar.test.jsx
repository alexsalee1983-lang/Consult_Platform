// issue 2007（60-v10 portfolio）：项目总览 = 分段 + 四个 KPI + 项目与关口甘特 + 项目五灯表（+ 团队负载）；
// 取代单 1250 的组合卡与知识可写情况表（v10 没有）。接口打桩，只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { bjToday } from "../localDate.js";
import { delayedGate, ganttSpan, monthTicks, weekMeetings, weekOf } from "./portfolioView.js";

const AX = ["进度", "范围", "证据", "客户", "投入"];
const radar = (lights) => AX.map((axis, i) => ({ axis, light: lights[i], score: { ok: 90, y: 60, r: 35, g: 50 }[lights[i]] }));
const row = (code, is_member, extra) => ({
  code, industry: "银行", product_name: "SOC 建设评估", tier: "standard", phase_name: "分析", week: 2, total_weeks: 8,
  managers: ["pm1"], member_count: 3, deliverables: {}, retention_state: "active", deletion_status: "", deleted: false, is_member,
  ...extra,
});
const TODAY = bjToday();   // issue 2311：“今天”按服务器北京时间
const ROWS = [
  row("BANK-A", true, { radar: radar(["ok", "y", "y", "r", "ok"]), next_gate: "中期 01-14", depth: "standard",
    plan: { start: "2026-11-16", end: "2027-03-12", gates: [
      { stage: "①", planned: "2026-12-03", predicted: "2026-12-03", done: true },
      { stage: "③", planned: "2027-02-25", predicted: "2027-03-03", done: false }] },
    week_meetings: [{ date: TODAY, name: "中期会" }] }),
  row("GRID-B", false, { tier: "strict", radar: radar(["ok", "g", "y", "ok", "ok"]), next_gate: "启动", depth: "deep" }),
  row("INS-D", true, { retention_state: "retained", deletion_status: "pending", radar: radar(["ok", "ok", "ok", "ok", "ok"]) }),
  row("MFG-C", false, { deleted: true, radar: [] }),
];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: { portfolio: async () => ROWS, earlyStarts: async () => [], kbTradeoffs: async () => [], teamLoad: async () => null },
}));
const { default: Portfolio } = await import("./Portfolio.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; });
const render = async () => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><Portfolio /></MemoryRouter>); });
};
const kpi = (cap) => el.querySelector(`[aria-label="${cap}"]`);

test("KPI：进行中（含严格保护）、本周客户会、关口预测延后、待删除终确认；已删除项目不计", async () => {
  await render();
  expect(el.querySelector("h1").textContent).toBe("项目总览");
  expect(kpi("进行中").querySelector(".n").textContent).toBe("2");
  expect(kpi("进行中").textContent).toContain("含 1 个严格保护");
  expect(kpi("本周客户会").querySelector(".n").textContent).toBe("1");
  expect(kpi("关口预测延后").querySelector(".n").textContent).toBe("1");
  expect(kpi("关口预测延后").textContent).toContain("BANK-A ③");
  expect(kpi("待删除终确认").textContent).toContain("INS-D");
  expect(el.textContent).not.toContain("组合视图");
  expect(el.textContent).not.toContain("知识可写情况");
});

test("项目与关口甘特：每项目一行，关口菱形，预测延后画虚线并写进结论；未排期的写明", async () => {
  await render();
  const g = el.querySelector('[aria-label="项目与关口"]');
  expect([...g.querySelectorAll('[aria-label^="甘特 "]')].map((x) => x.getAttribute("aria-label"))).toEqual(["甘特 BANK-A", "甘特 GRID-B", "甘特 INS-D"]);
  const bank = g.querySelector('[aria-label="甘特 BANK-A"]');
  expect(bank.querySelectorAll('[aria-label^="关口 "]').length).toBe(2);
  expect(bank.querySelector('[aria-label="关口 ③ 2027-02-25 预测 2027-03-03"] line[stroke-dasharray]')).not.toBeNull();
  expect(g.querySelector('[aria-label="甘特 GRID-B"]').getAttribute("role")).toBeNull();   // 非成员不可点
  expect(g.querySelector('[aria-label="甘特 GRID-B"]').textContent).toContain("未排期");
  expect(g.textContent).toContain("BANK-A ③ 由 02-25 顺延到 03-03");
});

test("项目五灯表：代号 / 产品 / 交付深度 / 数据保护 / 五灯 / 下一关口；非成员灰显不可进", async () => {
  await render();
  const t = el.querySelector('[aria-label="项目明细"] table');
  expect([...t.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["代号", "产品", "交付深度", "数据保护", "五灯", "下一关口"]);
  const [bank, grid] = [...t.querySelectorAll("tbody tr")];
  expect(bank.querySelector("a").getAttribute("href")).toBe("/project/BANK-A");
  expect(bank.querySelectorAll(".l").length).toBe(5);
  expect(bank.querySelector(".l-r")).not.toBeNull();
  expect(bank.textContent).toContain("标准");
  expect(grid.getAttribute("aria-disabled")).toBe("true");
  expect(grid.textContent).toContain("非成员");
  expect(grid.textContent).toContain("深度");
});

test("分段：进行中 / 收尾 过滤甘特与表", async () => {
  await render();
  const seg = [...el.querySelectorAll('[aria-label="项目分段"] button')];
  expect(seg.map((b) => b.textContent)).toEqual(["全部 3", "进行中 2", "收尾 1"]);
  await act(async () => { seg[2].click(); });
  expect([...el.querySelectorAll('[aria-label="项目明细"] tbody tr')].map((r) => r.querySelector("td").textContent)).toEqual(["INS-D"]);
});

test("纯函数：本周范围、本周会、延后判定、横轴", () => {
  expect(weekOf(new Date(2027, 0, 13))).toEqual(["2027-01-11", "2027-01-17"]);   // 周三 → 周一～周日
  expect(weekOf(new Date(2027, 0, 17))).toEqual(["2027-01-11", "2027-01-17"]);   // 周日仍是本周
  const ps = [{ code: "A" }, { code: "B" }, { code: "C" }];
  const h = { A: { next_meeting: { date: "2027-01-14" } }, B: { next_meeting: { date: "2027-01-11" } }, C: { next_meeting: { date: "2027-01-18" } } };
  expect(weekMeetings(ps, h, new Date(2027, 0, 13)).map((x) => x.p.code)).toEqual(["B", "A"]);
  expect(delayedGate({ plan: { gates: [{ stage: "②", planned: "2027-01-14", predicted: "2027-01-14" }] } })).toBeNull();
  expect(delayedGate({ next_gate: "中期", radar: [{ axis: "进度", light: "y" }] })).toEqual({ stage: "中期" });
  expect(delayedGate({ radar: [{ axis: "进度", light: "ok" }] })).toBeNull();
  expect(ganttSpan([{ plan: { start: "2026-11-16", end: "2027-03-12", gates: [{ planned: "2027-02-25", predicted: "2027-03-20" }] } }], "2027-01-08"))
    .toEqual(["2026-11-16", "2027-03-20"]);
  expect(monthTicks(["2026-11-16", "2027-02-01"])).toEqual(["2026-12-01", "2027-01-01", "2027-02-01"]);
});

test("issue 2583（v10.2 版面门禁）：面板标题用 h3（项目与关口、项目），甘特标 data-ch=gantt，同演示签名", async () => {
  await render();
  expect(el.querySelector('[aria-label="项目与关口"] h3').textContent).toBe("项目与关口");
  expect(el.querySelector('[aria-label="项目明细"] h3').textContent).toBe("项目");
  expect(el.querySelector('[aria-label="项目与关口"] [data-ch="gantt"]')).not.toBeNull();
});
