// 六期 A126：交付件预览与 PPT 汇报当前页（投屏）放进浅色纸面容器 .paper；编辑区和其他页面不变。只用虚拟客户 BANK-A。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: DocBody } = await import("./DocBody.jsx");
const { SlideEditor } = await import("./ComponentEdit.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, host;
afterEach(() => { act(() => root?.unmount()); host?.remove(); });
async function render(el) {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  await act(async () => { root.render(el); });
  await act(async () => {});
}

test("交付件预览用纸面容器", async () => {
  await render(<DocBody body={"## 差距分析\nBANK-A 的访问控制存在差距。"} refs={false} paper />);
  const doc = host.querySelector(".doc");
  expect(doc.classList.contains("paper")).toBe(true);
});

test("默认（审阅、侧栏引用等）不用纸面，保持暗色", async () => {
  await render(<DocBody body="正文" />);
  expect(host.querySelector(".doc").classList.contains("paper")).toBe(false);
});

test("PPT 汇报当前页是投屏纸面", async () => {
  stub.slidePages = async () => ({ pages: [{ no: 1, title: "中期汇报", status: "", elements: [{ kind: "title", index: 0, text: "BANK-A 差距分析中期汇报" }] }] });
  await render(<SlideEditor code="BANK-A-2026" dcode="D5" editable={false} />);
  const page = host.querySelector('[aria-label="当前页"]');
  expect(page.classList.contains("paper")).toBe(true);
  expect(page.classList.contains("slide")).toBe(true);
  expect(page.getAttribute("style") || "").not.toMatch(/background/);
});
