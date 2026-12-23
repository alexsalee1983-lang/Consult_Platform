// 六期 A150（#965 LD5）：部门负责人确认先行启动是担责操作——点了先弹确认，说明商务风险；取消不发请求，确认才生效。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

vi.mock("../api.js", () => ({
  api: {
    portfolio: vi.fn(() => Promise.resolve([])),
    earlyStarts: vi.fn(() => Promise.resolve([{ code: "BANK-A-2026", service: "等保差距分析", manager: "pm1", days: 3, approved: false }])),
    kbTradeoffs: vi.fn(() => Promise.resolve([])),   // #1128
    approveEarlyStart: vi.fn(() => Promise.resolve({})),
  },
  DELETION_STATUS: {}, DELIV_STATUS: {}, RETENTION: { active: {} }, TIER: { standard: {} },
}));
import { api } from "../api.js";
import { EarlyStarts } from "../components/ApproveCards.jsx";   // issue 2071：从项目总览迁到我的任务抽屉

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let host, root;
const dlg = () => document.querySelector("dialog.confirm-dlg");
const btnIn = (el, t) => [...el.querySelectorAll("button")].find((b) => b.textContent.startsWith(t));
beforeEach(async () => {
  api.approveEarlyStart.mockClear();
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
  await act(async () => root.render(<MemoryRouter><EarlyStarts only="BANK-A-2026" /></MemoryRouter>));
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); await act(async () => {}); });

test("确认先行启动先弹确认，写明项目与商务风险，取消不发请求", async () => {
  await act(async () => btnIn(host, "确认先行启动").click());
  expect(dlg().textContent).toContain("BANK-A-2026");
  expect(dlg().textContent).toContain("商务风险");
  await act(async () => btnIn(dlg(), "取消").click());
  await act(async () => {});
  expect(api.approveEarlyStart).not.toHaveBeenCalled();
});

test("确认后才调用确认接口", async () => {
  await act(async () => btnIn(host, "确认先行启动").click());
  await act(async () => btnIn(dlg(), "确认先行启动").click());
  await act(async () => {});
  expect(api.approveEarlyStart).toHaveBeenCalledWith("BANK-A-2026");
});
