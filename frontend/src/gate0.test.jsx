// 六期 工序 v2 关口 0（issue 1502）：GateChecklist 全满足才可放行；缺口三去向切换后环与清单同步；热力格三色一色一义。只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};
vi.mock("./api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => (stub[k] || (() => new Promise(() => {})))(...a) }),
}));
const { default: GateChecklist } = await import("./components/GateChecklist.jsx");
const { default: KbReadiness } = await import("./components/KbReadiness.jsx");
const { ProjectFactsPage } = await import("./pages/ProjectFactsPage.jsx");
const { HEAT, gateReady, handCards, heatRows, fillTimeline, fillLink } = await import("./gate0.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function mount(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  await flush();
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = null; for (const k in stub) delete stub[k]; });

const CHECKS = (a, b) => [
  { key: "gaps", label: "全景每个缺口都有去向", met: a, detail: a ? "缺口都已选去向" : "还有 1 个缺口", to: "p0-facts", to_label: "去选去向" },
  { key: "knowledge", label: "知识准备度没有来不及补的红格", met: b, detail: "", to: "p0-facts?view=kb", to_label: "去看知识准备度" },
];
const releaseBtn = (c) => [...c.querySelectorAll("button")].find((x) => x.textContent === "放行");

test("GateChecklist：全部满足且可放行才启用放行；未满足项给去处理链接", async () => {
  expect(gateReady(CHECKS(true, true))).toBe(true);
  expect(gateReady(CHECKS(true, false))).toBe(false);
  expect(gateReady([])).toBe(false);
  const onRelease = vi.fn(async () => {});
  let c = await mount(<GateChecklist code="BANK-A" checks={CHECKS(true, false)} canRelease onRelease={onRelease} />);
  expect(releaseBtn(c).disabled).toBe(true);
  expect(c.querySelector('[data-check="knowledge"]').textContent).toContain("未满足");
  expect(c.querySelector('[data-check="knowledge"]').textContent).toContain("去看知识准备度 →");
  expect(c.querySelector('[data-check="gaps"]').textContent).toContain("已满足");
  act(() => root.unmount()); el.remove();
  c = await mount(<GateChecklist code="BANK-A" checks={CHECKS(true, true)} canRelease={false} onRelease={onRelease} />);
  expect(releaseBtn(c).disabled).toBe(true);                 // 不是项目经理
  act(() => root.unmount()); el.remove();
  c = await mount(<GateChecklist code="BANK-A" checks={CHECKS(true, true)} canRelease onRelease={onRelease} />);
  expect(releaseBtn(c).disabled).toBe(false);
  await act(async () => { releaseBtn(c).click(); });
  expect(onRelease).toHaveBeenCalledTimes(1);
});

test("GateChecklist：已放行后条件被推翻不显示“已放行”，放行记录保留（A248，总成 2.12 ②）", async () => {
  const rel = { by: "经理甲", at: "2027-01-08T02:00:00" };
  let c = await mount(<GateChecklist code="BANK-A" checks={CHECKS(true, false)} released={rel} />);
  expect(c.textContent).toContain("条件被推翻");
  expect(c.querySelector(".sb").textContent).not.toMatch(/^关口清单已放行$/);
  expect(c.textContent).toContain("经理甲");
  expect(releaseBtn(c)).toBeUndefined();
  act(() => root.unmount()); el.remove();
  c = await mount(<GateChecklist code="BANK-A" checks={CHECKS(true, true)} released={rel} />);
  expect(c.querySelector(".sb").textContent).toContain("已放行");
  expect(c.textContent).not.toContain("条件被推翻");
});

const PRE = {
  defined: true, product: "SOC", need_by: "2027-03-01",
  chapters: [
    { chapter: "SOC.D4.ch1", status: "blocked" }, { chapter: "SOC.D4.ch2", status: "weak" },
    { chapter: "SOC.D4.ch3", status: "writable" }, { chapter: "SOC.D5.ch1", status: "weak" },
  ],
  gaps: [
    { key: "g1", chapters: ["SOC.D4.ch1"], pushed: true, route: "collect", state: "open", need_by: "2027-02-10" },
    { key: "g2", chapters: ["SOC.D4.ch2"], pushed: true, route: "extract", state: "open", need_by: "2027-02-20" },
  ],
};

