// issue 2035（v10 对齐第 4 步后半，核对表第 20～28 页 A 类）：逐条断言 60-v10 要求的标题、区块、表头、按钮、去向和图表。只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", () => ({ useAuth: () => ({ user: { username: "pm1" } }) }));
const { AcceptMap, NeedLinks, PackReview } = await import("./V10Tail.jsx");
const { default: Members } = await import("./Members.jsx");
const { default: TeamTimeline } = await import("./TeamTimeline.jsx");
const { ClientTemplate } = await import("./CompanyTemplates.jsx");
const { default: RoadmapTable } = await import("./RoadmapTable.jsx");
const { default: Tradeoffs } = await import("./Tradeoffs.jsx");
const { pageTitle } = await import("../cockpit/navTree.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  await act(async () => {});
  return el;
}
afterEach(() => { if (root) { act(() => root.unmount()); el.remove(); root = null; } for (const k in stub) delete stub[k]; });
const ths = (t) => [...t.querySelectorAll("th")].map((x) => x.textContent).join("|");
const btns = () => [...el.querySelectorAll("button")].map((b) => b.textContent);
const heads = () => [...el.querySelectorAll("h2,h3,h4")].map((h) => h.textContent);

test("A-20-1 / A-21-1 / A-23-1 / A-26-1：页头用 60-v10 页名", () => {
  expect(pageTitle("n4-plan", "standard")).toBe("方案材料");
  expect(pageTitle("n4-meet", "standard")).toBe("方案会");
  expect(pageTitle("n5-meet", "standard")).toBe("结项会");
  expect(pageTitle("settings", "standard", "team")).toBe("团队与转交");
  expect(pageTitle("settings", "standard", "custom")).toBe("交付设置");
});

test("A-21-5 / A-22-3 / A-23-5 / A-24-4：前置按钮去前置工序页（RelLink 胶囊）", async () => {
  await render(<NeedLinks code="BANK-A" items={[["方案会回流", "n4-meet"], ["制度包定稿", "n4-plan"]]} />);
  const a = [...el.querySelectorAll("a")].map((x) => [x.textContent, x.getAttribute("href")]);
  expect(a).toEqual([["→ 方案会回流", "/project/BANK-A/n4-meet"], ["→ 制度包定稿", "/project/BANK-A/n4-plan"]]);
});

test("A-20-2 / A-20-5：方案材料审阅右栏（评论与批注、依据、版本、评审签署链）与导出编辑、定稿", async () => {
  stub.deliverable = async () => ({ revision: 3, status: "draft", totals: { evidence: 2 }, sections: [] });
  stub.signoff = async () => ({ status: "draft", history: [] });
  stub.comments = async () => ({ items: [{ text: "第 2 章口径", status: "open" }] });
  stub.members = async () => [{ username: "pm1", display_name: "经理甲", project_role: "manager" }];
  const calls = [];
  await render(<PackReview p={{ code: "BANK-A", depth: "standard" }} dcode="D5" title="方案材料" onExport={async () => calls.push("export")} />);
  for (const h of ["评论与批注", "依据", "版本", "评审签署链"]) expect(heads()).toContain(h);
  expect(btns()).toEqual(expect.arrayContaining(["导出编辑", "定稿"]));
  await act(async () => [...el.querySelectorAll("button")].find((b) => b.textContent === "导出编辑").click());
  expect(calls).toEqual(["export"]);
});

