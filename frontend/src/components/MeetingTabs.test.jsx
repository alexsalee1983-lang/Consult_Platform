// 六期 A128：会议四页签通用组件（接口打桩，只用虚拟客户 BANK-A）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
let state;
const item = (id, category, label, extra = {}) => ({
  id, category, category_name: { A: "范围", B: "周期", F: "期望与约束" }[category], key: `k${id}`, label,
  suggested: `建议${id}`, source: id === 3 ? "" : "合同要点卡", result: "", result_name: "", value: "", draft: false, ...extra,
});
const fresh = () => ({
  list: [{ id: 7, kind: "kickoff", kind_name: "启动会", status: "open" }],
  meeting: { id: 7, kind: "kickoff", kind_name: "启动会", status: "open",
    items: [item(1, "A", "组织范围"), item(2, "B", "现场窗口"), item(3, "F", "口径敏感点", { draft: true, result: "change", value: "用“差距”" })] },
  preview: { effects: [{ kind: "change_order", item: "k3", text: "合同外需求成变更单候选，项目经理在需求页处理" },
    { kind: "event", target: "issues", item: "k2", text: "“现场窗口”待定，进问题清单" }], unmarked: 1, drafts: 1 },
});
vi.mock("./StrictCards.jsx", () => ({ default: ({ code }) => <div data-testid="strict-cards">摘要卡导入 {code}</div> }));
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    meetings: async () => ({ items: state.list }),
    openMeeting: async (code, kind) => { calls.push(["open", kind]); state.list = [{ ...state.meeting, items: undefined }]; return state.meeting; },
    meeting: async () => state.meeting,
    markMeetingItem: async (code, mid, iid, result, value) => {
      calls.push(["mark", iid, result, value]);
      const it = state.meeting.items.find((i) => i.id === iid);
      Object.assign(it, { result, value, draft: false });
      return it;
    },
    meetingMinutes: async (code, mid, file) => { calls.push(["minutes", file.name]); return { job_id: 1, status: "queued" }; },
    meetingMinutesState: async () => ({ status: "", error: "" }),
    meetingPreview: async () => state.preview,
    correctMeeting: async (code, mid, text, itemId) => {
      calls.push(["correct", text, itemId]);
      const row = { id: 99, category: "Z", category_name: "追加更正", key: "correction", label: "更正：组织范围",
        source: String(itemId ?? ""), result: "correction", result_name: "追加更正", value: text, draft: false };
      state.meeting.items.push(row);
      return row;
    },
    confirmMeeting: async () => { calls.push(["confirm"]); state.meeting.status = "confirmed"; return state.meeting; },
  },
}));
const { default: MeetingTabs, tally } = await import("./MeetingTabs.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; calls.length = 0; });
const btn = (t, scope = el) => [...scope.querySelectorAll("button")].find((b) => b.textContent.includes(t));
const render = async (props = {}) => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><MeetingTabs code="BANK-A" kind="kickoff" title="启动会" {...props} /></MemoryRouter>); });
};
const tab = async (name) => { await act(async () => { btn(name, el.querySelector('[role="tablist"]')).click(); }); };

test("tally 按结果分会上已定 / 会后（待定）/ 未点 / 待核对", () => {
  const t = tally(fresh().meeting.items);
  expect(t).toEqual({ total: 3, done: 1, pending: 0, open: 2, drafts: 1 });
});

test("固定四页签，默认会议模式；同一组件按 kind 复用", async () => {
  state = fresh();
  await render();
  const tabs = [...el.querySelectorAll('[role="tab"]')].map((b) => b.textContent);
  expect(tabs.map((t) => t.replace(/\d.*$/, "").trim())).toEqual(["会议模式", "纪要", "回收", "意见"]);
  expect(el.querySelector('[role="tab"][aria-selected="true"]').textContent).toContain("会议模式");
  expect(el.textContent).toContain("启动会");
  expect(el.textContent).toContain("待补来源");          // 没有来源的项明示
  expect(el.textContent).toContain("待核对");            // Agent 预填的 ◆
});

test("A188（N-01）：页签进地址——?tab=back 直达回收，切页签写回 ?tab=", async () => {
  state = fresh();
  let loc;
  const Spy = () => { loc = useLocation(); return null; };
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={["/project/BANK-A/n1-meet?tab=back"]}><Spy /><MeetingTabs code="BANK-A" kind="kickoff" title="启动会" /></MemoryRouter>);
  });
  expect(el.querySelector('[role="tab"][aria-selected="true"]').textContent).toContain("回收");
  await tab("纪要");
  expect(el.querySelector('[role="tab"][aria-selected="true"]').textContent).toContain("纪要");
  expect(loc.search).toBe("?tab=min");
});

test("没开过会：点“开始会议”按 kind 建会", async () => {
  state = fresh();
  state.list = [];
  await render();
  expect(el.textContent).toContain("还没有启动会");
  await act(async () => { btn("开始会议").click(); });
  expect(calls).toContainEqual(["open", "kickoff"]);
  expect(el.querySelector('[role="tablist"]')).not.toBeNull();
});

