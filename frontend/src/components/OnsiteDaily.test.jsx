// 六期 A130：驻场日报与会后离线确认表（接口打桩，只用虚拟客户 BANK-A）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
const DAILY = {
  date: "2027-03-09", weekday: "周二", prev: "2027-03-08", next: "2027-03-10",
  interviews: { today_done: 1, today_total: 2, done: 3, planned: 4, total: 5 },
  series: [{ date: "2027-03-08", planned: 2, done: 2 }, { date: "2027-03-09", planned: 4, done: 3 }],
  conclusion: "累计 3 / 5 场，比计划落后 1 场，明天补访或改期",
  materials: { today: 2, total: 3 }, conflicts: { today: 1, total: 1 },
  missing: { count: 1, overdue: 1, items: [{ name: "数据资产清单（去敏）", provider: "科技部", due_on: "2027-03-08", overdue: true }] },
  tomorrow: { date: "2027-03-10", sessions: [{ start: "09:30", end: "10:30", role: "审计岗" }] },
  pending_confirm: { count: 2, meetings: [{ meeting_id: 7, kind_name: "启动会", count: 2 }] },
};
let strict = false;
let pushed = false;
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    onsiteDaily: async (code, day) => { calls.push(["daily", day]); return { ...DAILY, pushed: pushed ? { sent_by: "pm1", recipients: 3 } : null }; },
    pushOnsiteDaily: async (code, day) => { calls.push(["push", code, day]); pushed = true; return { date: day, recipients: 3 }; },
    meetingOffline: async () => ({ meeting_id: 7, strict, items: [
      { id: 1, category_name: "接口人", label: "高层汇报对象", suggested: strict ? "" : "分管副行长" },
      { id: 2, category_name: "调研", label: "受访人名单", suggested: strict ? "" : "14 人" }] }),
    meetingOfflineExcel: async () => { calls.push(["excel"]); return { name: "x.xlsx" }; },
    meetingOfflineImport: async () => ({ strict, counts: {}, missing: [], added: 0, items: [
      { item_id: 1, label: "高层汇报对象", category_name: "接口人", suggested: "分管副行长", answer: "按备注修改",
        note: strict ? "" : "首席风险官列席", proposal: strict ? "pending" : "follow" },
      { item_id: 2, label: "受访人名单", category_name: "调研", suggested: "14 人", answer: "确认", note: "", proposal: "confirm" },
      { item_id: 3, label: "访谈地点", category_name: "调研", suggested: "", has_suggestion: false, answer: "", note: "", proposal: "pending" }] }),
    meetingOfflineApply: async (code, mid, rows) => { calls.push(["apply", rows]); return { applied: 2, kept: 0, left: 0 }; },
  },
}));
const { default: OnsiteDaily } = await import("./OnsiteDaily.jsx");
const { default: OfflineConfirm } = await import("./OfflineConfirm.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; calls.length = 0; strict = false; pushed = false; });
const btn = (t) => [...el.querySelectorAll("button")].find((b) => b.textContent.includes(t));
const render = async (node) => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
};

test("驻场日报：四个数字、累计线带结论、明天只写角色、还缺资料逾期、待确认项；可翻到上一天", async () => {
  await render(<OnsiteDaily code="BANK-A" base="/project/BANK-A" />);
  expect(el.textContent).toContain("驻场日报 · 03-09 周二");
  expect(el.textContent).toContain("1 / 2");
  expect(el.textContent).toContain("累计 3 / 5");
  expect(el.querySelector('[aria-label="场次累计线（计划与已访）"]').querySelectorAll("polyline").length).toBe(2);
  expect(el.textContent).toContain("比计划落后 1 场");
  expect(el.textContent).toContain("审计岗");
  expect(el.textContent).toContain("逾期");
  expect(el.textContent).toContain("会后待确认项 2");
  expect(el.querySelector(".tbl-wrap table")).not.toBeNull();
  await act(async () => { btn("上一天").click(); });
  expect(calls).toContainEqual(["daily", "2027-03-08"]);
});

test("离线确认表：下载、导入后默认取建议（按回填带客户备注）、逐项改选后应用", async () => {
  await render(<OfflineConfirm code="BANK-A" mid={7} />);
  expect(el.textContent).toContain("离线确认表 · 2 项待定");
  await act(async () => { btn("导出 Excel").click(); });
  expect(calls).toContainEqual(["excel"]);
  const input = el.querySelector('input[type="file"]');
  await act(async () => {
    Object.defineProperty(input, "files", { value: [new File(["x"], "back.xlsx")], configurable: true });
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(el.querySelector('[aria-label="改后内容：高层汇报对象"]').value).toBe("首席风险官列席");
  const group = el.querySelector('[aria-label="处理：受访人名单"]');
  await act(async () => { [...group.querySelectorAll("button")].find((b) => b.textContent === "仍待定").click(); });
  const g3 = el.querySelector('[aria-label="处理：访谈地点"]');       // #1097：会上没给建议值的项不给“按建议确认”
  expect([...g3.querySelectorAll("button")].map((b) => b.textContent)).not.toContain("按建议确认");
  await act(async () => { btn("应用回流").click(); });
  expect(calls).toContainEqual(["apply", [{ item_id: 1, choice: "follow", value: "首席风险官列席" }, { item_id: 2, choice: "pending", value: "" },
    { item_id: 3, choice: "pending", value: "" }]]);
  expect(el.textContent).toContain("已应用 2 项");
});

test("离线确认表严格保护：提示占位符，没有“按回填”", async () => {
  strict = true;
  await render(<OfflineConfirm code="BANK-A" mid={7} />);
  expect(el.textContent).toContain("严格保护");
  const input = el.querySelector('input[type="file"]');
  await act(async () => {
    Object.defineProperty(input, "files", { value: [new File(["x"], "back.xlsx")], configurable: true });
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(btn("按回填")).toBeUndefined();
  expect(btn("按建议确认")).toBeDefined();
});

test("驻场日报（issue 1345）：发项目组推到成员“我的任务”，回显已发人数；从卡片进来带 ?day= 打开那一天", async () => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={["/project/BANK-A/n2-run?tab=daily&day=2027-03-09"]}><OnsiteDaily code="BANK-A" base="/project/BANK-A" /></MemoryRouter>);
  });
  expect(calls[0]).toEqual(["daily", "2027-03-09"]);
  await act(async () => { btn("发项目组").click(); });
  expect(calls).toContainEqual(["push", "BANK-A", "2027-03-09"]);
  expect(el.querySelector('[role="status"]').textContent).toContain("已发项目组 3 人");
});
