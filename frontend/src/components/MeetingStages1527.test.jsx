// 六期 A228（issue 1527）：会议页一页三段、记录台 5 标签速记、回流预览一键提交、二次汇报修订对照、严格保护提示条（接口打桩，只用虚拟客户 BANK-A）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
let state;
const item = (id, category, label, extra = {}) => ({
  id, category, category_name: { A: "范围", B: "周期", W: "会上记录" }[category], key: `k${id}`, label,
  suggested: `建议${id}`, source: "合同要点卡", result: "", value: "", draft: false, ...extra,
});
const fresh = (over = {}) => ({
  list: [{ id: 7, kind: "kickoff", status: "open" }],
  meeting: { id: 7, kind: "kickoff", kind_name: "启动会", status: "open",
    items: [item(1, "A", "组织范围", { result: "confirm" }), item(2, "B", "现场窗口", { result: "pending" }), item(3, "A", "信用卡中心")] },
  prev: null, plans: [], reflow: { rows: [
    { id: 1, text: "组织范围", category: "A", category_name: "范围", disp: "确认", tags: [], dest: "项目全景" },
    { id: 2, text: "现场窗口", category: "B", category_name: "周期", disp: "待定", tags: [], dest: "离线确认表" }] }, ...over,
});
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    meetings: async () => ({ items: state.list }),
    meeting: async (code, mid) => (mid === 7 ? state.meeting : state.prev),
    openMeeting: async () => state.meeting,
    clientMeetings: async () => ({ items: state.plans }),
    markMeetingItem: async (code, mid, iid, result, value) => {
      calls.push(["mark", iid, result, value]);
      const it = state.meeting.items.find((i) => i.id === iid);
      return Object.assign(it, { result, value });
    },
    meetingNote: async (code, mid, text, tag) => { calls.push(["note", text, tag]); return item(9, "W", "会上记录", { result: "note", value: text, tags: [tag] }); },
    meetingItemTag: async (code, mid, iid, body) => { calls.push(["tag", iid, body]); if (state.tagErr) throw state.tagErr; return { id: iid, ...body }; },
    meetingReflow: async () => { if (state.reflowErr) throw state.reflowErr; return state.reflow; },
    meetingReflowCommit: async (code, mid, rows) => { calls.push(["commit", rows]); if (state.commitErr) throw state.commitErr; return { submitted_at: "12-16 10:00" }; },
    meetingPreview: async () => ({ effects: [], unmarked: 0, drafts: 0 }),
    meetingMinutesState: async () => ({ status: "", error: "" }),
  },
}));
const { default: MeetingTabs } = await import("./MeetingTabs.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; calls.length = 0; vi.useRealTimers(); });
const btn = (t, scope = el) => [...scope.querySelectorAll("button")].find((b) => b.textContent.includes(t));
const stageBar = () => el.querySelector('[aria-label="会议三段"]');
const pressed = () => stageBar().querySelector('[aria-pressed="true"]').textContent;
const render = async (props = {}, url = "/project/BANK-A/n1-meet") => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[url]}><MeetingTabs code="BANK-A" kind="kickoff" title="启动会" {...props} /></MemoryRouter>);
  });
  await act(async () => {});
};

test("三段按会议时间自动切换，可点回看", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-16T02:00:00Z"));
  state = fresh({ plans: [{ name: "启动会", date: "2026-12-18" }] });
  await render();
  expect(pressed()).toContain("会前");
  expect(el.querySelector('[aria-label="议程"]').textContent).toContain("范围");
  expect(el.querySelector('[aria-label="通知文本"]').textContent).toContain("【BANK-A · 启动会 · 会议通知】");
  if (root) act(() => root.unmount()); el.remove();
  state = fresh({ plans: [{ name: "启动会", date: "2026-12-16" }] });
  await render();
  expect(pressed()).toContain("会上");
  if (root) act(() => root.unmount()); el.remove();
  state = fresh({ meeting: { ...fresh().meeting, status: "confirmed" } });
  await render();
  expect(pressed()).toContain("会后");
  expect(el.querySelector('[aria-label="回流预览"]')).toBeTruthy();
  await act(async () => { btn("会前", stageBar()).click(); });
  expect(pressed()).toContain("会前");
});

