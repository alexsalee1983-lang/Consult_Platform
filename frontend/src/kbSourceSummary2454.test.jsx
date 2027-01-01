// #2454（v10 kopsk“来源与采集”表）：按权威类别汇总——来源 · 白名单网址 · 最近采集 · 状态。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("./api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { SummaryPanel } = await import("./pages/KbSources.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; for (const k in stub) delete stub[k]; });

test("四列汇总：正常 / N 条核验失败 / 未采集", async () => {
  stub.kbSourceSummary = vi.fn(async () => [
    { kind: "法律", urls: 14, last_at: "2027-01-06T23:00:00Z", failed: 0 },
    { kind: "监管文件", urls: 22, last_at: "2027-01-07T02:00:00Z", failed: 3 },
    { kind: "标准", urls: 9, last_at: null, failed: 0 },
  ]);
  const c = await render(<SummaryPanel />);
  expect([...c.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["来源", "白名单网址", "最近采集", "状态"]);
  const rows = [...c.querySelectorAll("tbody tr")].map((r) => [...r.children].map((x) => x.textContent));
  expect(rows).toEqual([
    ["法律", "14", "01-07", "正常"],          // 北京时间
    ["监管文件", "22", "01-07", "3 条核验失败"],
    ["标准", "9", "—", "未采集"],
  ]);
  expect(c.querySelector("tbody tr:nth-child(2) .u-chip").className).toContain("c-a");
});

test("没有正式来源时给一句空状态", async () => {
  stub.kbSourceSummary = vi.fn(async () => []);
  const c = await render(<SummaryPanel />);
  expect(c.textContent).toContain("还没有正式来源");
});