test("会议模式：确认 / 改为… / 待定 逐项点选，改要填值", async () => {
  state = fresh();
  await render();
  const row = el.querySelector('[data-item="1"]');
  await act(async () => { btn("确认", row).click(); });
  expect(calls).toContainEqual(["mark", 1, "confirm", ""]);
  const row2 = el.querySelector('[data-item="2"]');
  await act(async () => { btn("改", row2).click(); });
  const input = row2.querySelector("textarea");
  expect(btn("保存", row2).disabled).toBe(true);
  await act(async () => {
    const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
    set.call(input, "12-15 ～ 12-24");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { btn("保存", row2).click(); });
  expect(calls).toContainEqual(["mark", 2, "change", "12-15 ～ 12-24"]);
  await act(async () => { btn("待定", el.querySelector('[data-item="3"]')).click(); });
  expect(calls).toContainEqual(["mark", 3, "pending", ""]);
});

test("纪要：会上已定进纪要骨架、待定列为会后确认；可导入纪要文件", async () => {
  state = fresh();
  state.meeting.items[0].result = "confirm";
  state.meeting.items[1].result = "pending";
  await render();
  await tab("纪要");
  const minutes = el.querySelector('[aria-label="纪要骨架"]');
  expect(minutes.textContent).toContain("组织范围");
  expect(el.querySelector('[aria-label="会后确认事项"]').textContent).toContain("现场窗口");
  const input = el.querySelector('input[type="file"]');
  Object.defineProperty(input, "files", { value: [new File(["x"], "纪要.docx")] });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(calls).toContainEqual(["minutes", "纪要.docx"]);
});

test("回收：先看影响预览，还有未点的项不能确认；全部点完后确认刷新下游", async () => {
  state = fresh();
  await render();
  await tab("回收");
  expect(el.textContent).toContain("进问题清单");
  expect(btn("确认并刷新下游").disabled).toBe(true);
  state.meeting.items.forEach((i) => { i.result = "confirm"; i.draft = false; });
  state.preview = { ...state.preview, unmarked: 0, drafts: 0 };
  await tab("会议模式");
  await tab("回收");
  expect(btn("确认并刷新下游").disabled).toBe(false);
  await act(async () => { btn("确认并刷新下游").click(); });
  expect(calls).toContainEqual(["confirm"]);
  expect(el.textContent).toContain("已确认");
});

test("意见：改为… 的项与变更单候选列出去向", async () => {
  state = fresh();
  await render();
  await tab("意见");
  const op = el.querySelector('[aria-label="意见去向"]');
  expect(op.textContent).toContain("口径敏感点");
  expect(op.textContent).toContain("用“差距”");
  expect(op.textContent).toContain("变更单候选");
});

test("接口报错（如该会回流在对应工作页处理）原样提示", async () => {
  state = fresh();
  const { api } = await import("../api.js");
  const orig = api.markMeetingItem;
  api.markMeetingItem = async () => { throw Object.assign(new Error("中期汇报回流在对应工作页处理"), { status: 409 }); };
  await render();
  await act(async () => { btn("确认", el.querySelector('[data-item="1"]')).click(); });
  expect(el.textContent).toContain("中期汇报回流在对应工作页处理");
  api.markMeetingItem = orig;
});

test("六期 F1：非项目经理点完后不出确认按钮，显示等项目经理确认", async () => {
  state = fresh();
  state.meeting.items.forEach((i) => { i.result = "confirm"; i.draft = false; });
  state.preview = { ...state.preview, unmarked: 0, drafts: 0 };
  state.meeting.allowed_actions = [];
  state.meeting.blocked_reason = "会议回流只有本项目项目经理能确认";
  await render();
  await tab("回收");
  expect(btn("确认并刷新下游")).toBeUndefined();
  expect(el.textContent).toContain("已点完，等项目经理确认");
});

test("AC-settings-12 已开的会只读：确认项不能再点，纪要只能追加更正；更正不计入会上进度", async () => {
  state = fresh();
  state.meeting.status = "confirmed";
  state.meeting.items.forEach((i) => { i.result = "confirm"; i.draft = false; });
  await render();
  expect(btn("确认", el.querySelector('[data-item="1"]'))).toBeUndefined();
  await tab("纪要");
  expect(el.querySelector('input[type="file"]')).toBeNull();
  const box = el.querySelector('[aria-label="追加更正"]');
  const sel = box.querySelector("select");
  const ta = box.querySelector("textarea");
  expect(btn("追加更正", box).disabled).toBe(true);
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set.call(sel, "1");
    sel.dispatchEvent(new Event("change", { bubbles: true }));
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "组织范围补一家分行（虚拟）");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { btn("追加更正", box).click(); });
  expect(calls).toContainEqual(["correct", "组织范围补一家分行（虚拟）", 1]);
  expect(el.querySelector('[aria-label="更正记录"]').textContent).toContain("组织范围补一家分行");
  expect(el.querySelector('[aria-label="纪要骨架"]').textContent).not.toContain("更正：");
  expect(tally(state.meeting.items).total).toBe(3);
});

test("严格档启动会：回收页签可导入摘要卡，标准档看不到", async () => {
  state = fresh();
  await render({ strict: true });
  expect(el.querySelector('[data-testid="strict-cards"]')).toBeNull();
  await tab("回收");
  expect(el.querySelector('[data-testid="strict-cards"]').textContent).toContain("BANK-A");
});

test("标准档启动会回收页签没有摘要卡导入", async () => {
  state = fresh();
  await render();
  await tab("回收");
  expect(el.querySelector('[data-testid="strict-cards"]')).toBeNull();
});

test("issue 2150 C：会上还没有一条可确认的（方案评审会开会时没有评审意见）——“请您确认”列表照出，给一行空提示", async () => {
  state = fresh();
  state.meeting.items = [];
  await render();
  const ul = el.querySelector('ul[aria-label="请您确认"]');
  expect(ul).not.toBeNull();
  expect(ul.querySelectorAll("li[data-item]").length).toBe(0);
  expect(ul.textContent).toContain("还没有要客户确认的事项");
  expect(el.querySelector('[aria-label="会上进度"]').textContent).toContain("未点 0");
});
