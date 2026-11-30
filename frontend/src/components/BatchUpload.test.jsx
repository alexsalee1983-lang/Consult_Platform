// 五期 A23 批量上传：多选逐个传、显示进度、失败中文原因、可重试的一键重试、机密级拦截不回显片段。只用虚拟文件。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import BatchUpload from "./BatchUpload.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); });

const file = (name, size = 10) => new File(["x".repeat(size)], name);
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));
async function pick(c, files) {
  const input = c.querySelector('input[type="file"]');
  expect(input.multiple).toBe(true);
  Object.defineProperty(input, "files", { value: files, configurable: true });
  await act(async () => input.dispatchEvent(new Event("change", { bubbles: true })));
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const err = (status, detail) => Object.assign(new Error(typeof detail === "string" ? detail : `HTTP ${status}`), { status, detail });

test("多选逐个上传，进度可见，成功的调 onDone", async () => {
  const pending = [];
  const send = vi.fn((f, onProgress) => new Promise((resolve) => pending.push({ f, onProgress, resolve })));
  const onDone = vi.fn();
  const c = await render(<BatchUpload accept=".docx,.pdf" send={send} onDone={onDone} doneText={(r) => `编号 ${r.code}`} />);
  await pick(c, [file("BANK-A 制度.docx"), file("BANK-A 拓扑说明.pdf")]);
  expect(send).toHaveBeenCalledTimes(1);           // 一次只传一个
  await act(async () => pending[0].onProgress(0.4));
  expect(c.textContent).toContain("上传中 40%");
  expect(c.textContent).toContain("等待");
  await act(async () => pending[0].resolve({ code: "D-001" }));
  await flush();
  expect(send).toHaveBeenCalledTimes(2);
  await act(async () => pending[1].resolve({ code: "D-002" }));
  await flush();
  expect(onDone).toHaveBeenCalledTimes(2);
  expect(c.textContent).toContain("已收到 2");
  expect(c.textContent).toContain("编号 D-002");
});

test("网络失败中文原因并可重试；重复上传不给重试", async () => {
  let n = 0;
  const send = vi.fn(async (f) => {
    if (f.name.startsWith("dup")) throw err(409, "这份资料已经上传过（证据编号 D-003）");
    if (n++ === 0) throw err(0, "网络中断，文件没有传完");
    return { code: "D-004" };
  });
  const c = await render(<BatchUpload accept=".docx" send={send} />);
  await pick(c, [file("a.docx"), file("dup.docx")]);
  await flush(); await flush();
  expect(c.textContent).toContain("网络中断");
  expect(c.textContent).toContain("已经上传过");
  expect(c.querySelectorAll("li button").length).toBe(1);   // 只有网络失败那条有重试
  await act(async () => btn(c, "重试").click());
  await flush();
  expect(send).toHaveBeenCalledTimes(3);
  expect(c.textContent).toContain("已收到 1");
});

test("机密级拦截只列类别和操作提示，不回显片段", async () => {
  const send = vi.fn(async () => { throw err(422, { blocked: true, summary: "发现机密级内容：口令", findings: [{ kind: "password", label: "口令", excerpt: "Secr****" }] }); });
  const c = await render(<BatchUpload accept=".docx" send={send} />);
  await pick(c, [file("a.docx")]);
  await flush();
  expect(c.textContent).toContain("机密级检测拦截：口令");
  expect(c.textContent).toContain("另存后重新上传");
  expect(c.textContent).not.toContain("Secr");
  expect(btn(c, "重试")).toBeUndefined();
});

test("格式不支持、超过大小的不发请求", async () => {
  const send = vi.fn(async () => ({}));
  const c = await render(<BatchUpload accept=".docx" maxBytes={100} send={send} />);
  await pick(c, [file("a.exe"), file("b.docx", 200)]);
  await flush();
  expect(send).not.toHaveBeenCalled();
  expect(c.textContent).toContain("不支持这种文件格式");
  expect(c.textContent).toContain("失败 2");
});
