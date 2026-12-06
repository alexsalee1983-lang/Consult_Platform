// 六期 A96：投料箱极简——只问“来自哪个项目”（无平台项目下拉）、现在最缺“补这个”预填、测试期免授权一行。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["consultant"] } }),
}));

const { default: KbIntake } = await import("./KbIntake.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const WANTED = [{ id: 3, label: "SOC · SOC.MET.05-b", need: "方法", demand: 2 },
  { id: 4, label: "IRE · IRE.RSK.02-a", need: "实践", demand: 1 }];

async function render(url = "/kb/intake") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[url]}><KbIntake /></MemoryRouter>);
  });
}

test("只问来自哪个项目，不再列平台项目，授权一行免授权", async () => {
  const projects = vi.fn(() => Promise.resolve([{ code: "BANK-A" }]));
  Object.assign(stub, { projects, kbUploads: () => Promise.resolve([]), kbWanted: () => Promise.resolve([]) });
  await render();
  const up = el.querySelector('[aria-label="上传资料"]');
  const opts = [...up.querySelectorAll("option")].map((o) => o.textContent);
  expect(opts).toEqual(["不涉及客户", "平台外项目（填客户代号）"]);
  expect(projects).not.toHaveBeenCalled();
  expect(up.textContent).toContain("测试期 · 免授权");
  expect(el.textContent).toContain("我投的");
  expect(el.textContent).not.toContain("授权编号");
});

test("现在最缺点补这个预填；?gap 从我的任务进来换成可读名称", async () => {
  Object.assign(stub, { kbUploads: () => Promise.resolve([]), kbWanted: () => Promise.resolve(WANTED) });
  await render("/kb/intake?gap=4");
  expect(el.querySelector('[aria-label="补缺口"]').textContent).toContain("IRE · IRE.RSK.02-a");
  const panel = el.querySelector('[aria-label="现在最缺"]');
  const pick = [...panel.querySelectorAll("button")].find((b) => b.textContent === "补这个");
  await act(async () => { pick.click(); });
  expect(el.querySelector('[aria-label="补缺口"]').textContent).toContain("SOC · SOC.MET.05-b");
  const ignore = [...panel.querySelectorAll("button")].filter((b) => b.textContent === "忽略");
  await act(async () => { ignore[1].click(); });
  expect(panel.textContent).not.toContain("IRE · IRE.RSK.02-a");
});
