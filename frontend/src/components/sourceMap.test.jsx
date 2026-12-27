// 六期 A230（issue 1529）：信息源地图（对照演示 v7 p59-sources）与“停用部门：… · 先看影响”弹框；改字段前看影响。只用虚拟客户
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
const { SourceMapPanel } = await import("./SourceMap.jsx");
const { ProjectFactsPage } = await import("../pages/ProjectFactsPage.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function mount(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  await flush();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const click = (b) => act(async () => { b.click(); });
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent === text);

// 演示 v7 p59-sources 的五条规则与 13 类主数据（顺序一致）
const RULES = ["一类一个源头", "就地改回写", "改前看影响", "改后三种传法", "停用不删除"];
const CLASSES = ["客户部门、接口人、受访人", "范围", "项目控制项", "部门分工", "我方成员", "周期里程碑", "场次", "资料项", "自评结果",
  "访谈、观察记录", "客户意见、敏感措辞", "超范围事项", "客户概况、驱动、期望"];
const MAP = {
  rules: RULES.map((name) => ({ name, text: "说明" })),
  classes: CLASSES.map((name, i) => ({ name, source: i ? "源头" : "项目全景 › 干系人", edit_at: "", downstream: "下游",
    modes: i ? ["cascade"] : ["cascade", "stale"], note: "", fact_keys: [] })),
  departments: [{ name: "信息科技部", contact: "接口人（信息科技部）", active: true, note: "" },
    { name: "审计部", contact: "接口人（审计部）", active: true, note: "" },
    { name: "运营管理部", contact: "", active: false, note: "已退出调研（2026-12-10）" }],
  revision: 4,
};
const IMPACTS = [
  { kind: "sessions", label: "日程场次", count: 2, mode: "cascade", mode_name: "级联", text: "取消" },
  { kind: "questionnaires", label: "未回收的问卷", count: 1, mode: "cascade", mode_name: "级联", text: "作废" },
  { kind: "outlines", label: "访谈提纲", count: 2, mode: "cascade", mode_name: "级联", text: "随场次移除" },
  { kind: "paragraphs", label: "交付件段落", count: 1, mode: "stale", mode_name: "需更新", text: "标需更新" },
  { kind: "answers", label: "已收的问卷答案", count: 1, mode: "keep", mode_name: "保留", text: "保留" },
];

