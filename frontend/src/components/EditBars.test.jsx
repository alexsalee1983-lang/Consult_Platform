// issue 1731（总成 v3.5 附录 F.4）：通用 10 秒撤销条（计时、撤销、到期提交、被顶替先提交）与 409 保存冲突条（api 统一广播，不覆盖对方）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { ConflictBar, UndoBar } from "./EditBars.jsx";
import { conflictOf, offerUndo, UNDO_MS } from "../undo.js";
import { api, ApiError, request } from "../api.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
function mount(node) {
  el = document.body.appendChild(document.createElement("div"));
  act(() => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = null; vi.useRealTimers(); vi.unstubAllGlobals(); });
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent === t);

test("撤销条：10 秒倒计时，到期提交 commit、不调 undo，条消失", async () => {
  vi.useFakeTimers();
  const c = mount(<UndoBar />);
  const undo = vi.fn(), commit = vi.fn();
  act(() => offerUndo({ text: "已删除关键人 张某", undo, commit }));
  expect(UNDO_MS).toBe(10000);
  expect(c.textContent).toContain("已删除关键人 张某");
  expect(c.textContent).toContain("10 秒内可撤销");
  act(() => { vi.advanceTimersByTime(3000); });
  expect(c.textContent).toContain("7 秒内可撤销");
  expect(commit).not.toHaveBeenCalled();
  await act(async () => { vi.advanceTimersByTime(7000); await Promise.resolve(); });
  expect(commit).toHaveBeenCalledTimes(1);
  expect(undo).not.toHaveBeenCalled();
  expect(c.querySelector(".undo-bar")).toBeNull();
});

test("撤销条：10 秒内点撤销 → 调 undo，到期也不再 commit", async () => {
  vi.useFakeTimers();
  const c = mount(<UndoBar />);
  const undo = vi.fn(), commit = vi.fn();
  act(() => offerUndo({ text: "E-09 已标为不入库", undo, commit }));
  await act(async () => { btn(c, "撤销").click(); });
  expect(undo).toHaveBeenCalledTimes(1);
  expect(c.querySelector(".undo-bar")).toBeNull();
  await act(async () => { vi.advanceTimersByTime(UNDO_MS + 1000); await Promise.resolve(); });
  expect(commit).not.toHaveBeenCalled();
});

test("撤销条：新的一条顶替旧的，旧的立即提交；撤销失败给出提示", async () => {
  vi.useFakeTimers();
  const c = mount(<UndoBar />);
  const first = vi.fn();
  act(() => offerUndo({ text: "第一条", commit: first }));
  await act(async () => { offerUndo({ text: "第二条", undo: () => Promise.reject(new Error("网络不通")) }); await Promise.resolve(); });
  expect(first).toHaveBeenCalledTimes(1);
  expect(c.textContent).toContain("第二条");
  await act(async () => { btn(c, "撤销").click(); await Promise.resolve(); });
  expect(c.querySelector('[role="alert"]').textContent).toContain("网络不通");
});

test("conflictOf：只认修改类请求的 409 冲突（detail.conflict 或带 If-Match），门禁类 409 不算", () => {
  expect(conflictOf("PUT", {}, 409, { conflict: true, current_rev: 3, base_rev: 2, summary: "大纲已被他人更新" }))
    .toMatchObject({ summary: "大纲已被他人更新", current: 3, base: 2 });
  expect(conflictOf("PUT", { "If-Match": "4" }, 409, "已被他人修改")).toMatchObject({ summary: "已被他人修改" });
  expect(conflictOf("POST", {}, 409, { gate: "G1", reasons: ["未签"] })).toBeNull();
  expect(conflictOf("PUT", {}, 422, { conflict: true })).toBeNull();
  expect(conflictOf("GET", { "If-Match": "1" }, 409, {})).toBeNull();
});

test("api 保存 409：抛 ApiError 不重试，并弹冲突条（重新载入 / 查看对方改动）", async () => {
  const fetchMock = vi.fn(async () => ({
    ok: false, status: 409, headers: { get: () => null },
    json: async () => ({ detail: { conflict: true, current_rev: 5, base_rev: 4, summary: "交付件已被他人更新（第 5 次修改，你基于第 4 次）" } }),
  }));
  vi.stubGlobal("fetch", fetchMock);
  const reload = vi.fn();
  const c = mount(<ConflictBar reload={reload} />);
  let err;
  await act(async () => { try { await api.putOutline("BANK-A", "D2", ["一、概述"], 4); } catch (e) { err = e; } });
  expect(err).toBeInstanceOf(ApiError);
  expect(err.status).toBe(409);
  expect(fetchMock).toHaveBeenCalledTimes(1);   // 不覆盖对方：不自动重放
  const bar = c.querySelector('[aria-label="保存冲突"]');
  expect(bar.textContent).toContain("别人刚改了这条");
  expect(bar.textContent).toContain("第 5 次修改");
  act(() => btn(c, "查看对方改动").click());
  expect(c.querySelector('[aria-label="对方改动"]').textContent).toContain("你基于第 4 次");
  expect(c.querySelector('[aria-label="对方改动"]').textContent).toContain("没有覆盖对方");
  act(() => btn(c, "重新载入").click());
  expect(reload).toHaveBeenCalledTimes(1);
  act(() => btn(c, "关闭").click());
  expect(c.querySelector('[aria-label="保存冲突"]')).toBeNull();
});

test("api 非冲突 409（门禁不过）不弹冲突条", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => ({
    ok: false, status: 409, headers: { get: () => null }, json: async () => ({ detail: { gate: "G1", reasons: ["还有一份未签"] } }),
  })));
  const c = mount(<ConflictBar />);
  await act(async () => { await request("/api/x", { method: "POST" }).catch(() => {}); });
  expect(c.querySelector('[aria-label="保存冲突"]')).toBeNull();
});
