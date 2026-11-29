// 四期 A43：PPT 传回（接口打桩，只用虚拟客户）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
const replies = [];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    exportPpt: async () => ({}),
    componentReturn: async (code, dcode, file, decisions) => { calls.push({ code, dcode, decisions }); return replies.shift(); },
  },
}));
const { default: PptReturn } = await import("./PptReturn.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { act(() => root.unmount()); el.remove(); calls.length = 0; });
const byText = (t) => [...el.querySelectorAll("button")].find((b) => b.textContent.includes(t));

test("传回后先列改动，事实要选处理方式，选完再保存", async () => {
  const items = [
    { id: "c1", no: 2, seq: 1, category: "措辞", kind: "", old: "交接班为纸质", new: "交接班仍为纸质", hint: "", options: [] },
    { id: "c2", no: 2, seq: 1, category: "事实", kind: "", old: "6 人", new: "8 人", hint: "", options: ["sync", "here", "skip"] },
  ];
  replies.push({ items, needs_decision: true, changed: [], project_wide: [], marked: 0, review_note: "" });
  replies.push({ items, needs_decision: false, changed: [{ seq: 1, version: 3 }], project_wide: [], marked: 0, review_note: "" });
  const changed = vi.fn();
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<PptReturn code="BANK-A" dcode="D4" onChanged={changed} />); });
  const input = el.querySelector('input[type="file"]');
  const file = new File(["x"], "回传.pptx");
  Object.defineProperty(input, "files", { value: [file] });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(calls[0].decisions).toEqual({});
  expect(el.textContent).toContain("事实");
  expect(byText("按所选处理并保存").disabled).toBe(true);
  await act(async () => { byText("只改这一处").click(); });
  await act(async () => { byText("按所选处理并保存").click(); });
  expect(calls[1].decisions).toEqual({ c2: "here" });
  expect(el.textContent).toContain("第 1 章 v3");
  expect(changed).toHaveBeenCalled();
});