test("信息源地图：五条规则、13 类主数据（对照 v7 p59-sources）、传法着色只用令牌", async () => {
  const c = await mount(<SourceMapPanel code="BANK-A" data={MAP} />);
  const svg = c.querySelector('svg[aria-label="五条同步规则"]');
  expect([...svg.querySelectorAll("text")].map((t) => t.textContent).filter((t) => RULES.includes(t))).toEqual(RULES);
  const rows = [...c.querySelectorAll('table[aria-label="13 类主数据"] tbody tr')];
  expect(rows.map((r) => r.querySelector("td").textContent)).toEqual(CLASSES);
  expect(rows[0].textContent).toContain("项目全景 › 干系人");
  expect(rows[0].textContent).toContain("级联");
  expect(rows[0].textContent).toContain("需更新");
  expect([...svg.querySelectorAll("[fill],[stroke]")].every((n) => ["fill", "stroke"].every((a) => !n.getAttribute(a) || /^var\(--/.test(n.getAttribute(a))))).toBe(true);
});

test("停用部门：先看影响再确认，带干系人修订号；确认后结果与预览一致；已停用的不再给停用按钮", async () => {
  stub.departmentImpact = vi.fn(async () => ({ name: "审计部", revision: 4, impacts: IMPACTS }));
  stub.retireDepartment = vi.fn(async () => ({ name: "审计部", impacts: IMPACTS, departments: [] }));
  const onChanged = vi.fn();
  const c = await mount(<SourceMapPanel code="BANK-A" data={MAP} onChanged={onChanged} />);
  expect(c.querySelector('[data-dept="运营管理部"]').textContent).toContain("已退出调研");
  expect(c.querySelector('[data-dept="运营管理部"] button')).toBeNull();
  await click(c.querySelector('[data-dept="审计部"] button'));
  await flush();
  const dlg = c.querySelector('[role="dialog"]');
  expect(dlg.getAttribute("aria-label")).toBe("停用部门：审计部 · 先看影响");
  expect(dlg.textContent).toContain("项目全景 › 干系人");
  expect(stub.departmentImpact).toHaveBeenCalledWith("BANK-A", "审计部");
  const counts = () => [...dlg.querySelectorAll("tbody tr")].map((r) => `${r.dataset.kind}:${r.querySelector(".mono").textContent}`);
  const before = counts();
  expect(before).toEqual(["sessions:2", "questionnaires:1", "outlines:2", "paragraphs:1", "answers:1"]);
  expect(stub.retireDepartment).not.toHaveBeenCalled();
  await click(btn(dlg, "确认停用"));
  await flush();
  expect(stub.retireDepartment).toHaveBeenCalledWith("BANK-A", "审计部", 4);
  expect(counts()).toEqual(before);
  expect(dlg.textContent).toContain("已停用");
  expect(onChanged).toHaveBeenCalled();
});

test("停用冲突 409：提示刷新，不算停用", async () => {
  stub.departmentImpact = async () => ({ name: "审计部", revision: 4, impacts: IMPACTS });
  stub.retireDepartment = async () => { throw Object.assign(new Error("冲突"), { status: 409 }); };
  const c = await mount(<SourceMapPanel code="BANK-A" data={MAP} />);
  await click(c.querySelector('[data-dept="审计部"] button'));
  await flush();
  await click(btn(c, "确认停用"));
  await flush();
  expect(c.querySelector('[role="alert"]').textContent).toContain("已被别人改过");
});

const PROJECT = { code: "BANK-A", industry: "银行", phase_name: "立项", service: "SOC 运营体系设计", depth: "standard" };
const FACTS = { strict: false, totals: { confirmed: 0, pending: 0, gap: 1 }, inconsistencies: [], dimensions: [
  { key: "drivers", name: "驱动", readonly: false, counts: { confirmed: 0, pending: 0, gap: 1 }, total: 1, fields: [
    { key: "drivers.reasons", label: "驱动因素", group: "gap", value: "", status: "gap", status_name: "缺口", revision: 2, readonly: false }] }] };

test("改字段前看影响：有影响先列出，点“确认保存”才保存；项目全景可切到信息源地图", async () => {
  stub.project = async () => PROJECT;
  stub.projectFacts = async () => FACTS;
  stub.sourceMap = async () => MAP;
  stub.factImpact = vi.fn(async () => ({ impacts: [IMPACTS[3]] }));
  stub.saveFact = vi.fn(async () => ({}));
  const c = await mount(<ProjectFactsPage code="BANK-A" />);
  const ta = c.querySelector('[data-key="drivers.reasons"] textarea');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "监管检查");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click(btn(c.querySelector('[data-key="drivers.reasons"]'), "保存"));
  await flush();
  const dlg = c.querySelector('[data-key="drivers.reasons"] [role="dialog"]');
  expect(dlg.textContent).toContain("交付件段落");
  expect(dlg.textContent).toContain("需更新");
  expect(stub.saveFact).not.toHaveBeenCalled();
  await click(btn(dlg, "确认保存"));
  await flush();
  expect(stub.saveFact).toHaveBeenCalledWith("BANK-A", "drivers.reasons", { value: "监管检查" }, 2);
  await click(btn(c, "数据源头表"));
  expect(c.querySelector('[aria-label="数据源头表"]')).not.toBeNull();
  expect(c.querySelector('[data-key="drivers.reasons"]')).toBeNull();
});

test("组件源码无硬编码颜色", () => {
  const src = readFileSync(join(process.cwd(), "src", "components", "SourceMap.jsx"), "utf8");
  expect(src).not.toMatch(/#[0-9a-fA-F]{3,8}\b|rgba?\(/);
});
