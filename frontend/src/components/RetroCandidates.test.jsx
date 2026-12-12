// 四期 A38 结项复盘 ④ 沉淀候选（issue 1339：原 Retro.jsx 改名 RetroCandidates，心得改三问）：预览后才出“提交”，取消勾选的不提交，改过的内容照改后提交；
// 无可沉淀须写理由；未同意经验积累只能选无可沉淀；非项目经理只看状态。接口一律打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: Retro } = await import("./RetroCandidates.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const OPEN = { state: "", reason: "", upload_id: null, previewed: false, can_submit: true };
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));
function type(node, value) {
  const proto = node.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value").set.call(node, value);
  node.dispatchEvent(new Event("input", { bubbles: true }));
}

test("两步提交：预览后才可提交，取消勾选的不交，改过的照改后交", async () => {
  stub.retroPreview = vi.fn(async () => ({ items: [
    { id: "D4-1-pitfall", kind_name: "候选常见坑", title: "候选常见坑：《【客户】现状》", text: "- 初稿：a" },
    { id: "D4-1-review_item", kind_name: "候选评审项", title: "候选评审项：《【客户】现状》", text: "- 签署稿：b" }] }));
  stub.retroSubmit = vi.fn(async () => ({ retro: { ...OPEN, state: "submitted" } }));
  const done = vi.fn();
  const c = await render(<Retro code="BANK-A" retro={OPEN} isManager onDone={done} />);
  expect(btn(c, "提交")).toBeUndefined();
  await act(async () => btn(c, "预览去标识结果").click());
  const boxes = c.querySelectorAll('input[type="checkbox"]');
  expect(boxes.length).toBe(2);
  await act(async () => boxes[1].click());
  await act(async () => type(c.querySelector('textarea[aria-label="候选内容"]'), "- 初稿：a\n补充：夜班值守"));
  expect(btn(c, "提交").textContent).toContain("1 条");
  await act(async () => btn(c, "提交").click());
  expect(stub.retroSubmit).toHaveBeenCalledWith("BANK-A",
    [{ title: "候选常见坑：《【客户】现状》", text: "- 初稿：a\n补充：夜班值守" }]);
  expect(done).toHaveBeenCalled();
});

test("本项目无可沉淀须写理由；未同意经验积累时不给预览", async () => {
  stub.retroSkip = vi.fn(async () => ({}));
  const c = await render(<Retro code="BANK-A" retro={{ ...OPEN, can_submit: false }} isManager onDone={() => {}} />);
  expect(c.textContent).toContain("只能选“本项目无可沉淀”");
  expect(btn(c, "预览去标识结果")).toBeUndefined();
  await act(async () => btn(c, "本项目无可沉淀").click());
  expect(btn(c, "确认无可沉淀").disabled).toBe(true);
  await act(async () => type(c.querySelector("input.inp"), "小额复测，无新做法"));
  await act(async () => btn(c, "确认无可沉淀").click());
  expect(stub.retroSkip).toHaveBeenCalledWith("BANK-A", "小额复测，无新做法");
});

test("非项目经理只看状态，不出按钮", async () => {
  const c = await render(<Retro code="BANK-A" retro={{ ...OPEN, state: "skipped", reason: "无新做法" }} isManager={false} />);
  expect(c.textContent).toContain("本项目无可沉淀");
  expect(c.textContent).toContain("理由：无新做法");
  expect(c.querySelectorAll("button").length).toBe(0);
});

test("issue 1339 只填了三问也能提交（三问由后端拼进投料），没三问且没勾候选不能提交", async () => {
  stub.retroPreview = vi.fn(async () => ({ items: [] }));
  stub.retroSubmit = vi.fn(async () => ({}));
  const c = await render(<Retro code="BANK-A" retro={OPEN} hasAnswers={false} isManager onDone={() => {}} />);
  await act(async () => btn(c, "预览去标识结果").click());
  expect(btn(c, "提交").disabled).toBe(true);
  expect(c.textContent).not.toContain("心得");
  act(() => root.render(<Retro code="BANK-A" retro={OPEN} hasAnswers isManager onDone={() => {}} />));
  expect(btn(c, "提交").textContent).toContain("+ 三问");
  await act(async () => btn(c, "提交").click());
  expect(stub.retroSubmit).toHaveBeenCalledWith("BANK-A", []);
});