test("A-20-2 / A-20-3 / A-20-5：取舍决策卡 D-n 标题、路线图表格 v10 列序与 Agent 排程", async () => {
  stub.tradeoffs = async () => ({ constraints: [], decided: [], job: { status: "", error: "" }, rewrites: [], appendix: [], badges: {}, manager: false,
    questions: [{ id: 7, title: "数据分类分级推进方式", status: "open", recommendation: "B", reason: "先核心", choice: "", decider: "client_exec",
      options: [{ key: "A", text: "一步到位", cost: "高", period: "4 季", risk: "大" }, { key: "B", text: "先核心", cost: "中", period: "2 季", risk: "小" }] }] });
  await render(<Tradeoffs code="BANK-A" qaTo={(id) => `/project/BANK-A/n4-slides?tab=qa&card=${id}`} />);
  expect(heads()).toEqual(expect.arrayContaining(["取舍决策卡 1", "D-1 · 数据分类分级推进方式"]));
  expect([...el.querySelectorAll("a")].map((a) => a.textContent)).toContain("预判问答");
  act(() => root.unmount()); el.remove(); root = null;

  stub.roadmapTable = async () => ({ quarters: 12, rows: [{ id: "M-01", title: "措施", phase: "短期", start_q: 1, end_q: 1, quarters: 1, depends: [], owner: "", gaps: [], tradeoff: "", priority: "中", conflicts: [] }],
    gaps: [], cards: [], templates: [], default_template: "", agent_draft: true, phases: [] });
  await render(<RoadmapTable code="BANK-A" />);
  expect(heads()).toContain("路线图表格");
  expect(ths(el.querySelector('[aria-label="路线图表格"]')).startsWith("|整改建议|阶段|起始季度|工期（季度）|前置依赖|来源决策卡")).toBe(true);
  expect(btns()).toEqual(expect.arrayContaining(["勾选行前移一季", "勾选行后移一季", "Agent 排程", "恢复 Agent 起草版"]));
  expect(el.querySelectorAll("svg[role=img]").length).toBeGreaterThan(0);
});

test("A-24-1～4：收尾 · 合同验收条款逐条对照（自动）、两张图、上传签回件", async () => {
  stub.acceptanceCheck = async () => ({
    deliverables: [{ key: "a", text: "提交差距分析报告（D4）", platform: ["D4"], evidence: ["已签署"], missing: [], ok: true }],
    criteria: [{ key: "b", text: "甲方签署验收单", platform: [], evidence: [], missing: ["项目经理逐条确认"], ok: false }],
  });
  await render(<AcceptMap p={{ code: "BANK-A", accepted_on: "2027-02-20", deletion_due_on: "2027-08-20" }} now={new Date("2027-03-01")} />);
  expect(heads()).toContain("合同验收条款逐条对照（自动）");
  const t = el.querySelector('[aria-label="合同验收条款对照"]');
  expect(ths(t)).toBe("合同条款|要求|对应|状态");
  expect(t.textContent).toContain("满足");
  expect(t.textContent).toContain("项目经理逐条确认");
  expect(el.querySelectorAll("svg[role=img]").length).toBe(2);
  expect(btns()).toContain("上传签回件");
});

test("A-26-2 / A-26-3：我方成员（添加成员、换角色、转交）与事件记录", async () => {
  stub.members = async () => [{ username: "pm1", display_name: "经理甲", project_role: "manager" }, { username: "gw1", display_name: "顾问乙", project_role: "member" }];
  stub.lookupUsers = async () => [];
  await render(<Members code="BANK-A" title="我方成员" />);
  expect(heads()).toContain("我方成员");
  expect(btns()).toEqual(expect.arrayContaining(["添加成员", "换角色", "转交"]));
  act(() => root.unmount()); el.remove(); root = null;

  stub.team = async () => ({ today: "2026-12-22", people: [
    { username: "gw1", display_name: "顾问乙", project_role: "member", active: true, since: "2026-11-16T02:00:00Z", counts: {},
      events: [{ kind: "join", at: "2026-11-16T02:00:00Z" }, { kind: "handover", at: "2026-12-20T02:00:00Z", to_user: "gw2" }] }] });
  await render(<TeamTimeline code="BANK-A" />);
  expect(heads()).toContain("事件记录");
  const ev = el.querySelector('[aria-label="事件记录"]').textContent;
  expect(ev).toContain("顾问乙 转交 → gw2");
  expect(ev.indexOf("转交")).toBeLessThan(ev.indexOf("加入"));   // 倒序
});

test("A-28-1～4：客户模板表（用途｜模板｜状态）、用客户模板环、按新版重套", async () => {
  stub.clientTemplate = async () => ({ template: { uploaded_by: "经理甲" }, storage: true, strict: false });
  stub.members = async () => [{ username: "pm1", display_name: "经理甲", project_role: "manager" }];
  await render(<ClientTemplate code="BANK-A" />);
  await act(async () => {});
  expect(heads()).toContain("客户模板");
  expect(ths(el.querySelector('[aria-label="客户模板表"]'))).toBe("用途|模板|状态");
  expect(el.querySelectorAll("svg[role=img]").length).toBe(1);
  expect(el.querySelector('[aria-label="用客户模板 1/3"]')).not.toBeNull();
  expect(btns()).toContain("按新版重套");
});
