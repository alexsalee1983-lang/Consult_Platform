// 前端组件测试共用样板（A196 / #1440）：挂载、卸载、按文字找元素、接口桩。新测试优先用这里，旧测试改动时顺手迁移。
// 用法：
//   const stub = {};
//   vi.mock("../api.js", async (orig) => (await import("../testUtils.jsx")).apiStub(orig, () => stub));
//   const el = await mount(<Page code="BANK-A" />, { path: "/project/BANK-A" });   afterEach(unmount);
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root = null, el = null;

// 挂载节点；给 path 时外包 MemoryRouter（节点自带路由时不给）。挂载后再冲一轮微任务，让首屏取数落地
export async function mount(node, { path } = {}) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(path ? <MemoryRouter initialEntries={[path]}>{node}</MemoryRouter> : node);
  });
  await act(async () => {});
  return el;
}

export function unmount() {
  if (root) act(() => root.unmount());
  el?.remove();
  root = el = null;
}

export const click = (node) => act(async () => { node.click(); });
export const byText = (c, text, sel = "button") => [...c.querySelectorAll(sel)].find((b) => b.textContent.includes(text));

// api 桩：stub 里填了的接口按填的走，没填的一直挂起（不报错、不落空数据）。传取值函数以免 vi.mock 提升后 stub 尚未初始化
export async function apiStub(orig, getStub) {
  return {
    ...(await orig()),
    api: new Proxy({}, { get: (_, k) => (...a) => (getStub()[k] || (() => new Promise(() => {})))(...a) }),
  };
}
