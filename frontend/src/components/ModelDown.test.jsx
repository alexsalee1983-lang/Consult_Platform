// 六期 issue 1764（总成附录 F.3 第 4 条）：模型不可用时 Agent 栏一句话、“让 Agent 起草”类按钮置灰带悬停说明、状态行“起草中”改“等模型恢复”。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { ModelDownBar, AgentButton } = await import("./ModelDown.jsx");
const { default: NodeHeader } = await import("./NodeHeader.jsx");
const { downText, DOWN_TIP, POLL_MS } = await import("../modelStatus.js");
const { who } = await import("../cockpit/nodeState.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { if (root) { act(() => root.unmount()); el.remove(); root = null; } for (const k in stub) delete stub[k]; vi.useRealTimers(); });

const down = (queued = 3) => { stub.modelStatus = vi.fn(() => Promise.resolve({ unavailable: true, queued })); };
const up = () => { stub.modelStatus = vi.fn(() => Promise.resolve({ unavailable: false, queued: 0 })); };

test("文案统一：Agent 暂不可用 · 已排队 N 项 · 恢复后自动继续", () => {
  expect(downText(2)).toBe("Agent 暂不可用 · 已排队 2 项 · 恢复后自动继续");
  expect(downText(undefined)).toBe("Agent 暂不可用 · 已排队 0 项 · 恢复后自动继续");
});

test("模型不可用：Agent 栏显示统一一句话，不显示错误细节", async () => {
  down(3);
  const c = await render(<ModelDownBar />);
  const bar = c.querySelector('[aria-label="Agent 暂不可用"]');
  expect(bar.textContent).toBe("Agent 暂不可用 · 已排队 3 项 · 恢复后自动继续");
  expect(bar.className).toBe("note-amber");
});

test("模型可用或取不到状态：不显示提示条", async () => {
  up();
  let c = await render(<ModelDownBar />);
  expect(c.textContent).toBe("");
  act(() => root.unmount()); el.remove();
  stub.modelStatus = vi.fn(() => Promise.reject(new Error("x")));
  c = await render(<ModelDownBar />);
  expect(c.textContent).toBe("");
});

test("“让 Agent 起草”类按钮：不可用时置灰带悬停说明，可用时照原样", async () => {
  down(1);
  const onClick = vi.fn();
  let c = await render(<AgentButton className="u-btn" onClick={onClick}>让 Agent 起草</AgentButton>);
  let b = c.querySelector("button");
  expect(b.disabled).toBe(true);
  expect(b.title).toBe(DOWN_TIP);
  expect(b.className).toBe("u-btn");
  act(() => root.unmount()); el.remove();
  up();
  c = await render(<AgentButton className="u-btn" disabled={false} title="原说明" onClick={onClick}>让 Agent 起草</AgentButton>);
  b = c.querySelector("button");
  expect(b.disabled).toBe(false);
  expect(b.title).toBe("原说明");
  act(() => b.click());
  expect(onClick).toHaveBeenCalledTimes(1);
});

test("状态行：起草中在模型不可用时改为“等模型恢复”", async () => {
  expect(who({ state: "drafting" })).toBe("Agent 起草中");
  expect(who({ state: "drafting" }, { down: true })).toBe("等模型恢复");
  expect(who({ state: "review", mine: 1 }, { down: true })).toBe("待你处理");
  down(2);
  const c = await render(<NodeHeader code="BANK-A-2026-01" step={{ state: "drafting", stale: [], missing: [] }} />);
  expect(c.querySelector(".nhs").textContent).toBe("等模型恢复");
});

test("多处共用一份状态、只取一次；恢复后提示条自动消失", async () => {
  vi.useFakeTimers();
  down(4);
  const c = await render(<><ModelDownBar /><AgentButton>起草</AgentButton></>);
  expect(stub.modelStatus).toHaveBeenCalledTimes(1);
  expect(c.textContent).toContain("已排队 4 项");
  up();
  await act(async () => { vi.advanceTimersByTime(POLL_MS); });
  expect(stub.modelStatus).toHaveBeenCalledTimes(1);
  expect(c.querySelector('[aria-label="Agent 暂不可用"]')).toBe(null);
  expect(c.querySelector("button").disabled).toBe(false);
});
