// 四期 A41：驾驶舱右侧抽屉（接口打桩，只用虚拟客户）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
const sent = [];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
  sendMessage: async (id, message, onDelta, onTool, page) => {
    sent.push({ id, message, page }); onDelta("草稿回复");
    if (message.includes("严格档")) return { message_id: 98, landings: [{ id: 6, conversation_id: id, message_id: 98, kind: "objection",
      kind_name: "客户异议应答", dest: "", text: "", status: "pending", needs_summary: true }] };
    const landings = message.includes("外包") ? [{ id: 5, conversation_id: id, message_id: 99, kind: "customization", kind_name: "定制项",
      dest: "项目经理确认后生效", text: message, status: "pending" }] : [];
    return { message_id: 99, landings };
  },
}));
const { default: AdvisorDrawer } = await import("./AdvisorDrawer.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(path, code = "BANK-A") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><AdvisorDrawer code={code} /></MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; sent.length = 0; });
const click = (node) => act(async () => { node.click(); });
const byText = (t, sel = "button") => [...el.querySelectorAll(sel)].find((b) => b.textContent.includes(t));

const TASKS = {
  kinds: { confirmation: { name: "确认卡" }, deliverable_review: { name: "待签署" } },
  tasks: [
    { kind: "deliverable_review", ref_id: 2, title: "D4 差距分析", project_code: "BANK-A", link: "/project/BANK-A/deliverables/D4", blocked: "" },
    { kind: "confirmation", ref_id: 3, title: "别的项目", project_code: "GRID-B", link: "/project/GRID-B", blocked: "" },
  ],
};

test("沿用本项目最近的咨询师对话，发消息带当前页", async () => {
  stub.myTasks = async () => TASKS;
  stub.conversations = async () => [{ id: 7, agent_code: "consultant-lead" }];
  stub.conversation = async () => ({ id: 7, agent_code: "consultant-lead", messages: [{ id: 1, role: "user", content: "上次的问题", status: "ok" }] });
  await render("/project/BANK-A/deliverables/D4");
  expect(byText("待我处理 1")).toBeTruthy();                         // 按钮上带本项目待办数，别的项目不算
  await click(byText("顾问对话"));
  expect(el.querySelector('[aria-label="顾问对话说明"]').textContent).toContain("经网关调用公司私有化模型");   // #2009 60-v10
  expect(el.textContent).toContain("当前页：交付管理 · 交付件");
  expect(el.textContent).toContain("上次的问题");
  const ta = el.querySelector("textarea");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "这一章还缺什么");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { el.querySelector("form.composer").requestSubmit(); });
  expect(sent).toEqual([{ id: 7, message: "这一章还缺什么", page: "交付管理 · 交付件" }]);
  expect(el.textContent).toContain("草稿回复");
});

test("没有对话时发第一条才新建；待我处理只列本项目", async () => {
  stub.myTasks = async () => TASKS;
  stub.conversations = async () => [];
  const created = [];
  stub.createConversation = async (code, page) => { created.push([code, page]); return { id: 11, agent_code: "consult-coordinator", messages: [] }; };
  await render("/project/BANK-A/n3-report?part=facts");
  await click(byText("顾问对话"));
  expect(created).toEqual([]);
  await click(byText("待我处理（1）"));
  const list = el.querySelector('[aria-label="待我处理"]');
  expect(list.textContent).toContain("D4 差距分析");
  expect(list.textContent).not.toContain("别的项目");
  expect(list.querySelector("a").getAttribute("href")).toBe("/project/BANK-A/deliverables/D4");
  await click(byText("对话", "nav button"));
  const ta = el.querySelector("textarea");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "分析页怎么看");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { el.querySelector("form.composer").requestSubmit(); });
  expect(created).toEqual([["BANK-A", "中期汇报 · 材料"]]);                      // 不选 Agent：只带当前页，平台路由
  expect(sent[0]).toEqual({ id: 11, message: "分析页怎么看", page: "中期汇报 · 材料" });
});

async function type(text) {
  const ta = el.querySelector("textarea");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, text);
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { el.querySelector("form.composer").requestSubmit(); });
}

