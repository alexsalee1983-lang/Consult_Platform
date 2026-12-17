// issue 1231（#1228 A5）：会议模式对齐 54-v4——请您确认（会上 N · 会后 N）｜议程投屏｜会上记录、会上改弹框、回收基线块
// 接口打桩，只用虚拟客户 BANK-A
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
let state;
const item = (id, category, label, extra = {}) => ({
  id, category, category_name: { A: "范围", B: "周期", W: "会上记录", Z: "追加更正" }[category], key: `k${id}`, label,
  suggested: `建议${id}`, source: "合同要点卡", result: "", result_name: "", value: "", draft: false, ...extra,
});
const fresh = (status = "open") => ({
  meeting: { id: 7, kind: "kickoff", kind_name: "启动会", status,
    items: [item(1, "A", "组织范围", { result: "confirm" }), item(2, "B", "现场窗口", { result: "pending" }),
      item(3, "B", "封网时段", { result: "pending" }), item(4, "A", "系统范围"),
      item(5, "W", "会上记录", { result: "note", value: "风险部对归口有分歧", decided_by: "许晴" })],
    returns: [["minutes_signed", "会议纪要客户签认版", "客户负责人", "tab:min", "纪要", "late"],
      ["sign_in", "参会签到表", "顾问", "docs", "交付管理", "wait"],
      ["confirm_auth", "范围与计划确认单 + 授权书签回", "客户签字人", "deliverables/D1", "启动包", "wait"],
      ["contacts", "客户联系人表", "客户接口人", "settings?tab=team", "通讯录", "ok"]].map(([key, name, who, to, label, st]) => ({
      key, name, who, to, label, chase: "资料", due: status === "confirmed" ? "2026-12-16" : null, state: st,
      returned_by: st === "ok" ? "许晴" : "", returned_at: null })) },
});
vi.mock("./StrictCards.jsx", () => ({ default: () => null }));
vi.mock("./OfflineConfirm.jsx", () => ({ default: () => null }));
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    meetings: async () => ({ items: [{ id: 7, kind: "kickoff" }] }),
    meeting: async () => state.meeting,
    markMeetingItem: async (code, mid, iid, result, value) => {
      calls.push(["mark", iid, result, value]);
      const it = state.meeting.items.find((i) => i.id === iid);
      Object.assign(it, { result, value });
      return { ...it };
    },
    meetingNote: async (code, mid, text) => {
      calls.push(["note", text]);
      return item(9, "W", "会上记录", { result: "note", value: text, decided_by: "许晴" });
    },
    meetingMinutesState: async () => ({}),
    meetingReturn: async (code, mid, key, returned) => {
      calls.push(["return", mid, key, returned]);
      state.meeting = { ...state.meeting, returns: state.meeting.returns.map((x) => (x.key === key ? { ...x, state: returned ? "ok" : "wait" } : x)) };
      return { returns: state.meeting.returns };
    },
    meetingPreview: async () => ({ effects: [], unmarked: 0, drafts: 0 }),
  },
}));
const { default: MeetingTabs, tally, baseline } = await import("./MeetingTabs.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; calls.length = 0; });
const btn = (t, scope = el) => [...scope.querySelectorAll("button")].find((b) => b.textContent.includes(t));
const render = async () => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><MeetingTabs code="BANK-A" kind="kickoff" title="启动会" /></MemoryRouter>); });
};
const type = async (input, v) => {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(input, v);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
};
const sub = () => el.querySelector('[aria-label="会议模式"]');

test("issue 1231 会上记录不计入会上进度", () => {
  expect(tally(fresh().meeting.items)).toEqual({ total: 4, done: 1, pending: 2, open: 1, drafts: 0 });
});

test("issue 1231 会议模式三个子页签，请您确认显示会上 N · 会后 N", async () => {
  state = fresh();
  await render();
  const labels = [...sub().querySelectorAll("button")].map((b) => b.textContent);
  expect(labels).toEqual(["请您确认（会上 2 · 会后 2）", "议程投屏", "会上记录 1", "记录台"]);   // A228（issue 1527）：通用会议加记录台
  expect(el.querySelector('[aria-label="请您确认"]').textContent).not.toContain("风险部对归口有分歧");
});

test("issue 1231 议程投屏只读，按类别列要定的事，不出现会上记录", async () => {
  state = fresh();
  await render();
  await act(async () => { btn("议程投屏", sub()).click(); });
  const ag = el.querySelector('[aria-label="议程投屏"]');
  expect(ag.textContent).toContain("范围：组织范围、系统范围");
  expect(ag.textContent).toContain("不构成测评或认证结论");
  expect(ag.textContent).not.toContain("风险部");
  expect(ag.querySelector("button")).toBeNull();
});

