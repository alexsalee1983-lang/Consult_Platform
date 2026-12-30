// #2450（v10 1459）：工作台底部“颜色一色一义”图例条，六色各一义，颜色只用 theme.css 令牌
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, test, vi } from "vitest";

vi.mock("../api.js", async (orig) => ({ ...(await orig()), api: new Proxy({}, { get: () => () => new Promise(() => {}) }) }));
const { ColorLegend } = await import("../pages/MyTasks.jsx");
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

test("图例条六色按 v10 顺序与文案", () => {
  const el = document.body.appendChild(document.createElement("div"));
  const root = createRoot(el);
  act(() => root.render(<ColorLegend />));
  const bar = el.querySelector(".colors[aria-label='颜色图例']");
  expect(bar.textContent).toContain("颜色一色一义：");
  expect([...bar.querySelectorAll("i.dot")].map((i) => i.className.split(" ")[1])).toEqual(["g", "a", "r", "v", "c", "n"]);
  expect([...bar.querySelectorAll("span")].map((s) => s.textContent)).toEqual(
    ["绿 完成、已签", "琥珀 要你动手", "红 逾期、阻断", "紫 严格保护", "青 推进、链接", "灰 等前置"]);
  act(() => root.unmount()); el.remove();
});

test("图例样式只用令牌", () => {
  const css = readFileSync(join(process.cwd(), "src", "theme.css"), "utf8");
  expect(css).toMatch(/\.dot\.v \{ background: var\(--vio\); \}/);
  const rule = css.match(/\n\.colors \{[^}]*\}/)[0];
  expect(rule).not.toMatch(/#[0-9a-f]{3,6}|rgba?\(/i);
});
