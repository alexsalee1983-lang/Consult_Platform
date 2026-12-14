// #1146：中期汇报会、方案评审会接各自的回流接口，四页签同启动会（接口打桩，只用虚拟客户 BANK-A）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
let mid, rev, clo;
const k = (id, extra = {}) => ({ id, category: "K", category_name: "发现", key: `F-0${id}`, label: `F-0${id} 牵头部门`,
  suggested: "未明确牵头部门", source: "D4 发现表", result: "", result_name: "", value: "", ...extra });
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    midtermReturn: async () => ({ meeting: mid }),
    openMidtermReturn: async () => { calls.push(["open-mid"]); mid = { id: 3, kind: "midterm", status: "open", items: [k(1), k(2)] }; return mid; },
    markMidterm: async (code, iid, result, value) => {
      calls.push(["mark-mid", iid, result, value]);
      const it = mid.items.find((i) => i.id === iid);
      Object.assign(it, { result, value, result_name: { accept: "接受", reword: "改措辞", evidence: "不接受，补证" }[result] });
      return it;
    },
    midtermPreview: async () => ({ effects: [{ kind: "reword", item: "F-02", text: "F-02 现状改用客户确认的措辞" }], unmarked: 0 }),
    confirmMidterm: async () => { calls.push(["confirm-mid"]); mid.status = "confirmed"; return {}; },
    reviewReturn: async () => ({ meeting: rev, can_confirm: true, targets: [
      { value: "D5", name: "目标方案整件", group: "目标方案" },
      { value: "D5-2", name: "目标方案第 2 章　运营指标", group: "目标方案" },
      { value: "RM:M-01", name: "路线图措施“建立夜间值守”", group: "路线图措施" }] }),
    openReviewReturn: async () => rev,
    addReviewOpinion: async (code, text, target) => {
      calls.push(["opinion", text, target]);
      const row = { id: 9, category: "R", target, target_name: "目标方案第 2 章", text, result: "", result_name: "", value: "" };
      rev.items.push(row);
      return { ...row };
    },
    markReview: async (code, iid, result, value) => {
      calls.push(["mark-rev", iid, result, value]);
      const row = rev.items.find((i) => i.id === iid);
      Object.assign(row, { result, result_name: "接受", value });
      return { ...row };
    },
    reviewPreview: async () => ({ effects: [{ kind: "stale", item: 9, text: "D5-2 标需更新" }], unmarked: 0 }),
    confirmReview: async () => ({}),
    meetings: async () => ({ items: clo?.opened ? [clo] : [] }),
    meeting: async () => clo,
    openMeeting: async (code, kind) => { calls.push(["open", kind]); clo.opened = true; return clo; },
    markMeetingItem: async (code, mid2, iid, result) => {
      const it = clo.items.find((i) => i.id === iid);
      Object.assign(it, { result, result_name: "确认" });
      return it;
    },
    meetingPreview: async () => ({ effects: [{ kind: "acceptance", item: "accept_aa", text: "“验收对照 1 · 培训 1 次”会上确认，回写收尾 › 验收对照" }], unmarked: 0 }),
  },
}));
const { default: MeetingTabs, MIDTERM, REVIEW } = await import("./MeetingTabs.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; calls.length = 0; });
const btn = (t, scope = el) => [...scope.querySelectorAll("button")].find((b) => b.textContent.includes(t));
const render = async (src, title) => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><MeetingTabs code="BANK-A" src={src} title={title} /></MemoryRouter>); });
};
const tab = async (name) => { await act(async () => { btn(name, el.querySelector('[role="tablist"]')).click(); }); };
const type = (node, v) => {
  const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node), "value").set;
  set.call(node, v);
  node.dispatchEvent(new Event("input", { bubbles: true }));
};

test("中期汇报会：发现逐条 接受 / 补证 / 改措辞，回收由项目经理确认", async () => {
  mid = null;
  await render(MIDTERM, "中期汇报会");
  await act(async () => { btn("开始会议").click(); });
  expect(calls).toContainEqual(["open-mid"]);
  const rows = el.querySelectorAll('[aria-label="请您确认"] li');
  expect([...rows[0].querySelectorAll("button")].map((b) => b.textContent)).toEqual(["接受", "补证", "改措辞"]);
  await act(async () => { btn("接受", rows[0]).click(); });
  await act(async () => { btn("改措辞", rows[1]).click(); });
  const ta = el.querySelector('textarea[aria-label^="改为"]');
  await act(async () => { type(ta, "牵头部门已定为风险部"); });
  await act(async () => { btn("保存").click(); });
  expect(calls).toContainEqual(["mark-mid", 2, "reword", "牵头部门已定为风险部"]);
  await tab("意见");
  expect(el.textContent).toContain("改措辞回写");
  await tab("回收");
  await act(async () => { btn("确认并刷新下游").click(); });
  expect(calls).toContainEqual(["confirm-mid"]);
});

test("方案评审会：会上录入评审意见再逐条处理", async () => {
  rev = { id: 4, kind: "review", status: "open", items: [] };
  await render(REVIEW, "方案评审会");
  const box = el.querySelector('[aria-label="录入评审意见"]');
  const sel = box.querySelector('select[aria-label="涉及"]');
  expect([...sel.options].map((o) => o.textContent)).toEqual(["选涉及的交付件或章", "目标方案整件", "目标方案第 2 章　运营指标", "路线图措施“建立夜间值守”"]);
  expect(box.textContent).not.toMatch(/D\d|RM:|M-\d/);     // #1197：界面不出现内部编号
  await act(async () => { sel.value = "D5-2"; sel.dispatchEvent(new Event("change", { bubbles: true })); type(box.querySelector("textarea"), "牵头部门写风险部"); });
  await act(async () => { btn("记一条", box).click(); });
  expect(calls).toContainEqual(["opinion", "牵头部门写风险部", "D5-2"]);
  const row = el.querySelector('[aria-label="请您确认"] li');
  expect(row.textContent).toContain("目标方案第 2 章");
  expect([...row.querySelectorAll("button")].map((b) => b.textContent)).toEqual(["接受", "转变更单", "Agent 回改"]);
  await act(async () => { btn("接受", row).click(); });
  expect(calls).toContainEqual(["mark-rev", 9, "accept", ""]);
  await tab("意见");
  expect(el.querySelector('[aria-label="意见去向"]').textContent).toContain("D5-2 标需更新");
});

test("结项汇报会：验收对照逐条确认，回收页签标出回写收尾 › 验收对照（D07）", async () => {
  clo = { id: 5, kind: "closing", status: "open", allowed_actions: {}, items: [
    { id: 1, category: "S", category_name: "结项", key: "accept_aa", label: "验收对照 1 · 培训 1 次", suggested: "培训 1 次",
      source: "验收对照", result: "", result_name: "", value: "" }] };
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><MeetingTabs code="BANK-A" kind="closing" title="结项汇报会" /></MemoryRouter>); });
  await act(async () => { btn("开始会议").click(); });
  expect(calls).toContainEqual(["open", "closing"]);
  expect(el.textContent).toContain("验收对照 1 · 培训 1 次");
  await tab("回收");
  expect(el.textContent).toContain("验收对照回写");
});
