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

// 六期 #1277（54-v4 EXPCHK）：导出前自动检查——红禁用导出，黄须勾选确认，按版本重查
const item = (key, level) => ({ key, name: key === "qualification" ? "资质用语与机密级" : "去标识（客户版）", level, detail: `${key} 说明` });
const fmt = [{ key: "revision", name: "修订说明", detail: "相对 v1 改动第 2 章" }];

test("检查有红项：显示不能导出，导出按钮禁用", async () => {
  const precheck = vi.fn(async () => ({ items: [item("qualification", "block")], format: fmt, blocked: true, warnings: 0 }));
  const d = await render(<ExportDialog title="报告" precheck={precheck} onExport={() => {}} onClose={() => {}} />);
  expect(precheck).toHaveBeenCalledWith("client");
  expect(d.textContent).toContain("导出前自动检查");
  expect(d.textContent).toContain("不能导出");
  expect(d.textContent).toContain("相对 v1 改动第 2 章");
  expect(btn(d, "导出").disabled).toBe(true);
});

test("只有黄项：勾选确认后才能导出；切内部版重新检查", async () => {
  const onExport = vi.fn();
  const precheck = vi.fn(async (ed) => ({ items: [item("deid", ed === "client" ? "warn" : "na")], format: fmt,
    blocked: false, warnings: ed === "client" ? 1 : 0 }));
  const d = await render(<ExportDialog title="报告" precheck={precheck} onExport={onExport} onClose={() => {}} />);
  expect(btn(d, "导出").disabled).toBe(true);
  const box = d.querySelector('input[type="checkbox"]');
  expect(box.closest("label").textContent).toContain("已确认 1 项提示");
  await act(async () => box.click());
  expect(btn(d, "导出").disabled).toBe(false);
  await act(async () => radio(d, "内部版").click());
  expect(precheck).toHaveBeenLastCalledWith("internal");
  expect(d.querySelector('input[type="checkbox"]')).toBeNull();
  await act(async () => btn(d, "导出").click());
  expect(onExport).toHaveBeenCalledWith("docx", "internal");
});

test("检查失败：提示且不能导出", async () => {
  const d = await render(<ExportDialog title="报告" precheck={async () => { throw new Error("x"); }} onExport={() => {}} onClose={() => {}} />);
  expect(d.textContent).toContain("导出前检查没取到");
  expect(btn(d, "导出").disabled).toBe(true);
});
