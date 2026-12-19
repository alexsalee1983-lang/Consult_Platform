// 六期 工序 v2 6.1（issue 1499）：立项 · 项目全景。环分段与后端计数一致、点段过滤、来源角标、回写后环更新、只读维度、409。只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => (stub[k] || (() => new Promise(() => {})))(...a) }),
}));
const { ProjectFactsPage, ringSegments } = await import("./ProjectFactsPage.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><ProjectFactsPage code="BANK-A" /></MemoryRouter>); });
  await flush();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const PROJECT = { code: "BANK-A", industry: "银行", phase_name: "立项", service: "SOC 运营体系设计", depth: "standard" };
const f = (key, label, group, extra = {}) => ({
  key, label, group, value: "", status: group === "gap" ? "gap_self" : group, status_name: { confirmed: "已确认", pending: "Agent 抽取待核", gap: "缺口·我来补" }[group],
  source_type: "", source_name: "", source_ref: "", revision: 0, readonly: false, ...extra,
});
function facts(riskValue = "") {
  const risk = riskValue
    ? f("risks.risks", "已知风险", "confirmed", { value: riskValue, revision: 1, source_type: "consultant", source_name: "顾问" })
    : f("risks.risks", "已知风险", "gap");
  const dims = [
    { key: "client", name: "客户概况", readonly: false, fields: [f("client.overview", "机构概况与组织架构", "pending", { value: "城商行", source_type: "contract", source_name: "合同", source_ref: "合同第 2 条" })] },
    { key: "scope", name: "范围", readonly: true, fields: [
      f("scope.scope", "范围", "confirmed", { value: "安全运营现状评估", readonly: true, source_type: "contract", source_name: "合同", source_ref: "合同第 3 条" }),
      f("scope.exclusions", "不包含项", "gap", { readonly: true })] },
    { key: "risks", name: "风险假设", readonly: false, fields: [risk] },
  ];
  for (const d of dims) {
    d.counts = { confirmed: 0, pending: 0, gap: 0 };
    for (const x of d.fields) d.counts[x.group] += 1;
    d.total = d.fields.length;
  }
  const totals = { confirmed: 0, pending: 0, gap: 0 };
  for (const d of dims) for (const g in totals) totals[g] += d.counts[g];
  return { strict: false, dimensions: dims, totals, inconsistencies: [] };
}

test("环分段数与后端计数一致（每维度按非零状态各一段）", async () => {
  const data = facts();
  expect(ringSegments(data.dimensions).map((s) => `${s.dim}:${s.group}:${s.value}`))
    .toEqual(["client:pending:1", "scope:confirmed:1", "scope:gap:1", "risks:gap:1"]);
  stub.project = async () => PROJECT;
  stub.projectFacts = async () => data;
  const c = await render();
  const segs = c.querySelectorAll(".fx-seg");
  const expected = data.dimensions.reduce((n, d) => n + Object.values(d.counts).filter(Boolean).length, 0);
  expect(segs.length).toBe(expected);
  expect([...segs].every((s) => /^var\(--/.test(s.getAttribute("stroke")))).toBe(true);   // 只用令牌
});

test("点一段过滤到该维度；来源角标；只读维度没有编辑框、可跳原文", async () => {
  stub.project = async () => PROJECT;
  stub.projectFacts = async () => facts();
  const c = await render();
  expect(c.querySelector('[data-key="client.overview"]').textContent).toContain("合同 · 合同第 2 条");
  const scope = c.querySelector('[data-key="scope.scope"]');
  expect(scope.querySelector("textarea")).toBeNull();
  expect(scope.textContent).toContain("看原文");
  await act(async () => { c.querySelector('.fx-seg[data-dim="risks"]').dispatchEvent(new MouseEvent("click", { bubbles: true })); });
  expect(c.querySelector('[data-key="client.overview"]')).toBeNull();
  expect(c.querySelector('[data-key="risks.risks"]')).not.toBeNull();
  expect(c.querySelector('[aria-label="知识准备度"]')).not.toBeNull();
  expect(c.querySelector('[aria-label="团队摘要"]')).not.toBeNull();
});

test("回写带修订号，保存后重新取数，环随之更新", async () => {
  let saved = "";
  stub.project = async () => PROJECT;
  stub.projectFacts = async () => facts(saved);
  stub.saveFact = vi.fn(async (code, key, body) => { saved = body.value; return {}; });
  stub.factImpact = async () => ({ impacts: [{ kind: "paragraphs", count: 0, mode: "stale" }] });   // 没有影响直接保存（issue 1529）
  const c = await render();
  expect(c.querySelectorAll('.fx-seg[data-dim="risks"][data-group="gap"]').length).toBe(1);
  const ta = c.querySelector('[data-key="risks.risks"] textarea');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "工期紧");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const btn = [...c.querySelectorAll('[data-key="risks.risks"] button')].find((b) => b.textContent === "保存");
  await act(async () => { btn.click(); });
  await flush();
  expect(stub.saveFact).toHaveBeenCalledWith("BANK-A", "risks.risks", { value: "工期紧" }, 0);
  expect(c.querySelectorAll('.fx-seg[data-dim="risks"][data-group="gap"]').length).toBe(0);
  expect(c.querySelectorAll('.fx-seg[data-dim="risks"][data-group="confirmed"]').length).toBe(1);
});

test("缺口三选一；并发 409 提示并刷新", async () => {
  stub.project = async () => PROJECT;
  stub.projectFacts = vi.fn(async () => facts());
  stub.saveFact = vi.fn(async () => { throw Object.assign(new Error("冲突"), { status: 409 }); });
  const c = await render();
  const btns = [...c.querySelectorAll('[data-key="risks.risks"] button')].map((b) => b.textContent);
  expect(btns).toEqual(expect.arrayContaining(["我来补", "问客户", "不需要"]));
  const ask = [...c.querySelectorAll('[data-key="risks.risks"] button')].find((b) => b.textContent === "问客户");
  await act(async () => { ask.click(); });
  await flush();
  expect(stub.saveFact).toHaveBeenCalledWith("BANK-A", "risks.risks", { status: "gap_client" }, 0);
  expect(c.querySelector('[data-key="risks.risks"] [role="alert"]').textContent).toContain("已被别人改过");
  expect(stub.projectFacts.mock.calls.length).toBeGreaterThan(1);
});

test("页面源码无硬编码颜色", () => {
  const src = readFileSync(join(process.cwd(), "src", "pages", "ProjectFactsPage.jsx"), "utf8");
  expect(src).not.toMatch(/#[0-9a-fA-F]{3,8}\b|rgba?\(/);
});

test("issue 1687：导出项目全景（xlsx 带隐藏编号），成功后提示到统一导入导回", async () => {
  stub.project = async () => PROJECT;
  stub.projectFacts = async () => facts();
  let n = 0;
  stub.factsXlsx = async (code) => { n += code === "BANK-A" ? 1 : 0; };
  const c = await render();
  const b = [...c.querySelectorAll("button")].find((x) => x.textContent === "导出项目全景");
  expect(b.title).toContain("只读");
  await act(async () => { b.click(); });
  await flush();
  expect(n).toBe(1);
  expect(c.querySelector('[role="status"]').textContent).toContain("统一导入");
});