test("记录台：5 标签速记与 A～G 同显，1～4 处置、记为变更", async () => {
  state = fresh();
  await render();
  await act(async () => { btn("记录台", el.querySelector('[aria-label="会议模式"]')).click(); });
  const desk = el.querySelector('[aria-label="会上记录台"]');
  expect(desk.textContent).toContain("A 范围");
  expect(desk.textContent).toContain("B 周期");
  const tags = [...desk.querySelector('[aria-label="速记"]').querySelectorAll("button")].map((b) => b.textContent);
  expect(tags).toEqual(["客户意见", "决定", "行动项", "风险", "敏感措辞"]);
  const ta = desk.querySelector('[aria-label="速记内容"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "客户希望路线图按季度排");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { btn("客户意见", desk.querySelector('[aria-label="速记"]')).click(); });
  expect(calls).toContainEqual(["note", "客户希望路线图按季度排", "客户意见"]);
  await act(async () => { desk.dispatchEvent(new KeyboardEvent("keydown", { key: "1", bubbles: true })); });
  expect(calls).toContainEqual(["mark", 1, "confirm", ""]);
  await act(async () => { desk.dispatchEvent(new KeyboardEvent("keydown", { key: "4", bubbles: true })); });
  expect(calls).toContainEqual(["tag", 2, { as_change: true }]);
});

test("回流预览：去向修改后一键提交，只调一次接口", async () => {
  state = fresh({ meeting: { ...fresh().meeting, status: "confirmed" } });
  await render();
  const pv = el.querySelector('[aria-label="回流预览"]');
  expect(pv.textContent).not.toContain("按程序规则预览");
  const sel = pv.querySelector('[aria-label="去向：现场窗口"]');
  expect(sel.value).toBe("离线确认表");
  await act(async () => { sel.value = "我的任务"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  await act(async () => { btn("提交回流", pv).click(); });
  await act(async () => { btn("确认提交", pv).click(); });
  const commits = calls.filter((c) => c[0] === "commit");
  expect(commits.length).toBe(1);
  expect(commits[0][1]).toEqual([{ id: 1, dest: "项目全景" }, { id: 2, dest: "我的任务" }]);
  expect(pv.textContent).toContain("已提交");
});

test("回流预览：取数 500 显示出错态与重试，不假预览，重试成功出表", async () => {
  state = fresh({ meeting: { ...fresh().meeting, status: "confirmed" }, reflowErr: Object.assign(new Error("服务器错误"), { status: 500 }) });
  await render();
  expect(el.querySelector('[aria-label="回流预览"]')).toBeNull();
  expect(el.textContent).toContain("回流预览：这部分没取到");
  expect(el.textContent).not.toContain("按程序规则预览");
  state.reflowErr = null;
  await act(async () => { btn("重试").click(); });
  await act(async () => {});
  expect(el.querySelector('[aria-label="回流预览"] table')).toBeTruthy();
});

test("回流预览：取数 404 走统一 404 出口", async () => {
  state = fresh({ meeting: { ...fresh().meeting, status: "confirmed" }, reflowErr: Object.assign(new Error("未找到"), { status: 404 }) });
  await render();
  expect(el.querySelector('[aria-label="项目不存在"]')).toBeTruthy();
});

test("回流预览：提交 404/500 显示后端错误，不出现“尚未上线”", async () => {
  for (const status of [404, 500]) {
    state = fresh({ meeting: { ...fresh().meeting, status: "confirmed" }, commitErr: Object.assign(new Error(`整批未写入 ${status}`), { status }) });
    await render();
    const pv = el.querySelector('[aria-label="回流预览"]');
    await act(async () => { btn("提交回流", pv).click(); });
    await act(async () => { btn("确认提交", pv).click(); });
    expect(pv.textContent).toContain(`整批未写入 ${status}`);
    expect(pv.textContent).not.toContain("尚未上线");
    act(() => root.unmount()); el.remove(); root = el = undefined;
  }
});

test("速记标签保存 404：显示“保存失败”，条目标签不变", async () => {
  state = fresh({ tagErr: Object.assign(new Error(""), { status: 404 }) });
  await render();
  await act(async () => { btn("记录台", el.querySelector('[aria-label="会议模式"]')).click(); });
  const desk = el.querySelector('[aria-label="会上记录台"]');
  await act(async () => { desk.dispatchEvent(new KeyboardEvent("keydown", { key: "4", bubbles: true })); });
  expect(el.textContent).toContain("保存失败");
  expect(state.meeting.items[2].as_change).toBeUndefined();
});

test("二次汇报：标“第 2 次”并出修订对照", async () => {
  const cur = fresh().meeting;
  state = fresh({
    list: [{ id: 7, kind: "kickoff" }, { id: 5, kind: "kickoff" }],
    meeting: { ...cur, status: "confirmed", items: [item(1, "A", "组织范围", { suggested: "总行及信用卡中心" })] },
    prev: { id: 5, items: [item(1, "A", "组织范围", { suggested: "总行" })] },
  });
  await render();
  expect(el.textContent).toContain("第 2 次");
  const rv = el.querySelector('[aria-label="修订对照"]');
  expect(rv.textContent).toContain("第 2 次 对 第 1 次");
  expect(rv.textContent).toContain("总行及信用卡中心");
});

test("严格保护项目页头提示条；月度例会只有议题与回流", async () => {
  state = fresh();
  await render({ strict: true });
  expect(el.querySelector('[aria-label="严格保护提示"]')).toBeTruthy();
  if (root) act(() => root.unmount()); el.remove();
  state = fresh({ list: [], meeting: null });
  await render({ kind: "monthly", title: "月度例会", light: true });
  expect([...stageBar().querySelectorAll("button")].map((b) => b.textContent.replace(" · 当前", ""))).toEqual(["会前议题", "会后回流"]);
  expect(el.querySelector('[aria-label="议题"]').textContent).toContain("逾期任务");
  expect(el.querySelector('[aria-label="参会与分工"]')).not.toBeNull();   // issue 2035：60-v10 月度例会也有参会与分工（不导出离线记录表与会议 PPT）
});
