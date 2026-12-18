// 总成 6.0 第 5 条：差异视图左旧右新、逐处标差异（只用虚拟数据）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, test } from "vitest";
import DiffView from "./KbDiffView.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

test("差异视图：左栏标删、右栏标增，表头写差异处数", async () => {
  const el = document.body.appendChild(document.createElement("div"));
  const root = createRoot(el);
  await act(async () => root.render(<DiffView lines={["--- v1", "+++ v2", "@@ -1 +1 @@", " 同", "-旧句", "+新句"]} />));
  const left = el.querySelector('[aria-label="现行版本"]');
  const right = el.querySelector('[aria-label="本版"]');
  expect(left.querySelector(".del").textContent).toBe("旧句");
  expect(right.querySelector(".add").textContent).toBe("新句");
  expect(el.textContent).toContain("1 处差异");
  act(() => root.unmount());
  el.remove();
});

test("差异视图：没有差异不渲染", async () => {
  const el = document.body.appendChild(document.createElement("div"));
  const root = createRoot(el);
  await act(async () => root.render(<DiffView lines={[]} />));
  expect(el.textContent).toBe("");
  act(() => root.unmount());
  el.remove();
});
