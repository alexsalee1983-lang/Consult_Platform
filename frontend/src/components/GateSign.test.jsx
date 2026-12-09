// 六期 A150（#965 LD4）：关口合签点了先弹确认，列出将签的交付件与责任声明；取消不发请求，确认才签。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

vi.mock("../api.js", () => ({ api: { gateSign: vi.fn(() => Promise.resolve({})) } }));
import { api } from "../api.js";
import GateSign from "./GateSign.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let host, root;
const g = { phase: 1, name: "现状调研", ready: true, is_manager: true, items: [{ deliverable: "D2" }, { deliverable: "D3" }] };
const dlg = () => document.querySelector("dialog.confirm-dlg");
const btnIn = (el, t) => [...el.querySelectorAll("button")].find((b) => b.textContent.startsWith(t));
beforeEach(async () => {
  api.gateSign.mockClear();
  host = document.createElement("ul"); document.body.appendChild(host); root = createRoot(host);
  await act(async () => root.render(<GateSign code="BANK-A-2026" g={g} />));
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); await act(async () => {}); });

test("点签署先弹确认，列出交付件与责任声明，取消不发请求", async () => {
  await act(async () => btnIn(host, "签 2 份").click());
  expect(dlg().textContent).toContain("调研包");
  expect(dlg().textContent).toContain("调研事实清单");
  expect(dlg().textContent).not.toMatch(/D\d/);   // #1087：界面不出内部编号
  expect(dlg().textContent).toContain("阻断问题 0");
  expect(dlg().textContent).toContain("对签署内容负责");
  await act(async () => btnIn(dlg(), "取消").click());
  await act(async () => {});
  expect(api.gateSign).not.toHaveBeenCalled();
});

test("确认后才合签", async () => {
  await act(async () => btnIn(host, "签 2 份").click());
  await act(async () => btnIn(dlg(), "确认签署").click());
  await act(async () => {});
  expect(api.gateSign).toHaveBeenCalledTimes(1);
});

test("内部用语不再出现", () => {
  expect(host.textContent).not.toContain("谁写谁不签");
  expect(host.textContent).not.toMatch(/D\d/);
});
