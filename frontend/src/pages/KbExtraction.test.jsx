// #696：候选做法认可、投毒上报、第二来源确认要有界面入口。接口一律打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const auth = { user: { username: "kexp", roles: ["knowledge_expert"] } };
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => auth }));
const { default: KbExtraction } = await import("./KbExtraction.jsx");
const { default: KbPoison } = await import("./KbPoison.jsx");
const { default: KbFlags } = await import("../components/KbFlags.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  const Tasks = () => <div>我的任务页 {useLocation().state?.notice}</div>;
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><Routes>
    <Route path="/my-tasks" element={<Tasks />} /><Route path="*" element={node} /></Routes></MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));
const type = (input, value) => {
  const proto = input.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value").set.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
};

const Q = (id, candidate) => ({ id, signal: candidate ? "silent_card" : "card_override", signal_name: candidate ? "卡片选择" : "确认卡改选",
  topic: `虚拟主题${id}`, projects: 3, count: 4, question: `问题${id}`, due_at: "2026-12-10T00:00:00Z", candidate });

test("候选做法：点进来的题排最前，一键认可后回我的任务并提示已收 1 张（A156）", async () => {
  stub.extractionQuestions = vi.fn(async () => ({ weekly_cap: 3, questions: [Q(1, ""), Q(2, "候选做法：先补日志源再上行为分析")] }));
  stub.extractionEndorse = vi.fn(async () => ({}));
  const c = await render(<KbExtraction />, "/kb/extraction?q=2");
  expect(c.querySelector("section h2").textContent).toContain("虚拟主题2");
  expect(c.textContent).toContain("先补日志源再上行为分析");
  await act(async () => btn(c, "一键认可").click());
  expect(stub.extractionEndorse).toHaveBeenCalledWith(2);
  expect(c.textContent).toContain("我的任务页 已收 1 张");
});

test("不是从任务卡单题进来的：办完留在本页、从列表消失", async () => {
  stub.extractionQuestions = vi.fn(async () => ({ weekly_cap: 3, questions: [Q(1, ""), Q(2, "候选做法甲")] }));
  stub.extractionEndorse = vi.fn(async () => ({}));
  const c = await render(<KbExtraction />, "/kb/extraction");
  await act(async () => btn(c, "一键认可").click());
  expect(c.textContent).not.toContain("虚拟主题2");
  expect(c.textContent).toContain("#2 已认可");
});

test("萃取题：没有候选做法只能写回答或跳过", async () => {
  stub.extractionQuestions = vi.fn(async () => ({ weekly_cap: 3, questions: [Q(1, "")] }));
  stub.extractionAnswer = vi.fn(async () => ({}));
  const c = await render(<KbExtraction />, "/kb/extraction");
  expect(btn(c, "一键认可")).toBeUndefined();
  expect(btn(c, "交上去").disabled).toBe(true);
  await act(async () => type(c.querySelector("textarea"), "驻场且值班的计入编制"));
  await act(async () => btn(c, "交上去").click());
  expect(stub.extractionAnswer).toHaveBeenCalledWith(1, "驻场且值班的计入编制");
});

test("投毒上报：知识专家只看到报告表，不拉事件列表", async () => {
  stub.kbPoisonList = vi.fn(async () => []);
  stub.kbPoisonReport = vi.fn(async () => ({ id: 9, status_label: "已冻结，待知识管理员核实" }));
  const c = await render(<KbPoison />, "/kb/poison");
  expect(stub.kbPoisonList).not.toHaveBeenCalled();
  const [doc, note] = [c.querySelector("input"), c.querySelector("textarea")];
  await act(async () => { type(doc, "KB-X-1"); type(note, "升级时限与同类规程明显不符"); });
  await act(async () => btn(c, "报告并冻结").click());
  expect(stub.kbPoisonReport).toHaveBeenCalledWith("KB-X-1", "升级时限与同类规程明显不符");
  expect(c.textContent).toContain("事件 #9");
});

test("单一来源：显示降权提示，确认第二来源后提示消失；后端拒绝原样提示", async () => {
  stub.kbCorroborate = vi.fn(async () => ({ version_id: 5, single_source: false }));
  const c = await render(<KbFlags docId="KB-X-1" versionId={5} singleSource canCorroborate />);
  expect(c.textContent).toContain("单一来源");
  expect(c.querySelector("a").getAttribute("href")).toBe("/kb/poison?doc=KB-X-1");
  await act(async () => btn(c, "确认已有第二来源").click());
  expect(stub.kbCorroborate).toHaveBeenCalledWith(5);
  expect(c.textContent).not.toContain("单一来源");
  act(() => root.unmount()); el.remove();
  stub.kbCorroborate = vi.fn(async () => { throw new Error("不能为自己提供的内容确认第二来源"); });
  const d = await render(<KbFlags docId="KB-X-2" versionId={6} singleSource canCorroborate />);
  await act(async () => btn(d, "确认已有第二来源").click());
  expect(d.textContent).toContain("不能为自己提供的内容确认第二来源");
});
