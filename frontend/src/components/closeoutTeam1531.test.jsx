// issue 1531（A231）：团队成员时间线与筛选、处置清单列法定须保留底稿、超客户排期上限出冲突、复盘三图。接口打桩，只用虚拟客户（BANK-A）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { scheduleConflicts, teamRows } from "../closeoutTeam.js";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: TeamTimeline } = await import("./TeamTimeline.jsx");
const { default: Disposal } = await import("./Disposal.jsx");
const { default: RetroCharts } = await import("./RetroCharts.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  await tick();
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = null; el = null; for (const k in stub) delete stub[k]; });
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent === t);

// 后端 GET /team 真实字段（app/project/member_events.team + work）
const C0 = { interviews: 0, sections: 0, signed: 0, returned: 0 };
const TEAM = { today: "2027-01-08", people: [
  { username: "linzhou", display_name: "林舟", project_role: "项目经理", active: true, since: "2026-11-16T02:00:00",
    counts: { ...C0, signed: 3 }, events: [{ kind: "join", name: "成员加入", at: "2026-11-16T02:00:00", from_role: "", to_role: "项目经理", to_user: "", actor: "a" }] },
  { username: "mengxue", display_name: "孟雪", project_role: "项目成员", active: true, since: "2026-12-18T02:00:00",
    counts: { ...C0, interviews: 10 }, events: [{ kind: "join", name: "成员加入", at: "2026-12-18T02:00:00", from_role: "", to_role: "项目成员", to_user: "", actor: "a" }] },
  { username: "chenqi", display_name: "陈启", project_role: "", active: false, since: "2026-11-16T02:00:00",
    counts: { ...C0, interviews: 6, sections: 2 }, events: [
      { kind: "join", name: "成员加入", at: "2026-11-16T02:00:00", from_role: "", to_role: "项目成员", to_user: "", actor: "a" },
      { kind: "handover", name: "工作转交", at: "2026-12-20T02:00:00", from_role: "", to_role: "", to_user: "mengxue", actor: "a" },
      { kind: "leave", name: "成员离开", at: "2026-12-20T03:00:00", from_role: "项目成员", to_role: "", to_user: "", actor: "a" }] }] };

test("issue 1531 成员时间线：每人一条、离开的人只标离开不删、转交标点、按在项目 / 已离开筛选", async () => {
  stub.team = async () => TEAM;
  const c = await render(<TeamTimeline code="BANK-A" />);
  const svg = c.querySelector('svg[aria-label="成员在项目中的时段"]');
  expect([...svg.querySelectorAll("[data-member]")].map((g) => g.dataset.member)).toEqual(["linzhou", "mengxue", "chenqi"]);
  expect(svg.querySelector('[data-member="chenqi"] rect').getAttribute("fill")).toBe("var(--s3)");
  expect(svg.querySelector('[data-member="linzhou"] rect').getAttribute("fill")).toBe("var(--cyan)");
  expect(svg.textContent).toContain("转交 mengxue");
  const rows = [...c.querySelectorAll('table[aria-label="每人作业汇总"] tbody tr')].map((r) => r.textContent);
  expect(rows[2]).toContain("已离开");
  expect(rows[2]).toContain("12-20 离开");
  expect(rows[2]).toContain("主问 6 场 · 起草 2 章");
  expect(rows[0]).toContain("签署 3 份");
  await act(async () => btn(c, "已离开").click());
  expect([...c.querySelectorAll("[data-member]")].map((g) => g.dataset.member)).toEqual(["chenqi"]);
  await act(async () => btn(c, "在项目中").click());
  expect(c.querySelectorAll('table[aria-label="每人作业汇总"] tbody tr').length).toBe(2);
});

test("issue 1531 teamRows：在项目中的人没有终点，离开的人终点取离开事件", () => {
  const r = teamRows(TEAM.people);
  expect(r[0].end).toBe(null);
  expect(r[2]).toMatchObject({ start: "2026-11-16", end: "2026-12-20", active: false });
  expect(r[2].marks).toEqual([{ at: "2026-12-20", kind: "handover", label: "转交 mengxue" }]);
});

