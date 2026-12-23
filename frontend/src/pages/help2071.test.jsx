// issue 2071（负责人 12-23“按建议”）：练习项目从项目列表移到帮助页；帮助页列快捷键与练习项目入口。接口打桩，只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: Help } = await import("./Help.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

test("帮助页：快捷键一览 + 练习项目入口", async () => {
  stub.practice = () => Promise.resolve({ code: null, label: "练习项目 · BANK-A（虚拟客户副本）", preset: "中期汇报前", steps: [] });
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><Help /></MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(el.querySelector("h1").textContent).toBe("帮助与快捷键");
  expect(el.querySelector('[aria-label="快捷键"]').textContent).toContain("Esc");
  expect(el.textContent).toContain("练习项目");
});
