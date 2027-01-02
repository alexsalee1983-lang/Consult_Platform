// #2443（v10 kopsk）：知识运营页头“进展汇总”四数跨页签常驻。接口一律打桩，只用虚拟数据。
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("./api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: KbOpsSummary, OpsHead } = await import("./components/KbOpsSummary.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; for (const k in stub) delete stub[k]; });

test("四数：本周入库、护栏抽检不通过率、依据层可用率（与健康总览同源）、专家一致率（issue 2456 B 取 expert_agreement）", async () => {
  stub.kbOpsMetrics = vi.fn(async () => ({ published_7d: 74, published_30d: 210, guard_spot: { checked: 40, failed: 2 },
    expert_agreement: { days: 30, basis: { rate: 91, checked: 44, agree: 40, unsure: 0 } } }));
  stub.kbHealthOverview = vi.fn(async () => ({ basis_rate: 94 }));
  const c = await render(<KbOpsSummary />);
  expect(c.textContent).toContain("进展汇总 · 只读");
  const tiles = [...c.querySelectorAll(".u-kpi")].map((x) => x.textContent);
  expect(tiles).toHaveLength(4);
  expect(tiles[0]).toContain("本周入库74");
  expect(tiles[1]).toContain("护栏抽检不通过率5%");
  expect(tiles[2]).toContain("依据层可用率94%");
  expect(tiles[3]).toContain("专家一致率91%");
  expect(tiles[3]).toContain("近 30 天");
});

test("取不到时四格显示“—”，不挡页签", async () => {
  stub.kbOpsMetrics = vi.fn(async () => { throw new Error("x"); });
  stub.kbHealthOverview = vi.fn(async () => { throw new Error("x"); });
  const c = await render(<KbOpsSummary />);
  const ns = [...c.querySelectorAll(".u-kpi .n")].map((x) => x.textContent);
  expect(ns).toEqual(["—", "—", "—", "—"]);
});

test("知识运营外壳：页头 → 待你处理 → 进展汇总 → 页签，各页签常驻", () => {
  const s = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "App.jsx"), "utf8");
  const line = s.split("\n").find((l) => l.startsWith("const Ops ="));
  expect(line.indexOf("<KbPending")).toBeGreaterThan(-1);
  expect(line.indexOf("<KbOpsHead")).toBeLessThan(line.indexOf("<KbPending"));
  expect(line.indexOf("<KbPending")).toBeLessThan(line.indexOf("<KbOpsSummary"));
  expect(line.indexOf("<KbOpsSummary")).toBeLessThan(line.indexOf("<SysTabs"));
});

test("工作项 2454：本周入库副行带最近完成的入库批次号；批次表取不到只写近 7 天发布", async () => {
  stub.kbOpsMetrics = vi.fn(async () => ({ published_7d: 74 }));
  stub.kbHealthOverview = vi.fn(async () => ({}));
  stub.kbBatches = vi.fn(async () => [{ job_id: 108, status: "failed" }, { job_id: 107, status: "done" }, { job_id: 99, status: "done" }]);
  let c = await render(<KbOpsSummary />);
  expect(c.querySelector(".u-kpi .d").textContent).toBe("近 7 天发布 · 批次 107");
  act(() => root.unmount()); el.remove(); root = undefined;
  stub.kbBatches = vi.fn(async () => { throw new Error("403"); });
  c = await render(<KbOpsSummary />);
  expect(c.querySelector(".u-kpi .d").textContent).toBe("近 7 天发布");
});

const EXC = [{ id: "V1", group: "exc", done: false }, { id: "V2", group: "exc", done: false }, { id: "V3", group: "exc", done: true },
  { id: "P1", group: "pack", done: false }, { id: "X1", kind: "poison_hit", done: false }];

test("issue 2617 页头：系统 › 知识运营 · 知识管理员，状态条带时点与 例外 · 下发包异常 · 投毒 未处理数", async () => {
  stub.kbIngestExceptions = vi.fn(async () => ({ items: EXC }));
  const c = await render(<OpsHead />);
  expect(c.querySelector("h1").textContent).toBe("知识运营");
  expect(c.querySelector(".cap").textContent).toBe("系统 · 知识管理员");
  const st = c.querySelector('[aria-label="状态条"]');
  expect(st.querySelector('[aria-label="时点"]')).toBeTruthy();
  expect(st.textContent).toContain("例外 2 · 下发包异常 1 · 投毒 1");
});

test("issue 2617 工作区一行：待你处理 三项链到入库批次、下发包、投毒处置页签；取不到写“—”", async () => {
  stub.kbIngestExceptions = vi.fn(async () => ({ items: EXC }));
  let c = await render(<KbOpsSummary />);
  expect([...c.querySelectorAll(".cap")].map((x) => x.textContent)).toContain("工作区");
  const links = [...c.querySelectorAll('[aria-label="待你处理一行"] a')];
  expect(links.map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
    ["例外 2", "/kb/batches"], ["下发包异常 1", "/kb/sources#packs"], ["投毒 1", "/kb/poison"]]);
  act(() => root.unmount()); el.remove(); root = undefined;
  stub.kbIngestExceptions = vi.fn(async () => { throw new Error("403"); });
  c = await render(<KbOpsSummary />);
  expect(c.querySelector('[aria-label="待你处理一行"]').textContent).toContain("例外 —");
});
