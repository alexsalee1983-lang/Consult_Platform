// #696：投毒上报、第二来源确认要有界面入口。接口一律打桩，只用虚拟数据。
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
