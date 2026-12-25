// issue 2193 总成 2.5 图表三档：交付侧与指标看板的环形、雷达、累积线按 128 / 240～280 / 300～400 取尺寸，不写死像素
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, test } from "vitest";
import { CHART_H, Radar, Ring } from "./charts.jsx";
import { ArrivalCurve } from "./CollectSummary.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
function render(el) {
  const container = document.createElement("div");
  act(() => createRoot(container).render(el));
  return container;
}
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (f) => readFileSync(join(SRC, f), "utf8");
const FILES = ["components/StepHero.jsx", "components/V10Tail.jsx", "components/MidPack.jsx", "components/CompanyTemplates.jsx",
  "components/CollectSummary.jsx", "pages/Delivery.jsx", "pages/Overview.jsx", "pages/Projects.jsx", "pages/QualityIncidents.jsx",
  "pages/FactsPage.jsx", "pages/Indicators.jsx"];

test("默认档：环形 128（小卡），雷达取主图档", () => {
  const c = render(<><Ring parts={[{ label: "甲", value: 1, color: "var(--ok)" }]} label="甲" />
    <Radar items={[{ axis: "a", score: 50, light: "ok" }, { axis: "b", score: 60, light: "ok" }, { axis: "c", score: 70, light: "ok" }]} label="乙" /></>);
  const [ring, radar] = c.querySelectorAll("svg");
  expect(ring.getAttribute("width")).toBe(String(CHART_H.card));
  expect(radar.getAttribute("width")).toBe(String(CHART_H.main));
});

test("交付侧与指标看板：Ring / Radar 不写死像素尺寸，只用默认或 CHART_H", () => {
  const bad = FILES.flatMap((f) => [...read(f).matchAll(/<(Ring|Radar)\b[^>]*\bsize=\{\s*\d+\s*\}/g)].map((m) => `${f}: ${m[0].slice(0, 60)}`));
  expect(bad).toEqual([]);
});

test("指标看板：累积线取主图档，分段迷你线取小卡档", () => {
  const s = read("pages/Indicators.jsx");
  expect(s).toMatch(/qualified_cum[^>]*tier="main"/);
  expect(s).toMatch(/first_pass[^>]*tier="card"/);
  expect(s).toMatch(/draft_hours[^>]*tier="card"/);
});

test("累积到货曲线（主图）高度落在 240～280", () => {
  const pt = (day, n) => ({ day, n });
  const all = { plan: [pt("2026-12-01", 1), pt("2026-12-05", 2)], actual: [pt("2026-12-02", 1)], total: 2, got: 1, overdue: 0 };
  const c = render(<ArrivalCurve arrival={{ all, by_dept: {}, depts: [], today: "2026-12-06" }} />);
  const h = Number(c.querySelector('svg[aria-label="计划、实际与逾期"]').getAttribute("height"));
  expect(h).toBeGreaterThanOrEqual(240);
  expect(h).toBeLessThanOrEqual(280);
});

test("问卷汇总雷达（主图）按主图档取尺寸", () => {
  expect(read("components/CollectSummary.jsx")).toMatch(/width=\{CHART_H\.main\} height=\{CHART_H\.main\}[^>]*问卷汇总雷达/);
});
