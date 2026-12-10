// #1090 C11：Word 回传后离线删引用提示（只用虚拟数据）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import { KeptRefs } from "./Deliverable.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
function show(node) {
  el = document.createElement("div");
  document.body.appendChild(el);
  act(() => { root = createRoot(el); root.render(node); });
}
afterEach(() => { act(() => root.unmount()); el.remove(); });

describe("C11 离线删引用", () => {
  it("没有删引用不出提示", () => {
    show(<KeptRefs kept={{}} />);
    expect(el.textContent).toBe("");
  });
  it("按章列出保留的引用", () => {
    show(<KeptRefs kept={{ 3: ["[D-03]", "[F-01]"] }} />);
    expect(el.querySelector('[role="status"]').textContent).toContain("第 3 章 [D-03] [F-01]");
    expect(el.textContent).toContain("转成批注");
  });
});
