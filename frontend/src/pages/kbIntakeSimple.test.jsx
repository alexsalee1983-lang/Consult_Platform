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
  const ignore = [...panel.querySelectorAll("button")].filter((b) => b.textContent === "本次隐藏");
  await act(async () => { ignore[1].click(); });
  expect(panel.textContent).not.toContain("IRE · IRE.RSK.02-a");
});

test("问题 906：现在最缺显示中文章节名、内部键只放悬停；待确认写明原因", async () => {
  const rows = [{ id: 5, label: "SOC · ④ 现状评估报告初稿 第 3 章", key: "SOC.d4-ch3-method", need: "方法", demand: 6 }];
  const ups = [{ id: 9, filename: "复盘.md", status: "deid_pending", uploaded_by: "u1", size: 10,
    created_at: "2026-12-07T00:00:00Z", pending_reason: "未自动通过：审查结论“有条件通过”、风险低" }];
  Object.assign(stub, { kbUploads: () => Promise.resolve(ups), kbWanted: () => Promise.resolve(rows) });
  await render();
  const panel = el.querySelector('[aria-label="现在最缺"]');
  expect(panel.textContent).toContain("SOC · ④ 现状评估报告初稿 第 3 章 · 缺方法 · 6 个项目要用");
  expect(panel.textContent).not.toContain("d4-ch3-method");
  expect(panel.querySelector('[title="SOC.d4-ch3-method"]')).not.toBeNull();
  expect(el.querySelector('[aria-label="待确认原因"]').textContent).toContain("有条件通过");
});

test("问题 1129：我投的显示已发布、退回原因和被引用次数", async () => {
  const rows = [
    { id: 1, filename: "告警分级模板.md", status: "deid_passed", published: true, cited: 5, uploaded_by: "u1", created_at: "2026-12-01T00:00:00Z", size: 10 },
    { id: 2, filename: "值班交接规范.md", status: "deid_pending", published: false, cited: 0, uploaded_by: "u1", created_at: "2026-12-01T00:00:00Z", size: 10 },
    { id: 3, filename: "网络图.md", status: "deid_rejected", published: false, cited: 0, reject_reason: "含完整网络拓扑，属机密级。", uploaded_by: "u1", created_at: "2026-12-01T00:00:00Z", size: 10 },
  ];
  Object.assign(stub, { kbUploads: () => Promise.resolve(rows), kbWanted: () => Promise.resolve([]) });
  await render();
  const items = [...el.querySelectorAll('[aria-label="投料列表"] li')].map((li) => li.textContent);
  expect(items[0]).toContain("已发布");
  expect(items[0]).toContain("被引用 5 次");
  expect(items[1]).not.toContain("已发布");
  expect(items[1]).toContain("被引用 0 次");
  expect(items[2]).toContain("退回 · 含完整网络拓扑，属机密级。");
  expect(items[2]).not.toContain("被引用");
});
