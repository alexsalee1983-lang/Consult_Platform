// issue 1586 总成 2.5 图表尺寸三档（负责人 12-17 上调）：小卡 128px、主图 240～280px、详情 300～400px，主图/详情随卡宽。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, test } from "vitest";
import { CHART_H, Ring, Spark, Radar } from "./charts.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
function render(el) {
  const container = document.createElement("div");
  act(() => createRoot(container).render(el));
  return { container };
}

test("三档常量落在总成 2.5 的区间内", () => {
  expect(CHART_H.card).toBe(128);
  expect(CHART_H.main).toBeGreaterThanOrEqual(240);
  expect(CHART_H.main).toBeLessThanOrEqual(280);
  expect(CHART_H.detail).toBeGreaterThanOrEqual(300);
  expect(CHART_H.detail).toBeLessThanOrEqual(400);
});

test("小卡档迷你线高 128px 并横向铺满", () => {
  const { container } = render(<Spark values={[1, 3, 2]} tier="card" label="走势" />);
  const svg = container.querySelector("svg");
  expect(svg.getAttribute("height")).toBe("128");
  expect(svg.getAttribute("preserveAspectRatio")).toBe("none");
});

test("环形与雷达按档取尺寸", () => {
  const { container } = render(<><Ring size={CHART_H.card} label="甲" /><Radar items={[{ axis: "a", score: 50, light: "ok" }, { axis: "b", score: 60, light: "ok" }, { axis: "c", score: 70, light: "ok" }]} size={CHART_H.main} label="乙" /></>);
  const [ring, radar] = container.querySelectorAll("svg");
  expect(ring.getAttribute("width")).toBe("128");
  expect(radar.getAttribute("width")).toBe(String(CHART_H.main));
});
