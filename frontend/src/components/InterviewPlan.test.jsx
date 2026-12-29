// 六期 A106：输入页“访谈”页签。自动排 → 改时间 → 保存 → 发客户接口人确认 → 登记确认 → 下载 Word。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
const calls = [];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => async (...a) => { calls.push([k, ...a]); return stub[k] ? stub[k](...a) : null; } }),
}));
const { default: InterviewPlan } = await import("./InterviewPlan.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; calls.length = 0; });
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(t));
const click = (b) => act(async () => { b.click(); });

const PEOPLE = [{ name: "张三", role: "SOC 主管" }, { name: "李四", role: "值班分析员" }];
const AUTO = [
  { name: "张三", role: "SOC 主管", date: "2027-03-01", start: "09:00", end: "10:00" },
  { name: "李四", role: "值班分析员", date: "2027-03-01", start: "10:15", end: "11:00" },
];
const saved = (status, sessions = AUTO) => ({ status, status_name: { draft: "草稿", sent: "已发客户接口人确认", confirmed: "客户已确认，已回填主计划" }[status],
  sessions, auto: AUTO, changes: { moved: 0, added: 0, removed: 0 } });

test("没有启动会回流：提示先登记受访名单，自动排报原因", async () => {
  stub.interviewInputs = async () => ({ meeting_id: null, window: null, blackout: [], people: [], unparsed: [] });
  const c = await render(<InterviewPlan code="BANK-A" />);
  expect(c.textContent).toContain("还没有已确认的启动会回流");
  await click(btn(c, "自动排"));
  expect(c.textContent).toContain("先填现场窗口");
  expect(calls.some(([k]) => k === "interviewSchedule")).toBe(false);
});

