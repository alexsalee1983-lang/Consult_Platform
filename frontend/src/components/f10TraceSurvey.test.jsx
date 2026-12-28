// 总成附录 F.10 验收用例追溯：调研准备（AC-p59-survey-prep-04、10、18）。接口打桩，只用虚拟客户 BANK-A
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
const calls = [];
let cached = undefined;
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  peek: () => cached,
  api: new Proxy({}, { get: (_, k) => (...a) => { calls.push([k, ...a]); return (stub[k] || (() => new Promise(() => {})))(...a); } }),
}));
const { default: EvidenceMap } = await import("./EvidenceMap.jsx");
const { default: InterviewPlan } = await import("./InterviewPlan.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el, loc;
function Loc() { loc = useLocation(); return null; }
const tick = async () => { await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
async function render(node, path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}<Loc /></MemoryRouter>); });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; calls.length = 0; cached = undefined; });
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.trim().startsWith(t));
const click = async (b) => { await act(async () => { b.click(); }); await tick(); };

const cell = (dept, role, ways) => ({ dept, role, ways });
const MAP = {
  departments: ["信息科技部", "审计部"],
  rows: [{ control: "LOG-1", domain: "日志", questions: 1, na: false, na_reason: "", state: "todo", check: "gap",
    cells: [cell("信息科技部", "lead", ["问"]), cell("审计部", "", [])] }],
  states: [["todo", "待获取"], ["answered", "已答未证"], ["proven", "已证实"], ["conflict", "有冲突"], ["followup", "待追问"]]
    .map(([key, name]) => ({ key, name, n: key === "todo" ? 1 : 0 })),
  summary: { rows: 1, gaps: 1, few_depts: 0, na: 0 },
};

test("AC-p59-survey-prep-04：信息源地图接口出错，有缓存时显示上次的数据并给“没加载出来 · 重试”，没缓存只给重试", async () => {
  cached = MAP;
  stub.prepMap = async () => { throw new Error("x"); };
  const c = await render(<EvidenceMap code="BANK-A" base="/project/BANK-A" />, "/project/BANK-A/n2-prep");
  expect(c.textContent).toContain("没加载出来");
  expect(c.textContent).toContain("LOG-1");                       // 上次的数据还在
  expect(btn(c, "重试")).toBeTruthy();
  stub.prepMap = async () => MAP;
  await click(btn(c, "重试"));
  expect(c.textContent).not.toContain("没加载出来");
  act(() => root.unmount()); el.remove();
  cached = undefined;
  stub.prepMap = async () => { throw new Error("x"); };
  const c2 = await render(<EvidenceMap code="BANK-A" base="/project/BANK-A" />, "/project/BANK-A/n2-prep");
  expect(c2.textContent).toContain("没取到");
  expect(btn(c2, "重试")).toBeTruthy();
  expect(c2.textContent).not.toContain("LOG-1");
});

test("AC-p59-survey-prep-10：点“+ 部门”跳项目全景 › 组织架构并带回跳来源，本页不调任何写接口", async () => {
  stub.prepMap = async () => MAP;
  const c = await render(<EvidenceMap code="BANK-A" base="/project/BANK-A" />, "/project/BANK-A/n2-prep");
  const a = [...c.querySelectorAll("a")].find((x) => x.textContent.includes("+ 部门"));
  await click(a);
  expect(loc.pathname).toBe("/project/BANK-A/p0-facts");
  expect(loc.state?.from || loc.search).toContain("n2-prep");     // 办完回跳
  expect(calls.map(([k]) => k).filter((k) => k !== "prepMap")).toEqual([]);
});

const AUTO = [
  { name: "张三", role: "SOC 主管", date: "2027-03-01", start: "09:00", end: "10:00" },
  { name: "李四", role: "值班分析员", date: "2027-03-02", start: "10:15", end: "11:00" },
];
const SAVED = (sessions) => ({ status: "draft", status_name: "草稿", sessions, auto: AUTO, changes: { moved: 1, added: 0, removed: 0 } });

test("AC-p59-survey-prep-18：日程拖动改期写会议表新版本（保存带新日期），冲突处列出原因", async () => {
  stub.interviewInputs = async () => ({ meeting_id: 7, window: { start: "2027-03-01", end: "2027-03-05" }, blackout: [], people: [], unparsed: [] });
  stub.interviewSaved = async () => SAVED(AUTO);
  stub.clientSchedule = async () => ({ daily_max: 1, limit: 0, depts: { weeks: [], rows: [] } });
  stub.interviewSave = async (_, body) => SAVED(body.sessions);
  const c = await render(<InterviewPlan code="BANK-A" />, "/project/BANK-A/n2-prep?tab=cal");
  expect(c.querySelector('[aria-label="日程冲突检查"]').textContent).toContain("检查通过");
  const row = [...c.querySelectorAll("[draggable]")].find((r) => r.textContent.includes("李四"));
  await act(async () => { row.dispatchEvent(new Event("dragstart", { bubbles: true })); });
  await act(async () => { c.querySelector('[aria-label="访谈日 2027-03-01"]').dispatchEvent(new Event("drop", { bubbles: true, cancelable: true })); });
  const box = c.querySelector('[aria-label="日程冲突检查"]');
  expect(box.textContent).toContain("日程冲突 1 处");
  expect(box.textContent).toContain("超过每日现场场次上限 1 场");     // 冲突列原因
  expect(c.textContent).toContain("有未保存的改动");
  await click(btn(c, "保存"));
  const body = calls.find(([k]) => k === "interviewSave")[2];
  expect(body.sessions.find((s) => s.name === "李四").date).toBe("2027-03-01");
});
