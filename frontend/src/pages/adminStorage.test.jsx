// #1152 D39（54-v4 第 4 条 平台管理）：模板文件存储与备份（只读，不经手模板；#1236 并入运行状况页）；运行状况“自检”“重试失败任务”按钮。只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));

const { default: StorageBackup } = await import("./AdminStorage.jsx");
const { default: AdminStatus } = await import("./AdminStatus.jsx");
const { ADMIN_TABS } = await import("../systemTabs.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { if (root) { act(() => root.unmount()); el.remove(); root = null; } for (const k in stub) delete stub[k]; });

const OK_BACKUP = { last_success: "2027-01-08T18:00:00+00:00", overdue: false, keep_days: 30, stale_hours: 26 };

test("工作项 1236：模板文件与备份不再单独成页签，并入运行状况页", async () => {
  expect(ADMIN_TABS.find((x) => x.to === "/admin/storage")).toBeUndefined();
  stub.health = async () => ({ status: "ok", checks: { database: "ok" } });
  stub.adminStorage = async () => ({ backup: OK_BACKUP, templates: { storage: false, files: [] } });
  const c = await render(<AdminStatus />);
  expect(c.querySelector('[aria-label="备份"]').textContent).toContain("正常");
  expect(c.querySelector('[aria-label="模板文件"]')).toBeTruthy();
});

test("模板文件页：列出存储里的母版文件和备份情况，没有上传、审批按钮", async () => {
  stub.adminStorage = async () => ({ backup: OK_BACKUP, templates: { storage: true, files: [
    { id: 2, label: "v2027.2", kind: "word", status_name: "待业务负责人审批", size: 20480, sha: "ab12cd34ef56ab78", uploaded_at: "2027-01-07T02:00:00+00:00", stored: true },
    { id: 1, label: "v2027.1", kind: "word", status_name: "生效中", size: 18000, sha: "0011223344556677", uploaded_at: "2027-01-02T02:00:00+00:00", stored: false },
  ] } });
  const c = await render(<StorageBackup />);
  const b = c.querySelector('[aria-label="备份"]').textContent;
  expect(b).toContain("正常");
  expect(b).toContain("保留 30 天");
  const t = c.querySelector('[aria-label="模板文件"]').textContent;
  expect(t).toContain("v2027.2");
  expect(t).toContain("20 KB");
  expect(t).toContain("ab12cd34ef56ab78");
  expect(t).toContain("存储里缺文件");
  expect(c.textContent).not.toMatch(/上传新版本|批准|退回/);
});

test("模板文件页：备份超时标出并给排查提示；对象存储未启用", async () => {
  stub.adminStorage = async () => ({ backup: { ...OK_BACKUP, last_success: null, overdue: true }, templates: { storage: false, files: [] } });
  const c = await render(<StorageBackup />);
  const b = c.querySelector('[aria-label="备份"]').textContent;
  expect(b).toContain("超时");
  expect(b).toContain("还没有成功备份过");
  expect(c.textContent).toContain("对象存储未启用");
});

test("运行状况：自检按钮排任务；失败任务逐条可重试", async () => {
  let failed = [{ id: 7, kind: "kb.parse", status: "failed", attempts: 3, max_attempts: 3, last_error: "超时", created_at: "2027-01-08T01:00:00+00:00" }];
  stub.health = async () => ({ status: "ok", checks: { database: "ok" } });
  stub.adminModels = async () => ({ queue: { waiting: 0, oldest_seconds: 0, alert: 20, alert_seconds: 120 } });
  stub.adminJobs = async () => ({ summary: { "kb.parse": { failed: failed.length } }, recent: failed });
  stub.adminSelfcheck = vi.fn(async () => ({ job_id: 9 }));
  stub.adminRetryJob = vi.fn(async () => { failed = []; return { id: 7, status: "queued" }; });
  const c = await render(<AdminStatus />);
  const btn = (txt) => [...c.querySelectorAll("button")].find((x) => x.textContent === txt);
  await act(async () => { btn("自检").click(); });
  expect(stub.adminSelfcheck).toHaveBeenCalled();
  expect(c.textContent).toContain("已排自检任务 #9");
  const f = c.querySelector('[aria-label="失败任务"]').textContent;
  expect(f).toContain("kb.parse");
  expect(f).toContain("超时");
  await act(async () => { btn("重试").click(); });
  expect(stub.adminRetryJob).toHaveBeenCalledWith(7);
  expect(c.textContent).toContain("已重新排队 #7");
  expect(c.querySelector('[aria-label="失败任务"]')).toBeNull();
});
