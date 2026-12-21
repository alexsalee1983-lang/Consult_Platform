// 六期 A219（#1512）：投料箱误投模板——公司模板转模板候选、客户模板拒收，队列里显示结论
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

async function drop(kbUpload, name) {
  const loadList = vi.fn(() => Promise.resolve([]));
  Object.assign(stub, { kbUploads: loadList, kbWanted: () => Promise.resolve([]), kbUpload });
  await render();
  const up = el.querySelector('[aria-label="上传资料"]');
  const sel = up.querySelector("select");
  await act(async () => {
    sel.value = "none";
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  });
  const input = up.querySelector('input[type="file"]');
  await act(async () => {
    Object.defineProperty(input, "files", { value: [new File(["x"], name)], configurable: true });
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return up;
}

test("公司模板格式：显示已转模板候选，不当成投料编号", async () => {
  const kbUpload = vi.fn(() => Promise.resolve({ routed: "template_candidate", template_candidate: 3, label: "v2026.2",
    message: "已转模板候选 v2026.2，待知识管理员审，不进知识条目" }));
  const up = await drop(kbUpload, "报告母版.docx");
  expect(kbUpload).toHaveBeenCalled();
  expect(up.textContent).toContain("已转模板候选 v2026.2");
  expect(up.textContent).not.toContain("编号 #");
  expect(up.textContent).not.toContain("undefined");
});

test("客户提供的模板：显示已拒收", async () => {
  const kbUpload = vi.fn(() => Promise.reject(Object.assign(new Error("HTTP 422"), {
    status: 422, detail: "客户模板已拒收，请到交付设置 › 客户定制（客户模板只用于该客户项目导出，不进公司库）" })));
  const up = await drop(kbUpload, "客户报告模板.docx");
  expect(up.textContent).toContain("客户模板已拒收，请到交付设置 › 客户定制");
});
