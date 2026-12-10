// #1090 C10：立项页报价估算块（只作对照）；偏差超阈值时提示项目经理。只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import { QuoteBlock } from "./Intake.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
function show(node) {
  el = document.createElement("div");
  document.body.appendChild(el);
  act(() => { root = createRoot(el); root.render(node); });
}
afterEach(() => { act(() => root.unmount()); el.remove(); });

const base = { tier_name: "标准", base_days: 70, factor: 1.38, threshold: 0.15, note: "只作对照，以合同为准" };

describe("C10 报价估算", () => {
  it("没有估算不出块", () => {
    show(<QuoteBlock q={null} />);
    expect(el.textContent).toBe("");
  });
  it("偏差在阈值内只显示一行，不提示", () => {
    show(<QuoteBlock q={{ ...base, alert: false, text: "约 97 人日 · 与合同金额偏差 +1%" }} />);
    expect(el.textContent).toContain("约 97 人日 · 与合同金额偏差 +1%");
    expect(el.textContent).toContain("偏差超 15% 会提示");
    expect(el.querySelector('[role="alert"]')).toBeNull();
  });
  it("偏差超阈值提示项目经理", () => {
    show(<QuoteBlock q={{ ...base, tier_name: "轻量", alert: true, text: "约 33 人日 · 与合同金额偏差 −66%（档位与合同不符，请核对）" }} />);
    expect(el.querySelector('[role="alert"]').textContent).toContain("档位与合同不符");
  });
});
