// issue 2024（60-v10 NAV：中期段只剩“中期材料 + 中期会”，方案段只剩“方案材料 + 方案会”）：
// 事实 / 报告 / 材料并成 n3-report 一页内页签（?part=），方案与制度 / 材料并成 n4-plan 一页内页签；旧地址兼容跳转并各记一次埋点。只用虚拟客户
import { Route, Routes, useLocation } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};
vi.mock("./api.js", async (orig) => (await import("./testUtils.jsx")).apiStub(orig, () => stub));
const page = (name) => ({ code, seg }) => <p data-page={name}>{name}:{code}{seg ? `:${seg}` : ""}</p>;
vi.mock("./pages/FactsPage.jsx", () => ({ FactsPage: page("FactsPage") }));
vi.mock("./pages/StepPages2.jsx", async (orig) => ({ ...(await orig()), ReportPage: page("ReportPage") }));
vi.mock("./components/SlidesPage.jsx", () => ({ default: page("SlidesPage") }));
vi.mock("./pages/PlanPolicy.jsx", () => ({ PlanPolicyPage: page("PlanPolicyPage") }));
const { StepRoute, STEP_SEGS } = await import("./App.jsx");
const { NODES, delivSeg, delivStep, stepLights } = await import("./cockpit/navTree.js");
const { perfBuffer, resetPerf } = await import("./speed.js");
const { mount, unmount } = await import("./testUtils.jsx");
beforeEach(resetPerf);
afterEach(unmount);

function Where() {
  const l = useLocation();
  return <p data-page="where">{l.pathname}{l.search}</p>;
}
async function open(path) {
  const seg = path.split("?")[0];
  const c = await mount(<Routes><Route path={`/project/:code/${seg}`} element={<StepRoute seg={seg} />} />
    {seg !== "n3-report" && seg !== "n4-plan" && <Route path="/project/:code/:to" element={<Where />} />}</Routes>, { path: `/project/BANK-A/${path}` });
  await vi.waitFor(() => expect(c.querySelector("[data-page]")).not.toBeNull(), { timeout: 15000 });
  return c;
}
const at = async (path) => (await open(path)).querySelector("[data-page]").textContent;

test("左栏：中期汇报只剩 材料 / 会议，方案评审只剩 材料 / 会议（标准、深度同）", () => {
  for (const nodes of Object.values(NODES)) {
    expect(nodes.find(([id]) => id === "n3")[2]).toEqual([["n3-report", "材料"], ["n3-meet", "会议"]]);
    expect(nodes.find(([id]) => id === "n4")[2]).toEqual([["n4-plan", "材料"], ["n4-meet", "会议"]]);
  }
});

test("事实清单的工作台落中期材料的事实清单页签；中期材料的灯按事实清单与报告一起算", () => {
  expect(delivStep("D3")).toBe("n3-report");
  expect(delivSeg("D3")).toBe("n3-report?part=facts&d=D3");
  const p = { deliverables: [{ code: "D3", status: "review" }, { code: "D4", status: "signed" }] };
  expect(stepLights(p, { columns: [] }, [], "standard")["n3-report"]).toBe("y");
});

test("中期材料一页三个页签：事实清单 / 差距报告 / 汇报材料，默认差距报告", async () => {
  let c = await open("n3-report");
  expect([...c.querySelectorAll('nav[aria-label="中期材料页签"] a')].map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
    ["事实清单", "/project/BANK-A/n3-report?part=facts"], ["差距报告", "/project/BANK-A/n3-report"], ["汇报材料", "/project/BANK-A/n3-report?part=slides"]]);
  expect(c.querySelector("[data-page]").textContent).toBe("ReportPage:BANK-A");
  unmount();
  expect(await at("n3-report?part=facts")).toBe("FactsPage:BANK-A");
  unmount();
  expect(await at("n3-report?part=slides&tab=qa")).toBe("SlidesPage:BANK-A:n3-slides");
}, 40000);   // 首次按需加载三个页面模块


test("方案材料：评审材料页签落方案评审材料", async () => {
  expect(await at("n4-plan")).toBe("PlanPolicyPage:BANK-A");
  unmount();
  expect(await at("n4-plan?part=slides&tab=qa&card=7")).toBe("SlidesPage:BANK-A:n4-slides");
});

test("旧地址 n3-facts / n3-slides / n4-slides 跳到页签并保留查询参数，各记一次埋点", async () => {
  expect(await at("n3-facts")).toBe("/project/BANK-A/n3-report?part=facts");
  unmount();
  expect(await at("n3-slides?tab=wb")).toBe("/project/BANK-A/n3-report?part=slides&tab=wb");
  unmount();
  expect(await at("n4-slides?tab=qa&card=7")).toBe("/project/BANK-A/n4-plan?part=slides&tab=qa&card=7");
  expect(perfBuffer().map((r) => [r.page, r.action])).toEqual([["/project/:code/n3-facts", "legacy.n3-facts"],
    ["/project/:code/n3-slides", "legacy.n3-slides"], ["/project/:code/n4-slides", "legacy.n4-slides"]]);
  expect(STEP_SEGS).toEqual(expect.arrayContaining(["n3-facts", "n3-slides", "n4-slides"]));
});