test("热力格三色一色一义；行名不上内部编号；只列需要顾问动手的补齐卡", async () => {
  const colors = Object.values(HEAT).map(([c]) => c);
  expect(new Set(colors).size).toBe(3);
  expect(colors.every((c) => /^var\(--/.test(c))).toBe(true);
  const rows = heatRows(PRE);
  expect(rows.map((r) => r.name)).toEqual(["差距分析报告", "目标方案"]);
  expect(handCards(PRE).map((x) => [x.key, x.what])).toEqual([["SOC.D4.ch2", "补一句经验"], ["SOC.D5.ch1", "补一句经验或指定参考"]]);
  expect(fillTimeline(PRE).map((p) => p.kind)).toEqual(["fill", "fill", "draft"]);
  const c = await mount(<KbReadiness code="BANK-A" pre={PRE} />);
  const cells = [...c.querySelectorAll(".kr-cell")];
  expect(cells.length).toBe(4);
  for (const x of cells) expect(x.getAttribute("fill")).toBe(HEAT[x.dataset.status][0]);
  expect(c.textContent).not.toMatch(/D\d/);
  expect(c.querySelector('[aria-label="需要你动手的补齐"]').textContent).not.toContain("差距分析报告 · 第 1 章");   // 自动采集的不列
});

// ---- 总成 6.8 A1：准备度卡“去补齐”按角色分流 ----
test("去补齐：项目成员去投料箱预填挂载位置，知识专家/知识管理员去缺口与补齐那一条", async () => {
  const consultant = { roles: ["consultant"] };
  const expert = { roles: ["knowledge_expert"] };
  const admin = { roles: ["knowledge_admin"] };
  expect(fillLink({ gapId: 7, name: "目标方案 · 第 1 章" }, consultant)).toBe("/kb/intake?gap=7");
  expect(fillLink({ gapId: null, name: "目标方案 · 第 1 章" }, consultant)).toBe(`/kb/intake?topic=${encodeURIComponent("目标方案 · 第 1 章")}`);
  expect(fillLink({ gapId: 7, name: "x" }, expert)).toBe("/kb/gaps?gap=7&scope=all");
  expect(fillLink({ gapId: 7, name: "x" }, admin)).toBe("/kb/gaps?gap=7&scope=all");
  expect(fillLink({ gapId: null, name: "x" }, expert)).toBe("/kb/gaps");
  expect(fillLink({ gapId: 7, name: "x" }, { roles: ["consultant", "knowledge_expert"] })).toBe("/kb/gaps?gap=7&scope=all");
  const pre = { ...PRE, gaps: PRE.gaps.map((g, i) => ({ ...g, id: 11 + i })) };
  expect(handCards(pre).map((x) => x.gapId)).toEqual([12, null]);
  const c = await mount(<KbReadiness code="BANK-A" pre={pre} user={consultant} />);
  const a = c.querySelector('[data-key="SOC.D4.ch2"] a');
  expect(a.textContent).toBe("→ 去补齐");
  expect(a.getAttribute("href")).toBe("/kb/intake?gap=12");
});

// ---- 全景页：缺口三去向切换后环与清单同步 ----
const PROJECT = { code: "BANK-A", industry: "银行", phase_name: "立项", service: "SOC 运营体系设计", depth: "standard" };
function facts(status, reason = "") {
  const group = status === "gap_na" ? "confirmed" : "gap";
  const fld = { key: "risks.risks", label: "已知风险", group, value: "", status, status_name: status, reason,
    source_type: status === "gap_na" ? "consultant" : "", source_name: "", source_ref: reason, revision: status === "gap" ? 0 : 1, readonly: false };
  const counts = { confirmed: 0, pending: 0, gap: 0 };
  counts[group] = 1;
  return { strict: false, dimensions: [{ key: "risks", name: "风险假设", readonly: false, counts, total: 1, fields: [fld] }], totals: counts, inconsistencies: [] };
}
function gate(status) {
  const met = status !== "gap";
  return { checks: CHECKS(met, true), ready: met, released: null, allowed_actions: met ? ["release"] : [], blocked_reason: met ? "" : "清单还有未满足项",
    items: [{ kind: "gap", key: "risks.risks", disposition: met ? status : "", class: "A", class_name: "内部能定" }] };
}

test("缺口选“不需要”须写理由；切换后环与关口清单同步刷新", async () => {
  let cur = "gap";
  stub.project = async () => PROJECT;
  stub.projectFacts = async () => facts(cur, cur === "gap_na" ? "本项目不涉及" : "");
  stub.gate0 = vi.fn(async () => gate(cur));
  stub.kbPrecheck = async () => ({ defined: false });
  stub.members = async () => [{ username: "pm1", display_name: "项目经理甲", project_role: "manager" }];
  stub.saveFact = vi.fn(async (code, key, body) => { cur = body.status; return {}; });
  const c = await mount(<ProjectFactsPage code="BANK-A" />);
  expect(c.querySelectorAll('.fx-seg[data-group="gap"]').length).toBe(1);
  expect(c.querySelector('[data-check="gaps"]').dataset.met).toBe("0");
  expect(releaseBtn(c).disabled).toBe(true);
  expect(c.querySelector('[aria-label="团队摘要"]').textContent).toContain("项目经理甲");
  expect(c.querySelector('[data-key="risks.risks"]').textContent).toContain("A 内部能定");
  const btn = (t) => [...c.querySelectorAll('[data-key="risks.risks"] button')].find((b) => b.textContent === t);
  await act(async () => { btn("不需要").click(); });
  expect(btn("标为不适用").disabled).toBe(true);            // 没写理由不能确定
  const inp = c.querySelector('[data-key="risks.risks"] input');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(inp, "本项目不涉及");
    inp.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { btn("标为不适用").click(); });
  await flush();
  expect(stub.saveFact).toHaveBeenCalledWith("BANK-A", "risks.risks", { status: "gap_na", reason: "本项目不涉及" }, 0);
  expect(c.querySelectorAll('.fx-seg[data-group="gap"]').length).toBe(0);
  expect(c.querySelectorAll('.fx-seg[data-group="confirmed"]').length).toBe(1);
  expect(c.querySelector('[data-check="gaps"]').dataset.met).toBe("1");
  expect(releaseBtn(c).disabled).toBe(false);
  expect(c.querySelector('[data-key="risks.risks"]').textContent).toContain("理由：本项目不涉及");
  // 切回“问客户”：环回到缺口段，清单仍满足
  await act(async () => { btn("问客户").click(); });
  await flush();
  expect(stub.saveFact).toHaveBeenLastCalledWith("BANK-A", "risks.risks", { status: "gap_client" }, 1);
  expect(c.querySelectorAll('.fx-seg[data-group="gap"]').length).toBe(1);
  expect(c.querySelector('[data-check="gaps"]').dataset.met).toBe("1");
});

test("新组件源码无硬编码颜色", () => {
  for (const f of ["components/GateChecklist.jsx", "components/KbReadiness.jsx", "gate0.js"]) {
    const src = readFileSync(join(process.cwd(), "src", f), "utf8");
    expect(src).not.toMatch(/#[0-9a-fA-F]{3,8}\b|rgba?\(/);
  }
});
