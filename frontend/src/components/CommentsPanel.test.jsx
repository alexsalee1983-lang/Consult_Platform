// 五期 A22：评审意见挂原文侧栏（接口打桩，只用虚拟客户）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
const items = [
  { key: "R1-0", source: "review", source_name: "异构评审", seq: 1, para: 1, para_excerpt: "夜间值班的事件升级路径", text: "升级路径没写时限", severity: "重要", by: "model-b", status: "open", reason: "" },
  { key: "S2", source: "expert", source_name: "专家驳回", seq: 1, para: null, para_excerpt: "", text: "本章太笼统", severity: "", by: "expert1", status: "open", reason: "" },
  { key: "C3", source: "client", source_name: "客户批注", seq: null, para: null, para_excerpt: "", text: "整体语气平和些", severity: "", by: "客户", status: "open", reason: "" },
  { key: "C4", source: "client", source_name: "客户批注", seq: 2, para: 0, para_excerpt: "差距", text: "第 2 章的意见", severity: "", by: "客户", status: "open", reason: "" },
];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    comments: async () => ({ items, open: 4 }),
    disposeComment: async (code, dcode, key, decision, reason) => {
      calls.push({ key, decision, reason });
      return { ...items.find((x) => x.key === key), status: { adopt: "adopted", decline: "declined", partial: "partial" }[decision], reason };
    },
  },
}));
const { default: CommentsPanel } = await import("./CommentsPanel.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { act(() => root.unmount()); el.remove(); calls.length = 0; });
const byText = (t) => [...el.querySelectorAll("button")].find((b) => b.textContent.includes(t));

test("按段分组显示本章和全文意见，不采纳要写理由", async () => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<CommentsPanel code="BANK-A" dcode="D4" seq={1} />); });
  expect(el.textContent).toContain("第 2 段：夜间值班的事件升级路径");
  expect(el.textContent).toContain("本章（未定位到段）");
  expect(el.textContent).toContain("全文");
  expect(el.textContent).not.toContain("第 2 章的意见");
  expect(el.textContent).toContain("本章待处理 3 条");
  await act(async () => { byText("采纳").click(); });
  expect(calls[0]).toEqual({ key: "R1-0", decision: "adopt", reason: "" });
  expect(el.textContent).toContain("已采纳");
  await act(async () => { byText("不采纳").click(); });
  expect(byText("确认不采纳").disabled).toBe(true);
  const input = el.querySelector("input");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, "附录已统一");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { byText("确认不采纳").click(); });
  expect(calls[1]).toEqual({ key: "S2", decision: "decline", reason: "附录已统一" });
  expect(el.textContent).toContain("理由：附录已统一");
});

const typeIn = async (input, v) => act(async () => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, v);
  input.dispatchEvent(new Event("input", { bubbles: true }));
});

test("issue 1231 批注合并：只列客户批注、按章挂卡，部分采纳要写采纳哪部分", async () => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<CommentsPanel code="BANK-A" dcode="D4" source="client" />); });
  expect(el.querySelector('[aria-label="批注合并"]')).not.toBeNull();
  expect(el.textContent).not.toContain("升级路径没写时限");
  expect(el.textContent).toContain("客户批注待处理 2 条");
  const labels = [...el.querySelectorAll(".cap")].map((x) => x.textContent);
  expect(labels).toEqual(["第 2 章", "全文"]);
  await act(async () => { byText("部分采纳").click(); });
  expect(byText("确认部分采纳").disabled).toBe(true);
  await typeIn(el.querySelector("input"), "只改第一句");
  await act(async () => { byText("确认部分采纳").click(); });
  expect(calls[0]).toEqual({ key: "C4", decision: "partial", reason: "只改第一句" });
  expect(el.textContent).toContain("部分采纳");
  expect(el.textContent).toContain("采纳范围：只改第一句");
});

test("评审意见没有部分采纳按钮", async () => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<CommentsPanel code="BANK-A" dcode="D4" seq={1} />); });
  const btns = (k) => [...el.querySelector(`[aria-label="意见 ${k}"]`).querySelectorAll("button")].map((b) => b.textContent);
  expect(btns("R1-0")).toEqual(["采纳", "不采纳"]);
  expect(btns("C3")).toEqual(["采纳", "部分采纳", "不采纳"]);
});