test("自动排 → 改时间 → 保存带自动排基线 → 发确认 → 登记确认 → 回填主计划", async () => {
  stub.interviewInputs = async () => ({ meeting_id: 7, window: { start: "2027-03-01", end: "2027-03-05" }, blackout: [], people: PEOPLE, unparsed: ["王五"] });
  stub.interviewSchedule = async () => ({ sessions: AUTO, unscheduled: [], counts: { people: 2, sessions: 2, unscheduled: 0, days: 1 } });
  const c = await render(<InterviewPlan code="BANK-A" />);
  expect(c.textContent).toContain("2 人");
  expect(c.textContent).toContain("王五");          // 解析不了的行提示顾问
  await click(btn(c, "自动排"));
  expect(calls.find(([k]) => k === "interviewSchedule")[2]).toEqual({ people: PEOPLE, window: { start: "2027-03-01", end: "2027-03-05" }, blackout: [] });
  expect(c.querySelector('[aria-label="访谈日 2027-03-01"]').textContent).toContain("张三");
  expect(btn(c, "发客户接口人确认").disabled).toBe(true);   // 未保存不能发
  const start = c.querySelector('input[aria-label="李四 开始"]');
  await act(async () => {
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    set.call(start, "13:00");
    start.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(c.textContent).toContain("有未保存的改动");
  stub.interviewSave = async (_, body) => ({ ...saved("draft", body.sessions), changes: { moved: 1, added: 0, removed: 0 } });
  await click(btn(c, "保存"));
  const body = calls.find(([k]) => k === "interviewSave")[2];
  expect(body.auto).toEqual(AUTO);
  expect(body.sessions.find((s) => s.name === "李四").start).toBe("13:00");
  expect(c.textContent).toContain("挪动 1");
  stub.interviewSend = async () => saved("sent");
  await click(btn(c, "发客户接口人确认"));
  expect(c.textContent).toContain("已发客户接口人确认");
  stub.interviewConfirm = async () => saved("confirmed");
  stub.interviewPlanEntries = async () => ({ entries: [{ kind: "interview", date: "2027-03-01", start: "09:00", end: "10:00", title: "访谈：SOC 主管", who: "张三" }] });
  await click(btn(c, "登记客户已确认"));
  expect(calls.find(([k]) => k === "interviewConfirm")[2]).toBe(null);   // 没改动不带日程
  expect(c.textContent).toContain("已回填主计划 1 场");
  await click(btn(c, "导出（自动登记）"));
  expect(calls.some(([k]) => k === "interviewExport")).toBe(true);
});

test("提纲页签：一角色一卡，派生角色标明来源", async () => {
  stub.interviewInputs = async () => ({ meeting_id: null, window: null, blackout: [], people: [], unparsed: [] });
  stub.interviewOutline = async () => ({ cards: [
    { role: "SOC 主管", manager: true, minutes: 60, purpose: "了解告警分级的现状与差距", main: [{ qid: "Q1", text: "告警如何分级", key_control: true }], followup: [], observe: [], deep_dive: [], derived_from: null },
    { role: "安全值班长", manager: false, minutes: 45, purpose: "了解该角色职责范围内的现状与差距", main: [], followup: [], observe: [], deep_dive: [], derived_from: "值班分析员" }],
  counts: { roles: 2, derived: 1 } });
  const c = await render(<InterviewPlan code="BANK-A" />);
  await click([...c.querySelectorAll("button")].find((b) => b.textContent.startsWith("提纲")));
  expect(c.textContent).toContain("SOC 主管");
  expect(c.textContent).toContain("告警如何分级");
  expect(c.textContent).toContain("按“值班分析员”派生");
});

test("覆盖检查：只列覆盖不足的场次给人看，覆盖够的自动通过；提纲卡标覆盖情况", async () => {
  stub.interviewInputs = async () => ({ meeting_id: 1, window: { start: "2027-03-01", end: "2027-03-02" }, blackout: [], people: PEOPLE, unparsed: [] });
  stub.interviewSaved = async () => ({ ...saved("draft"), review: { counts: { sessions: 2, auto_passed: 1, to_review: 1 },
    to_review: [{ ...AUTO[1], reason: "关键控制项没问到 1 个", missing: ["8.1.4.3"], missing_key: ["8.1.4.3"] }] } });
  stub.interviewOutline = async () => ({ cards: [
    { role: "SOC 主管", manager: true, minutes: 60, purpose: "p", main: [], followup: [], observe: [], deep_dive: [], derived_from: null,
      coverage: { ok: true, controls: 3, covered: 3, ratio: 1, missing: [], missing_key: [], reason: "" } },
    { role: "值班分析员", manager: false, minutes: 45, purpose: "p", main: [], followup: [], observe: [], deep_dive: [], derived_from: null,
      coverage: { ok: false, controls: 4, covered: 3, ratio: 0.75, missing: ["8.1.4.3"], missing_key: ["8.1.4.3"], reason: "关键控制项没问到 1 个" } }],
  counts: { roles: 2, derived: 0, insufficient: 1 } });
  const c = await render(<InterviewPlan code="BANK-A" />);
  const box = c.querySelector('[aria-label="提纲覆盖检查"]');
  expect(box.textContent).toContain("1 场覆盖够，自动通过");
  expect(box.textContent).toContain("李四");
  expect(box.textContent).not.toContain("张三");
  expect(box.textContent).toContain("8.1.4.3");
  await click([...c.querySelectorAll("button")].find((b) => b.textContent.startsWith("提纲")));
  expect(c.querySelector('[aria-label="提纲 值班分析员"]').textContent).toContain("覆盖 3/4");
  expect(c.querySelector('[aria-label="提纲 SOC 主管"]').textContent).toContain("覆盖 3/3");
});

// issue 2422（60-v10 p59-survey-prep 日程页签）：日程按“周历”呈现——一周一屏、切周、周一到周五列（空日也能拖入）、客户不可用日斜纹、超上限的日标冲突、图例
test("周历：窗口跨两周分两屏，切周；空日可拖入；客户不可用日标出；当日超场次上限标冲突", async () => {
  const S2 = [
    { name: "张三", role: "SOC 主管", date: "2027-03-04", start: "09:00", end: "10:00" },
    { name: "李四", role: "值班分析员", date: "2027-03-04", start: "10:15", end: "11:00" },
    { name: "王五", role: "安全管理员", date: "2027-03-09", start: "14:00", end: "15:00" },
  ];
  stub.interviewInputs = async () => ({ meeting_id: 7, window: { start: "2027-03-04", end: "2027-03-10" }, blackout: [{ start: "2027-03-05", end: null }], people: PEOPLE, unparsed: [] });
  stub.interviewSaved = async () => saved("draft", S2);
  stub.clientSchedule = async () => ({ daily_max: 1, limit: 0 });
  const c = await render(<InterviewPlan code="BANK-A" view="schedule" />);
  const cal = () => c.querySelector('[aria-label="周历"]');
  expect(cal()).not.toBe(null);
  expect(cal().textContent).toContain("周历 · 3 月 1 日 – 5 日（第 1 周 / 共 2 周）");
  const days = () => [...cal().querySelectorAll('[aria-label^="访谈日 "]')].map((d) => d.getAttribute("aria-label").slice(4));
  expect(days()).toEqual(["2027-03-01", "2027-03-02", "2027-03-03", "2027-03-04", "2027-03-05"]);
  const day = (d) => cal().querySelector(`[aria-label="访谈日 ${d}"]`);
  expect(day("2027-03-04").textContent).toContain("张三");
  expect(day("2027-03-04").textContent).toContain("09:00");
  expect(day("2027-03-04").className).toContain("over");            // 2 场 > 每日上限 1 场
  expect(day("2027-03-05").className).toContain("busy");            // 客户不可用
  expect(day("2027-03-05").textContent).toContain("客户不可用");
  expect(cal().textContent).not.toContain("王五");                   // 第 2 周的场次不在本屏
  expect(c.querySelector('[aria-label="周历图例"]').textContent).toMatch(/访谈场次.*有冲突.*客户不可用/);
  // 拖到空日（03-03 当天没有场次）也能放下，产生未保存改动
  const card = [...day("2027-03-04").querySelectorAll("[draggable]")][0];
  await act(async () => { card.dispatchEvent(new Event("dragstart", { bubbles: true })); });
  await act(async () => { day("2027-03-03").dispatchEvent(new Event("drop", { bubbles: true, cancelable: true })); });
  expect(day("2027-03-03").textContent).toContain("张三");
  expect(c.textContent).toContain("有未保存的改动");
  await click(btn(c, "第 2 周"));
  expect(cal().textContent).toContain("（第 2 周 / 共 2 周）");
  expect(cal().textContent).toContain("王五");
  expect(btn(c, "第 2 周").getAttribute("aria-pressed")).toBe("true");
});
