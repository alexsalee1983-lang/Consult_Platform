// issue 1880（总成附录 C 动作表、F.10 AC-docs-07）：交付件总表“补签”。接口打桩，只用虚拟客户（BANK-A）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { DocsTable } = await import("./DocsBoard.jsx");
const { SIGN_PLEDGE } = await import("../delivModes.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; document.querySelectorAll("dialog").forEach((d) => d.remove()); });

const D = (code, status, stale, acts) => ({ code, title: code, status, revision: 2, stale, allowed_actions: acts });
async function render(deliverables, onChanged = () => {}) {
  stub.clientAcks = async () => ({ applies: false });
  stub.clientFiles = async () => ({ kinds: [], exports: [] });
  stub.researchWeekly = async () => ({ on: false });
  const p = { code: "BANK-A", deliverables };
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><DocsTable p={p} out={null} onChanged={onChanged} /></MemoryRouter>); });
  await tick();
  return el;
}
const rowOf = (c, i) => c.querySelectorAll('table[aria-label="交付件总表"] tbody tr')[i];
const btn = (tr) => [...tr.querySelectorAll("button")].find((b) => b.textContent === "补签");

test("AC-docs-07 已签且需更新：签署人在交付件总表该行见“补签”；非签署人、未签、无需更新的行不出按钮", async () => {
  const c = await render([D("D1", "signed", true, ["resign"]), D("D2", "signed", true, []), D("D3", "drafting", true, []),
    D("D4", "signed", false, []), D("D5", "signed", true, undefined)]);
  expect(btn(rowOf(c, 0))).toBeTruthy();
  expect(rowOf(c, 0).textContent).toContain("需更新");
  // issue 2479：对象没带 allowed_actions（后端漏发）时补签不放行
  for (const i of [1, 2, 3, 4]) expect(btn(rowOf(c, i))).toBeUndefined();
});

test("AC-docs-07 点“补签”打开签署弹框，写说明确认后调补签接口并刷新", async () => {
  const calls = [];
  stub.signoffAction = async (...a) => { calls.push(a); return {}; };
  const changed = vi.fn();
  const c = await render([D("D1", "signed", true, ["resign"])], changed);
  await act(async () => { btn(rowOf(c, 0)).click(); });
  const dlg = document.querySelector("dialog");
  expect(dlg.getAttribute("aria-label")).toContain("补签");
  // issue 2479：补签走签署弹框，带签署责任声明
  expect(dlg.textContent).toContain(SIGN_PLEDGE);
  const ta = dlg.querySelector("textarea");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "范围变更不影响本件结论");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { dlg.querySelector(".confirm-ok").click(); });
  await tick();
  expect(calls).toEqual([["BANK-A", "D1", "resign", "范围变更不影响本件结论"]]);
  expect(changed).toHaveBeenCalled();
});
