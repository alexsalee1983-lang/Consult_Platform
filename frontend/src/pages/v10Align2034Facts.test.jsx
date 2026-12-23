// issue 2034（v10 对齐第 4 步，核对表第 11～12 页 A 类）：项目全景、数据源头表按 60-v10 p59-overview / p59-sources 对齐。接口打桩，只用虚拟客户 BANK-A
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => (stub[k] || (() => new Promise(() => {})))(...a) }),
}));
const { ProjectFactsPage } = await import("./ProjectFactsPage.jsx");
const { WALK } = await import("../v10Walk.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(path = "/project/BANK-A/p0-facts") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><ProjectFactsPage code="BANK-A" /></MemoryRouter>); });
  await flush();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const PROJECT = { code: "BANK-A", industry: "银行", phase_name: "立项", service: "SOC 运营体系设计", depth: "standard" };
const pend = { key: "client.overview", label: "机构概况", group: "pending", status: "pending", status_name: "Agent 抽取待核", value: "城商行",
  source_type: "contract", source_name: "合同", source_ref: "合同第 2 条", revision: 1, readonly: false };
const FACTS = { strict: false, inconsistencies: [], totals: { confirmed: 0, pending: 1, gap: 0 },
  dimensions: [{ key: "client", name: "客户概况", readonly: false, fields: [pend], counts: { confirmed: 0, pending: 1, gap: 0 }, total: 1 },
    { key: "scope", name: "范围", readonly: true, fields: [], counts: { confirmed: 0, pending: 0, gap: 0 }, total: 0 }] };
const MAP = { rules: [{ name: "一类一个源头", text: "只存一份" }], departments: [], classes: [{ name: "范围", source: "项目全景 › 范围", edit_at: "只经变更登记册", downstream: "问卷", modes: ["cascade"] }] };
function base() {
  stub.project = async () => PROJECT;
  stub.projectFacts = async () => FACTS;
  stub.sourceMap = async () => MAP;
  stub.gate0 = async () => ({ checks: [{ key: "gaps", label: "每个缺口都有去向", met: true, detail: "" }], released: null, allowed_actions: [] });
  stub.kbPrecheck = async () => ({ defined: false });
  stub.members = async () => [{ username: "pm1", display_name: "林舟", project_role: "manager" }];
}
const heads = (c) => [...c.querySelectorAll("h1,h2,h3")].map((h) => h.textContent);
const btns = (c) => [...c.querySelectorAll("button,a")].map((b) => b.textContent);

test("A-11-1～3：标题“项目全景”；知识准备度、关口 0：全景放行、关口 0 之前：先行启动、团队摘要四个区块；变更登记册、核对无误、改", async () => {
  base();
  const c = await render();
  expect(c.querySelector("h1").textContent).toMatch(/^项目全景/);
  for (const h of ["知识准备度", "关口 0：全景放行", "关口 0 之前：先行启动", "团队摘要"]) expect(heads(c)).toContain(h);
  const reg = [...c.querySelectorAll("a")].find((a) => a.textContent.includes("变更登记册"));
  expect(reg.getAttribute("href")).toBe("/project/BANK-A/change");
  expect(btns(c)).toEqual(expect.arrayContaining(["核对无误", "改"]));
  stub.saveFact = vi.fn(async () => ({ revision: 2 }));
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "核对无误").click(); });
  expect(stub.saveFact).toHaveBeenCalledWith("BANK-A", "client.overview", { value: "城商行", status: "confirmed" }, 1);
});

test("A-12-1～3：v10 p59-sources 落点为 ?view=sources；标题“数据源头表”，五条同步规则、数据源头表、审阅分级三块与两张表、一个图", async () => {
  expect(WALK["p59-sources"]).toBe("/project/C/p0-facts?view=sources");
  base();
  const c = await render("/project/BANK-A/p0-facts?view=sources");
  expect(c.querySelector("h1").textContent).toMatch(/^数据源头表/);
  for (const h of ["五条同步规则", "数据源头表", "审阅分级"]) expect(heads(c)).toContain(h);
  const ths = [...c.querySelectorAll("table")].map((t) => [...t.querySelectorAll("th")].map((x) => x.textContent).join("|"));
  expect(ths).toEqual(expect.arrayContaining(["主数据|唯一源头|还能在哪改（回写源头）|谁跟着变|怎么传", "级|人做什么|材料"]));
  const tiers = [...c.querySelectorAll('table[aria-label="审阅分级"] tbody tr td:first-child')].map((x) => x.textContent);
  expect(tiers).toEqual(["签", "审", "看", "免"]);
  expect(c.querySelectorAll("svg[role=img]").length).toBeGreaterThan(0);
});
