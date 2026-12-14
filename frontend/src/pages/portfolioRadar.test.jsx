// 单 1250（54-v4 PORT）：项目总览每项目一张雷达卡（五维健康、下一关口、专家队列、进度%），下方知识可写情况每项目一行；
// 接口打桩，只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const AX = ["进度", "范围", "证据", "客户", "投入"];
const radar = (lights) => AX.map((axis, i) => ({ axis, light: lights[i], score: { ok: 90, y: 60, r: 35, g: 50 }[lights[i]] }));
const row = (code, is_member, extra) => ({
  code, industry: "银行", product_name: "SOC 建设评估", tier: "standard", phase_name: "分析", week: 2, total_weeks: 8,
  managers: ["pm1"], member_count: 3, deliverables: {}, retention_state: "active", deletion_status: "", deleted: false, is_member,
  ...extra,
});
const ROWS = [
  row("BANK-A", true, { radar: radar(["ok", "y", "y", "r", "ok"]), next_gate: "中期 01-14", progress: 42, expert_queue: 3,
    kb: { product: "SOC", defined: true, chapters: 46, knowledge_blocked: 5, client_missing: 1, rate: 89, industry: "银行", region: "", cell: "SOC:监测" } }),
  row("GRID-B", false, { radar: radar(["ok", "g", "y", "ok", "ok"]), next_gate: "启动", progress: 9, expert_queue: 0,
    kb: { product: "DSM", defined: false, chapters: 0, knowledge_blocked: 0, client_missing: 0, rate: null, industry: "", region: "", cell: "" } }),
  row("MFG-C", false, { deleted: true, radar: [], kb: null }),
];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: { portfolio: async () => ROWS, earlyStarts: async () => [], kbTradeoffs: async () => [] },
}));
const { default: Portfolio } = await import("./Portfolio.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; });
const render = async () => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><Portfolio embedded /></MemoryRouter>); });
};

test("组合视图：每个未删除项目一张卡，五维雷达 + 进度% + 下一关口 + 专家队列，红灯计数", async () => {
  await render();
  const view = el.querySelector('[aria-label="组合视图"]');
  expect(view.textContent).toContain("红虚线是警戒线");
  const cards = [...view.querySelectorAll('[aria-label^="组合卡 "]')];
  expect(cards.map((c) => c.getAttribute("aria-label"))).toEqual(["组合卡 BANK-A", "组合卡 GRID-B"]);
  const bank = cards[0];
  expect(bank.querySelector("svg[role=img]").getAttribute("aria-label")).toContain("客户要处理");
  expect(bank.querySelector('[role="meter"]').getAttribute("aria-valuenow")).toBe("42");
  expect(bank.textContent).toContain("42%");
  expect(bank.textContent).toContain("中期 01-14");
  expect(bank.textContent).toContain("专家队列3 条");
  expect(bank.textContent).toContain("红灯 1");
  expect(cards[1].textContent).toContain("专家队列—");
  expect(cards[1].textContent).not.toContain("红灯");
  // 成员项目点卡进驾驶舱；非成员只看元数据，卡不是链接
  expect(bank.matches('a[href="/project/BANK-A"]')).toBe(true);
  expect(cards[1].matches("a") || cards[1].querySelector("a")).toBeFalsy();
  expect(cards[1].getAttribute("aria-disabled")).toBe("true");
});

test("知识可写情况：每项目一行，可写章数 / 总章数，需求未定义灰标，点开到健康总览", async () => {
  await render();
  const sec = el.querySelector('[aria-label="知识可写情况"]');
  expect(sec.querySelector(".tbl-wrap table")).toBeTruthy();
  const rows = [...sec.querySelectorAll("tbody tr")];
  expect(rows.map((r) => r.querySelector("td").textContent)).toEqual(["BANK-A", "GRID-B"]);
  expect(rows[0].textContent).toContain("可写 41 / 46 章");
  expect(rows[0].querySelector(".u-chip.c-a")).toBeTruthy();
  expect(rows[0].textContent).toContain("5 章不能写");
  expect(rows[0].querySelector("a").getAttribute("href")).toContain("/kb/health?product=SOC");
  expect(rows[1].textContent).toContain("需求未定义");
  expect(rows[1].querySelector(".u-chip.c-n")).toBeTruthy();
});