test("A63：不显示 Agent 选择；说的事出落地卡，确认后才落地", async () => {
  stub.myTasks = async () => ({ kinds: {}, tasks: [] });
  stub.conversations = async () => [{ id: 7, agent_code: "compliance-basis" }];
  stub.conversation = async () => ({ id: 7, messages: [], landings: [] });
  const decided = [];
  stub.decideLanding = async (cid, lid, decision) => { decided.push([cid, lid, decision]); return { id: lid, conversation_id: cid, message_id: 99, kind: "customization", kind_name: "定制项", text: "x", status: "landed" }; };
  await render("/project/BANK-A/deliverables/D4");
  await click(byText("顾问对话"));
  expect(el.querySelector("select")).toBeNull();
  expect(el.textContent).not.toContain("转交");
  await type("客户说所有报告里都不要出现外包商的名称");
  expect(sent[0].id).toBe(7);                                          // 沿用最近一次对话，不按 Agent 挑
  expect(el.textContent).toContain("要你确认才落地");
  expect(el.querySelector('[aria-label="这次对话要落地的"]').textContent).toContain("定制项");
  await click(byText("确认"));
  expect(decided).toEqual([[7, 5, "confirm"]]);
  expect(el.textContent).toContain("✓ 已落地");
  expect(el.textContent).not.toContain("展开全屏");                       // #1236：全屏对话页下线，只有抽屉
});

test("A63：不在项目里时是公司知识问答，答案附依据原文卡", async () => {
  const asked = [];
  stub.kbAsk = async (q, history) => { asked.push([q, history]); return { answer: "按公司做法回答", references: [{ doc_id: "KB-1", version: 2, title: "夜间值守做法", citation: "" }] }; };
  await render("/my-tasks", null);
  await click(byText("顾问对话"));
  expect(el.textContent).toContain("公司知识问答");
  expect(el.querySelector('[aria-label="顾问对话说明"]').textContent).toContain("回答只作差距分析、符合性初判和整改建议的参考");   // #2009 60-v10
  expect(el.textContent).not.toContain("待我处理（");
  await type("夜间值守怎么安排");
  expect(asked).toEqual([["夜间值守怎么安排", []]]);
  expect(el.textContent).toContain("按公司做法回答");
  expect(el.querySelector('[aria-label="依据原文卡"]').textContent).toContain("KB-1 v2");
  expect(el.querySelector('a[href="/advisor"]')).toBeNull();             // #1236：不再链到全屏公司知识问答
});

test("A63：严格档落地卡不显示原文，填去标识摘要后才能确认", async () => {
  stub.myTasks = async () => ({ kinds: {}, tasks: [] });
  stub.conversations = async () => [{ id: 7 }];
  stub.conversation = async () => ({ id: 7, messages: [], landings: [] });
  const decided = [];
  stub.decideLanding = async (cid, lid, decision, summary) => { decided.push([cid, lid, decision, summary]); return { id: lid, conversation_id: cid, message_id: 98, kind: "objection", kind_name: "客户异议应答", text: summary, status: "landed", needs_summary: false }; };
  await render("/project/BANK-A/deliverables/D4");
  await click(byText("顾问对话"));
  await type("严格档：客户说日志留存够了怎么回应");
  const card = el.querySelector('[aria-label="落地卡"]');
  expect(card.textContent).toContain("对话原文不保存");
  expect(byText("确认").disabled).toBe(true);
  const ta = card.querySelector("textarea");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "【客户】认为留存 6 个月即可");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click(byText("确认"));
  expect(decided).toEqual([[7, 6, "confirm", "【客户】认为留存 6 个月即可"]]);
  expect(el.textContent).toContain("✓ 已落地");
});

test("工作项 1432：搜索或页面“问顾问”把问题文字带进输入框，不自动发送", async () => {
  const asked = [];
  stub.kbAsk = async (q) => { asked.push(q); return { answer: "答", references: [] }; };
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[{ pathname: "/my-tasks", state: { openAdvisor: true, ask: "告警分级怎么定" } }]}><AdvisorDrawer /></MemoryRouter>);
  });
  expect(el.querySelector("textarea").value).toBe("告警分级怎么定");
  expect(asked).toEqual([]);
  const { askAdvisor } = await import("../cockpitDrawer.js");
  await act(async () => { askAdvisor("KB-000001 虚拟告警分级锚定："); });
  expect(el.querySelector("textarea").value).toBe("KB-000001 虚拟告警分级锚定：");
});