test("issue 1231 会上记录：主持提示默认展开，记一条只在我方笔记本", async () => {
  state = fresh();
  await render();
  await act(async () => { btn("会上记录", sub()).click(); });
  expect(el.querySelector('[aria-label="主持提示"]').open).toBe(true);
  expect(el.textContent).toContain("三种接法");
  const box = el.querySelector('[aria-label="会上记录"]');
  expect(box.textContent).toContain("风险部对归口有分歧");
  expect(box.textContent).toContain("不投屏");
  await type(box.querySelector("textarea"), "客户希望 12-25 不安排访谈");
  await act(async () => { btn("记一条", box).click(); });
  expect(calls).toContainEqual(["note", "客户希望 12-25 不安排访谈"]);
  expect(el.querySelector('[aria-label="会上记录"]').textContent).toContain("客户希望 12-25 不安排访谈");
});

test("issue 1231 会上改是弹框：对照原建议值和客户说法，可打“会后”进回收", async () => {
  state = fresh();
  await render();
  await act(async () => { btn("改", el.querySelector('[data-item="4"]')).click(); });
  const dlg = el.querySelector('dialog[aria-label="会上改：系统范围"]');
  expect(dlg.querySelector('[aria-label="原建议值"]').textContent).toContain("建议4");
  expect(dlg.textContent).toContain("客户会上的说法");
  expect(btn("保存", dlg).disabled).toBe(true);
  await type(dlg.querySelector("textarea"), "核心系统 + 网银");
  await act(async () => { btn("保存", dlg).click(); });
  expect(calls).toContainEqual(["mark", 4, "change", "核心系统 + 网银"]);
  await act(async () => { btn("改", el.querySelector('[data-item="1"]')).click(); });
  const d2 = el.querySelector("dialog");
  await act(async () => { btn("会后确认", d2).click(); });
  await act(async () => { btn("保存", d2).click(); });
  expect(calls).toContainEqual(["mark", 1, "pending", ""]);
  expect(el.querySelector("dialog")).toBeNull();
});

test("issue 1231 回收基线：会后项按已回流 / 逾期 / 未回流计数", async () => {
  const items = [...fresh("confirmed").meeting.items, item(8, "Z", "更正：现场窗口", { source: "2", result: "correction" })];
  items[2].overdue = true;
  expect(baseline(items)).toMatchObject({ ok: 1, late: 1, wait: 0 });
  state = fresh("confirmed");
  state.meeting.items.push(item(8, "Z", "更正：现场窗口", { source: "2", result: "correction" }));
  await render();
  await act(async () => { btn("回收", el.querySelector('[role="tablist"]')).click(); });
  const b = el.querySelector('[aria-label="会后回流"]');
  expect(b.textContent).toContain("回流基线 2 项 · 已回流 1 · 逾期 0 · 未回流 1");
  expect(b.textContent).toContain("现场窗口");
});

test("issue 1335 回流基线表：材料 / 谁提供 / 截止 / 状态 / 去处理，含启动会固定回流材料", async () => {
  state = fresh("confirmed");
  await render();
  await act(async () => { btn("回收", el.querySelector('[role="tablist"]')).click(); });
  const b = el.querySelector('[aria-label="会后回流"]');
  expect([...b.querySelectorAll("th")].map((t) => t.textContent)).toEqual(["材料", "谁提供", "截止", "状态", "去处理"]);
  for (const t of ["会议纪要客户签认版", "参会签到表", "范围与计划确认单 + 授权书签回", "客户联系人表", "固定回流材料 4 项"]) expect(b.textContent).toContain(t);
  expect(b.querySelector('a[href="/project/BANK-A/settings?tab=team"]').textContent).toContain("通讯录");
  await act(async () => { btn("纪要", b).click(); });
  expect(el.querySelector('[role="tab"][aria-selected="true"]').textContent).toContain("纪要");
});

test("issue 1342 固定回流材料：状态与截止取接口，点“已回流”登记、再点撤销", async () => {
  state = fresh("confirmed");
  await render();
  await act(async () => { btn("回收", el.querySelector('[role="tablist"]')).click(); });
  const b = el.querySelector('[aria-label="会后回流"]');
  expect(b.textContent).toContain("固定回流材料 4 项（已回流 1）");
  const row = (t) => [...b.querySelectorAll("tr")].find((r) => r.textContent.includes(t));
  expect(row("会议纪要客户签认版").textContent).toContain("2026-12-16");
  expect(row("会议纪要客户签认版").textContent).toContain("逾期 · 已冒泡");
  expect(row("客户联系人表").textContent).toContain("已回流");
  await act(async () => { btn("已回流", row("参会签到表")).click(); });
  expect(calls).toContainEqual(["return", 7, "sign_in", true]);
  const b2 = el.querySelector('[aria-label="会后回流"]');
  expect(b2.textContent).toContain("固定回流材料 4 项（已回流 2）");
  await act(async () => { btn("撤销回流", [...b2.querySelectorAll("tr")].find((r) => r.textContent.includes("客户联系人表"))).click(); });
  expect(calls).toContainEqual(["return", 7, "contacts", false]);
});
