// 六期 A192（#1435，54-v4 自检断言转前端测试）：缺口与补齐“缺口怎么来的”说明与分类标签、
// 投毒处置 5 步流程条、系统 · 运行状况计数与小趋势。接口一律打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { GAP_INTRO, GAP_ORIGINS, GAP_REASONS, POISON_STEPS } from "../kbGapCopy.js";

const stub = {};
let roles = ["knowledge_admin"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "km1", roles } }),
}));

const { default: KbGaps } = await import("./KbGaps.jsx");
const { default: KbPoison, PoisonSteps } = await import("./KbPoison.jsx");
const { default: AdminStatus, StatusTiles } = await import("./AdminStatus.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["knowledge_admin"]; });

const BOARD = {
  filter: {}, kpis: { open: 1, human: 0, done_week: 0, avg_days: null },
  flow: { pool: 1, agent: 1, collecting: 1, other: 0, human: 0, review: 0, done_week: 0 },
  rows: [], options: {}, trend: { points: [] },
};

test("缺口与补齐：“缺口怎么来的”三句说明、来源与原因分类标签、当前类别说明", async () => {
  stub.kbGapBoard = vi.fn(async () => BOARD);
  const c = await render(<KbGaps />, "/kb/gaps");
  const box = c.querySelector('[aria-label="缺口怎么来的"]');
  expect(box).not.toBeNull();
  for (const s of GAP_INTRO) expect(box.textContent).toContain(s.label);
  const tags = [...box.querySelectorAll(".u-chip")];
  for (const o of [...GAP_ORIGINS, ...GAP_REASONS]) {
    const t = tags.find((x) => x.textContent === o.label);
    expect(t, o.label).toBeTruthy();
    expect(t.getAttribute("title")).toBe(o.text);
  }
  // 六期 A253（总成 2.5 首屏规则，演示 v10 取代 54-v4 顺序）：说明放到工作区，四数先进首屏
  const kpis = c.querySelector('[aria-label="缺口四数"]');
  expect(box.compareDocumentPosition(kpis) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
  expect(c.textContent).toContain("要人补的缺口，按紧迫度");
});

test("投毒处置：5 步流程条，按状态标出已完成到哪一步", async () => {
  const c = await render(<PoisonSteps status="frozen" />);
  const bar = c.querySelector('[aria-label="投毒处置流程"]');
  const steps = [...bar.querySelectorAll("li")];
  expect(steps.map((s) => s.querySelector(".u-chip").textContent)).toEqual(POISON_STEPS.map((s) => s.label));
  expect(steps.map((s) => s.dataset.done)).toEqual(["1", "1", "0", "0", "0"]);
  expect(steps[2].getAttribute("aria-current")).toBe("step");
  act(() => root.unmount()); el.remove();
  const d = await render(<PoisonSteps status="closed" />);
  expect([...d.querySelectorAll("li")].every((s) => s.dataset.done === "1")).toBe(true);
});

test("投毒处置页：列表页顶部有流程条，打开事件后按事件状态标步", async () => {
  stub.kbPoisonList = vi.fn(async () => [{ id: 3, trigger_label: "人工报告", scope_label: "条目", scope_value: "KB-X-1",
    items: 1, status: "proposed", status_label: "待批准", created_at: "2026-12-13T08:00:00Z" }]);
  stub.kbPoisonDetail = vi.fn(async () => ({ id: 3, status: "proposed", status_label: "待批准", affected: [] }));
  window.history.replaceState(null, "", "/kb/poison?id=3");   // 页面从 window.location 读任务卡带来的 ?id=
  const c = await render(<KbPoison />, "/kb/poison?id=3");
  window.history.replaceState(null, "", "/");
  await act(async () => {});
  const bar = c.querySelector('[aria-label="投毒处置流程"]');
  expect([...bar.querySelectorAll("li")].map((s) => s.dataset.done)).toEqual(["1", "1", "1", "0", "0"]);
});

const TREND = { days: ["12-08", "12-09", "12-10", "12-11", "12-12", "12-13", "12-14"], queue: { waiting: 26, alert: 20 },
  llm_calls: [2100, 2500, 2800, 3000, 3100, 3300, 3412], guard_blocks: [1, 0, 2, 1, 0, 1, 3], job_failed: [0, 0, 1, 0, 0, 2, 1] };

test("运行状况：四个计数（排队超阈值标琥珀）+ 近 7 天小趋势", async () => {
  stub.adminStatusTrend = vi.fn(async () => TREND);
  const c = await render(<StatusTiles />);
  const box = c.querySelector('[aria-label="运行计数"]');
  const tiles = [...box.querySelectorAll(".pnl")];
  expect(tiles.map((t) => t.querySelector(".sub").textContent)).toEqual(
    ["网关排队", "模型调用（今天）", "后台任务失败（今天）", "机密级拦截（近 7 天）"]);
  expect(tiles[0].textContent).toContain("26 / 20");
  expect(tiles[0].className).toContain("bd-a");
  expect(tiles[1].textContent).toContain("3412");
  expect(tiles[3].textContent).toContain("8");
  expect(tiles.slice(1).every((t) => t.querySelector("svg.spark"))).toBe(true);
});

test("运行状况页：计数在组件表之前；取数失败给原因和重试，不挡住页面", async () => {
  stub.health = async () => ({ status: "ok", checks: { database: "ok" } });
  stub.adminStatusTrend = vi.fn(async () => { throw new Error("网络断开"); });
  const c = await render(<AdminStatus />);
  expect(c.querySelector('[aria-label="组件状况"]')).not.toBeNull();
  expect(c.textContent).toContain("运行计数加载失败：网络断开");
  stub.adminStatusTrend = vi.fn(async () => TREND);
  await act(async () => [...c.querySelectorAll("button")].find((b) => b.textContent === "重试").click());
  expect(c.querySelector('[aria-label="运行计数"]')).not.toBeNull();
});
