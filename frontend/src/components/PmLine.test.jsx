// 六期 A122 项目管理横线页：接口打桩，只用虚拟数据（BANK-A）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: PmLine } = await import("./PmLine.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const PM = {
  plan: { start: "2027-01-04", today: "2027-01-20", week: 3, phase: "启动", source: "启动会回流", blackouts: [{ from: "2027-01-25", to: "2027-01-31" }],
    milestones: [{ stage: "启动", planned: "2027-01-17", predicted: "2027-02-03", slip_days: 17, status: "late", reason: "启动计划 2027-01-17 结束，现在仍未走出" }],
    finish: { planned: "2027-01-17", predicted: "2027-02-03" } },
  issues: { items: [{ kind: "issue", text: "“问题升级路径”待定，待客户答复" }, { kind: "risk", text: "启动阶段落后" }], counts: { issue: 1, risk: 1 } },
  change_orders: { items: [{ id: 1, request: "加一次培训（虚拟）", source: "启动会回流", status_name: "候选，待项目经理确认" }], counts: { candidate: 1 }, note: "人提交客户" },
  chase: { contact: "张工（虚拟）", items: [{ kind: "资料", what: "制度汇编", due: "2027-01-15", overdue: true }], counts: {} },
  summary: { late: true, finish: { planned: "2027-01-17", predicted: "2027-02-03" }, issues: 1, risks: 1, change_candidates: 1, chase_overdue: 1, chase_total: 1 },
};

test("五块都出：关口预测时间线、周报可改可导出、催收逾期标红、问题风险、变更单去需求页", async () => {
  stub.pm = () => Promise.resolve(PM);
  stub.pmWeekly = () => Promise.resolve({ text: "BANK-A 项目周报\n\n本周进展\n- 当前阶段：启动", note: "草稿" });
  const sent = [];
  stub.pmWeeklyExport = (code, text) => { sent.push([code, text]); return Promise.resolve({ name: "BANK-A-项目周报.docx" }); };
  const c = await render(<PmLine code="BANK-A" />);
  expect(c.querySelector("[aria-label='关口预测时间线'] svg circle")).toBeTruthy();
  expect(c.textContent).toContain("已避开客户不可用时段 2027-01-25～2027-01-31");
  expect(c.textContent).toContain("催收对象：张工（虚拟）");
  expect(c.textContent).toContain("已逾期");
  expect(c.querySelector("a[href='/project/BANK-A/change']")).toBeTruthy();
  const ta = c.querySelector("textarea[aria-label='周报正文']");
  expect(ta.value).toContain("本周进展");
  const b = [...c.querySelectorAll("button")].find((x) => x.textContent.startsWith("看过例外"));
  await act(async () => { b.click(); });
  expect(sent).toEqual([["BANK-A", ta.value]]);
  expect(c.textContent).toContain("已导出 BANK-A-项目周报.docx");
});

test("周报无例外自动定稿：按钮直接导出，不提示审（工作项 1240）", async () => {
  stub.pm = () => Promise.resolve(PM);
  stub.pmWeekly = () => Promise.resolve({ text: "BANK-A 项目周报", note: "无例外，已自动定稿", exceptions: 0, auto_final: true });
  const c = await render(<PmLine code="BANK-A" />);
  const labels = [...c.querySelectorAll("button")].map((x) => x.textContent);
  expect(labels.some((x) => x.startsWith("已自动定稿，直接导出"))).toBe(true);
  expect(labels.some((x) => x.startsWith("审好了"))).toBe(false);
  expect(c.textContent).not.toContain("审一下导出");
});