test("issue 1531 处置清单：列出法定须保留底稿与处置方式、写明谁能点", async () => {
  stub.disposal = async () => ({ items: [{ key: "files", name: "客户资料原件", count: 3, method: "delete", method_name: "删除" }],
    confirmed: null, retention: {}, deletion: null,
    statutory: [{ code: "D7", title: "工作底稿（虚拟）", basis: "依合同第 9 条保存", by: "linzhou", method: "保留，不随删除" }],
    who: { confirm: "项目经理确认处置清单：勾选“确认删除”并输入项目代号（二次确认）", final: "删除执行前由业务负责人终确认；客户签收《数据处置确认书》后结项" } });
  const c = await render(<Disposal code="BANK-A" isManager />);
  const t = c.querySelector('table[aria-label="法定须保留底稿表"]');
  expect(t.textContent).toContain("工作底稿（虚拟）");
  expect(t.textContent).toContain("依合同第 9 条保存");
  expect(t.textContent).toContain("保留，不随删除");
  expect(c.textContent).toContain("1 份，按清单单列，不随删除");
  const who = c.querySelector('[aria-label="谁能点"]').textContent;
  expect(who).toContain("二次确认");
  expect(who).toContain("业务负责人终确认");
});

const SCHED = { limit: 4, daily_max: 2, depts: { weeks: ["2027-01-04"], rows: [
  { dept: "科技部", cells: [{ hours: 3, items: [{ id: null, label: "访谈", hours: 1, kind: "interview" }, { id: 1, label: "资料补交", hours: 2, kind: "material" }] }] }] } };
const S = (name, role, date, start, end) => ({ name, role, date, start, end });

test("issue 1531 日程冲突：超每日现场场次上限、超客户排期每周上限都出冲突；不超不出", () => {
  const ok = [S("甲", "科技部", "2027-01-05", "09:00", "10:00"), S("乙", "合规部", "2027-01-05", "10:00", "11:00")];
  expect(scheduleConflicts(ok, SCHED)).toEqual([]);
  const over = [...ok, S("丙", "科技部", "2027-01-05", "14:00", "16:00")];
  const got = scheduleConflicts(over, SCHED).map((x) => x.text);
  expect(got).toEqual(["01-05 排了 3 场，超过每日现场场次上限 2 场", "科技部 01-04 那周 5 小时，超过客户排期上限每周 4 小时"]);
  expect(scheduleConflicts(over, null)).toEqual([]);
});

test("issue 1531 复盘图：计划与实际对比线、改动率趋势、回访雷达；没数据不画", async () => {
  const summary = { mandays: { base: 60, changes: 6, weeks: 12, actual: [5, 12, 20] },
    edit_rate: { rate: 0.2, chapters: 6, deliverables: [{ code: "D2", rate: 0.3 }, { code: "D4", rate: 0.1 }] } };
  const revisit = { questions: [{ key: "pro", text: "专业度" }, { key: "usable", text: "交付件能直接用" }, { key: "comm", text: "响应与沟通" },
    { key: "burden", text: "对日常工作的打扰" }, { key: "recommend", text: "是否愿意推荐" }],
  record: { scores: { pro: 5, usable: 4, comm: 5, burden: 3 }, recommend: true, points: [] } };
  const c = await render(<RetroCharts summary={summary} revisit={revisit} />);
  const plan = c.querySelector('[aria-label="计划与实际对比线"]');
  expect(["plan", "contract", "actual"].every((k) => plan.querySelector(`[data-k="${k}"]`))).toBe(true);
  const trend = c.querySelector('[aria-label="返工与改动率趋势"]');
  expect(trend.querySelectorAll('[data-k="rate"]').length).toBe(2);
  expect(trend.textContent).toContain("30%");
  expect(trend.textContent).not.toContain("D2");
  const radar = c.querySelector('[aria-label="回访雷达"]');
  expect(radar.querySelector('[data-k="score"]').getAttribute("points").split(" ").length).toBe(4);
  expect(radar.textContent).toContain("对日常工作的打扰 3");
  act(() => root.unmount()); el.remove(); root = null;
  const e = await render(<RetroCharts summary={{}} revisit={null} />);
  expect(e.querySelector('[aria-label="复盘图"]')).toBe(null);
});
