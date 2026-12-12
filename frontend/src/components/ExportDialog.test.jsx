// 六期 issue 1231（A5 第四批）：统一导出框——选客户版 / 内部版、选格式，写明导出即自动登记、平台不发邮件。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import ExportDialog from "./ExportDialog.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let host, root;
afterEach(async () => { await act(async () => root.unmount()); host.remove(); });
async function render(el) {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  await act(async () => root.render(el));
  return host.querySelector("dialog");
}
const radio = (d, t) => [...d.querySelectorAll('input[type="radio"]')].find((r) => r.closest("label").textContent.includes(t));
const btn = (d, t) => [...d.querySelectorAll("button")].find((b) => b.textContent === t);

test("默认客户版 + Word；切内部版、PPT 后导出带上选项", async () => {
  const onExport = vi.fn(async () => {});
  const d = await render(<ExportDialog title="差距分析报告" hasPpt onExport={onExport} onClose={() => {}} />);
  expect(d.getAttribute("aria-label")).toBe("导出：差距分析报告");
  expect(radio(d, "客户版").checked).toBe(true);
  expect(radio(d, "Word").checked).toBe(true);
  expect(d.textContent).toContain("导出即自动登记");
  expect(d.textContent).toContain("平台不发邮件");
  await act(async () => { radio(d, "内部版").click(); radio(d, "PPT").click(); });
  expect(d.textContent).toContain("公司内部");
  await act(async () => btn(d, "导出").click());
  expect(onExport).toHaveBeenCalledWith("pptx", "internal");
});

test("没有 PPT 的交付件只给 Word；取消关闭", async () => {
  const onExport = vi.fn();
  const onClose = vi.fn();
  const d = await render(<ExportDialog title="制度包" onExport={onExport} onClose={onClose} />);
  expect(radio(d, "PPT")).toBeUndefined();
  await act(async () => btn(d, "取消").click());
  expect(onClose).toHaveBeenCalled();
  expect(onExport).not.toHaveBeenCalled();
});

test("导出中按钮不可点", async () => {
  const d = await render(<ExportDialog title="差距分析报告" busy onExport={() => {}} onClose={() => {}} />);
  expect(btn(d, "导出中…").disabled).toBe(true);
});
