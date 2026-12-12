// 六期 #922（决定 10、A96、B61）：投料箱可选勾“我觉得可以推荐为黄金样例”，随上传带给后端
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["consultant"] } }),
}));
const { default: KbIntake } = await import("./KbIntake.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={["/kb/intake"]}><KbIntake /></MemoryRouter>);
  });
}

test("勾选推荐为黄金样例后上传带 golden；默认不勾", async () => {
  const kbUpload = vi.fn(() => Promise.resolve({ id: 9, filename: "a.md", status: "received",
    golden_note: "核不到签章页，降为写法参考" }));
  Object.assign(stub, { kbUploads: () => Promise.resolve([]), kbWanted: () => Promise.resolve([]), kbUpload });
  await render();
  const up = el.querySelector('[aria-label="上传资料"]');
  const box = [...up.querySelectorAll('input[type="checkbox"]')].find((i) => i.closest("label")?.textContent.includes("我觉得可以推荐为黄金样例"));
  expect(box).toBeTruthy();
  expect(box.checked).toBe(false);
  await act(async () => { box.click(); });
  const code = up.querySelector('[aria-label="客户代号"]');   // 54-v4 默认平台外项目，要先填代号
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(code, "BANK-A");
    code.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const file = new File(["# 样例"], "a.md", { type: "text/markdown" });
  const input = up.querySelector('input[type="file"]');
  await act(async () => {
    Object.defineProperty(input, "files", { value: [file], configurable: true });
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(kbUpload).toHaveBeenCalled();
  expect(kbUpload.mock.calls[0][1]).toMatchObject({ golden: true, client: "BANK-A" });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(up.textContent).toContain("核不到签章页，降为写法参考");   // #1224 K1：平台核对结论回显在队列里
});

test("工作项1293：“我投的”列表里给黄金样例核对结论一句；没勾的不显示", async () => {
  Object.assign(stub, { kbWanted: () => Promise.resolve([]), kbUploads: () => Promise.resolve([
    { id: 1, filename: "b.md", status: "deid_passed", uploaded_by: "u1", golden_note: "核不到终版标记，降为写法参考" },
    { id: 2, filename: "c.md", status: "deid_passed", uploaded_by: "u1", golden_note: "" },
  ]) });
  await render();
  const notes = el.querySelectorAll('[aria-label="投料列表"] [aria-label="黄金样例核对"]');
  expect(notes.length).toBe(1);
  expect(notes[0].textContent).toBe("黄金样例：核不到终版标记，降为写法参考");
});
