// 五期 A65 统一卡片：显示类型与“卡门禁”；有推荐时选别的选项须先写理由再提交，选推荐直接提交。接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: ConfirmCard } = await import("./ConfirmCard.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));
function type(node, value) {
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(node, value);
  node.dispatchEvent(new Event("input", { bubbles: true }));
}

const CARD = { key: "c:7", source: "confirmation", id: 7, type: "定制项确认", kind: "定制项审批", title: "定制项审批 · D5 · 增删章节",
  agent: "", impact: "", options: [{ key: "A", text: "确认" }, { key: "B", text: "不同意" }], recommendation: "A", reason: "",
  override_reason: true, gate: true, owner: "manager", status: "open", deliverable: "D5", section: null };

test("统一卡片：类型、卡门禁、关联交付件都显示", async () => {
  const c = await render(<ConfirmCard c={CARD} />);
  expect(c.textContent).toContain("定制项确认");
  expect(c.textContent).toContain("卡门禁");
  expect(c.textContent).toContain("D5");
});

test("推翻推荐须写理由；选推荐直接提交", async () => {
  stub.resolve = vi.fn(async () => ({}));
  const done = vi.fn();
  const c = await render(<ConfirmCard c={CARD} onDone={done} />);
  await act(async () => btn(c, "选 B").click());
  expect(stub.resolve).not.toHaveBeenCalled();
  const box = c.querySelector('textarea[aria-label="推翻推荐的理由"]');
  expect(btn(c, "选 B 并提交理由").disabled).toBe(true);
  await act(async () => type(box, "客户书面要求保留原章节"));
  await act(async () => btn(c, "选 B 并提交理由").click());
  expect(stub.resolve).toHaveBeenCalledWith(7, { choice: "B", resolution: "客户书面要求保留原章节" });
  await act(async () => btn(c, "采纳 A").click());
  expect(stub.resolve).toHaveBeenLastCalledWith(7, { choice: "A", resolution: "" });
});

test("六期 F1：owner=manager 的卡对非项目经理只读，不出选项按钮", async () => {
  const c = await render(<ConfirmCard c={{ ...CARD, allowed_actions: [], blocked_reason: "定制项审批只有本项目项目经理能处理" }} />);
  expect(btn(c, "采纳")).toBeUndefined();
  expect(btn(c, "我来改写")).toBeUndefined();
  expect(c.textContent).toContain("项目经理");
});
