// #923：萃取页并入“我的任务”补经验抽屉。接口一律打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: ExtractionDrawer } = await import("./ExtractionDrawer.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));
const type = (input, value) => {
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
};
const Q = (id, candidate) => ({ id, signal: candidate ? "silent_card" : "card_override", signal_name: candidate ? "卡片选择" : "确认卡改选",
  topic: `虚拟主题${id}`, projects: 3, count: 4, question: `问题${id}`, due_at: "2026-12-10T00:00:00Z", candidate });

test("候选做法：只显示点开的那道题，一键认可后关抽屉并刷新任务", async () => {
  stub.extractionQuestions = vi.fn(async () => ({ weekly_cap: 3, questions: [Q(1, ""), Q(2, "候选做法：先补日志源再上行为分析")] }));
  stub.extractionEndorse = vi.fn(async () => ({}));
  const onClose = vi.fn(), onDone = vi.fn();
  const c = await render(<ExtractionDrawer id={2} onClose={onClose} onDone={onDone} />);
  expect(c.textContent).toContain("虚拟主题2");
  expect(c.textContent).not.toContain("虚拟主题1");
  expect(c.textContent).toContain("先补日志源再上行为分析");
  await act(async () => btn(c, "一键认可").click());
  expect(stub.extractionEndorse).toHaveBeenCalledWith(2);
  expect(onClose).toHaveBeenCalled();
  expect(onDone).toHaveBeenCalled();
});

test("萃取题：没有候选做法只能写回答或跳过", async () => {
  stub.extractionQuestions = vi.fn(async () => ({ weekly_cap: 3, questions: [Q(1, "")] }));
  stub.extractionAnswer = vi.fn(async () => ({}));
  const c = await render(<ExtractionDrawer id={1} onClose={() => {}} onDone={() => {}} />);
  expect(btn(c, "一键认可")).toBeUndefined();
  expect(btn(c, "交上去").disabled).toBe(true);
  await act(async () => type(c.querySelector("textarea"), "驻场且值班的计入编制"));
  await act(async () => btn(c, "交上去").click());
  expect(stub.extractionAnswer).toHaveBeenCalledWith(1, "驻场且值班的计入编制");
});

test("题已处理或不是派给本人：提示，不给按钮；后端拒绝原样提示", async () => {
  stub.extractionQuestions = vi.fn(async () => ({ weekly_cap: 3, questions: [Q(1, "")] }));
  const c = await render(<ExtractionDrawer id={9} onClose={() => {}} onDone={() => {}} />);
  expect(c.textContent).toContain("这道题已处理或不是派给你的");
  expect(btn(c, "跳过")).toBeUndefined();
  act(() => root.unmount()); el.remove();
  stub.extractionQuestions = vi.fn(async () => ({ weekly_cap: 3, questions: [Q(1, "")] }));
  stub.extractionSkip = vi.fn(async () => { throw new Error("这道题已超时"); });
  const d = await render(<ExtractionDrawer id={1} onClose={() => {}} onDone={() => {}} />);
  await act(async () => btn(d, "跳过").click());
  expect(d.textContent).toContain("这道题已超时");
});
