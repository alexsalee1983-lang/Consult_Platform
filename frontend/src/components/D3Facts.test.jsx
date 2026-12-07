// 五期 A60 D3 页事实确认：待你定的事实可确认或标待补证；待补证不影响签署并提示 D4 自动标“把握不大”；抽检。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (async () => []) }),
}));
const { default: D3Facts } = await import("./D3Facts.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const click = async (c, text) => {
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === text).click(); });
};

test("待你定：标待补证；待补证提示不影响签署；抽检", async () => {
  stub.surveyFacts = async () => [
    { id: 1, qid: "SOC-X-001", kind: "closed", fact_status: "pending", respondent_role: "值班长", label: "有分级表", conflict: true },
    { id: 2, qid: "SOC-X-002", kind: "closed", fact_status: "evidence", respondent_role: "值班长", label: "节假日无人值守" },
  ];
  stub.surveySpotChecks = async () => [{ id: 3, qid: "SOC-X-003", respondent_role: "安全主管", label: "月报有统计" }];
  stub.needEvidence = vi.fn(async () => ({}));
  stub.spotCheck = vi.fn(async () => ({}));
  const c = await render(<D3Facts code="BANK-A" tick="x" />);
  expect(c.textContent).toContain("待你定 1 · 待补证 1");
  expect(c.textContent).toContain("跨角色矛盾");
  expect(c.textContent).toContain("待补证不影响调研事实清单签署");
  await click(c, "向客户要补证");
  expect(stub.needEvidence).toHaveBeenCalledWith("BANK-A", 1);
  await click(c, "没问题");
  expect(stub.spotCheck).toHaveBeenCalledWith("BANK-A", 3, true);
});

test("没有要定的事实时不显示", async () => {
  stub.surveyFacts = async () => [{ id: 1, qid: "Q", kind: "closed", fact_status: "confirmed", respondent_role: "r", label: "l" }];
  const c = await render(<D3Facts code="BANK-A" tick="x" />);
  expect(c.textContent).toBe("");
});
