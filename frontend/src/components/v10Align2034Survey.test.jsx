// issue 2034（v10 对齐第 4 步）：核对表第 15 页 p59-survey-prep、第 16 页 p59-onsite 的 A 类差异逐条转前端测试。接口打桩，只用虚拟客户 BANK-A
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};
const calls = [];
const hang = () => new Promise(() => {});
const pick = (k) => (...a) => { calls.push([k, ...a]); return (stub[k] || hang)(...a); };
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (k === "research" ? new Proxy({}, { get: (__, r) => pick(`research.${r}`) }) : pick(k)) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "c1", displayName: "许晴", roles: ["consultant"] }, logout: async () => {} }),
}));
const { PrepPage } = await import("../pages/PrepPage.jsx");
const { default: EvidenceMap } = await import("./EvidenceMap.jsx");
const { OnsiteRunPage } = await import("../pages/StepPages2.jsx");
const { ResearchOverview } = await import("./OnsiteResearch.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el, loc;
function Loc() { loc = useLocation(); return null; }
const tick = async () => { await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
async function render(node, path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}<Loc /></MemoryRouter>); });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; calls.length = 0; });
const tabs = (c) => [...c.querySelectorAll('[role="tab"]')];
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.trim().startsWith(t));
const hrefOf = (c, t) => [...c.querySelectorAll("a")].find((a) => a.textContent.includes(t))?.getAttribute("href");
const heads = (c) => [...c.querySelectorAll("h2,h3")].map((h) => h.textContent);
const click = async (b) => { await act(async () => { b.click(); }); await tick(); };

const PROJECT = { code: "BANK-A", industry: "银行", service: "数据安全咨询", phase_name: "调研", phase: 1, tier: "standard", week: 3,
  next_milestone: "现场访谈", depth: "standard", deliverables: [], confirmations: [] };
const STATES = (n) => [["todo", "待获取"], ["answered", "已答未证"], ["proven", "已证实"], ["conflict", "有冲突"], ["followup", "待追问"]]
  .map(([key, name]) => ({ key, name, n: n[key] || 0 }));
const cell = (dept, role, ways) => ({ dept, role, ways });
const MAP = {
  departments: ["信息科技部", "审计部"],
  rows: [
    { control: "ORG-1", domain: "组织", questions: 2, na: false, na_reason: "", state: "proven", check: "",
      cells: [cell("信息科技部", "lead", ["问", "谈"]), cell("审计部", "witness", ["问"])] },
  ],
  states: STATES({ proven: 1 }),
  summary: { rows: 1, gaps: 0, few_depts: 0, na: 0 },
};

function prepBase() {
  stub.project = async () => PROJECT;
  stub.members = async () => [];
  stub.prepMap = async () => MAP;
  stub.interviewOutline = async () => ({ counts: { roles: 0, derived: 0 }, cards: [] });
  stub.interviewSaved = async () => null;
  stub.interviewInputs = async () => ({ people: [], window: { start: "", end: "" }, blackout: [] });
}

test("AC-p59-survey-prep-01 · A-15-1 / A-15-4：调研准备页头标题“调研准备”，页签可见文字正好是 v10 五个名（形态挪到 title），提纲与观察表合成一个页签", async () => {
  prepBase();
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=map");
  expect(c.querySelector("h1").textContent.trim()).toBe("调研准备");
  expect(tabs(c).map((b) => b.textContent.trim())).toEqual(["信息源地图", "问卷", "提纲与观察表", "日程", "发放"]);
  expect(tabs(c)[0].getAttribute("title")).toBe("表格");
});

test("A-15-4：旧地址 ?tab=outline / obsl / observe 都直达“提纲与观察表”，页签里提纲与观察清单两块都在", async () => {
  for (const t of ["outline", "obsl", "observe", "guide"]) {
    prepBase();
    const c = await render(<PrepPage code="BANK-A" />, `/project/BANK-A/n2-prep?tab=${t}`);
    const on = tabs(c).find((b) => b.getAttribute("aria-selected") === "true");
    expect(on.textContent.trim()).toBe("提纲与观察表");
    expect(c.querySelector('[aria-label="观察清单区"]')).toBeTruthy();
    act(() => root.unmount()); el.remove();
  }
  el = document.body.appendChild(document.createElement("div"));
  root = createRoot(el);
});

test("A-15-2 / A-15-5：信息源地图有“调研包流水线”（五步真图）与“取证计划”两个区块", async () => {
  stub.prepMap = async () => MAP;
  const c = await render(<EvidenceMap code="BANK-A" base="/project/BANK-A" />, "/project/BANK-A/n2-prep");
  expect(heads(c)).toEqual(expect.arrayContaining(["调研包流水线", "取证计划"]));
  const chart = c.querySelector('[aria-label="调研包流水线"] svg.ch[role="img"]');
  expect(chart.getAttribute("aria-label")).toContain("来源 全景组织架构 2 部门");
  expect(chart.querySelectorAll("circle")).toHaveLength(5);
  expect(c.querySelector('[aria-label="取证计划"]').textContent).toContain("已证实");
});

test("A-15-3：分工 | 取证方式切换；取证方式下格子只读", async () => {
  stub.prepMap = async () => MAP;
  const c = await render(<EvidenceMap code="BANK-A" base="/project/BANK-A" />, "/project/BANK-A/n2-prep");
  const seg = c.querySelector(".u-seg");
  expect([...seg.querySelectorAll("button")].map((b) => b.textContent)).toEqual(["分工", "取证方式"]);
  const cb = () => c.querySelector("button.mx-cb");
  expect(cb().textContent).toBe("主责问谈");
  await click(btn(seg, "取证方式"));
  expect(cb().textContent).toBe("问谈");
  expect(cb().disabled).toBe(true);
});

test("A-15-6 / A-15-7：查看我的改动、一键恢复 Agent 版本、+ 部门；项目全景 › 组织架构 链到项目全景", async () => {
  stub.prepMap = async () => MAP;
  const c = await render(<EvidenceMap code="BANK-A" base="/project/BANK-A" />, "/project/BANK-A/n2-prep");
  expect(btn(c, "查看我的改动")).toBeTruthy();
  expect(btn(c, "一键恢复 Agent 版本")).toBeTruthy();
  expect(hrefOf(c, "+ 部门")).toBe("/project/BANK-A/p0-facts");
  expect(hrefOf(c, "项目全景 › 组织架构")).toBe("/project/BANK-A/p0-facts");
});

const PTS = { total: 2, pending: 2, groups: [
  { checkpoint: "ORG.01", points: [{ id: 1, code: "I-01", statement: "季度扫描", evidence_state: "said", evidence_state_name: "有说法", rev: 0 }] },
  { checkpoint: "RSK.01", points: [{ id: 2, code: "I-02", statement: "有评估", evidence_state: "conflict", evidence_state_name: "矛盾", rev: 0 }] }] };
const MX = {
  columns: [{ key: "survey", name: "问卷" }, { key: "observe", name: "观察" }, { key: "docs", name: "资料" }],
  rows: [{ checkpoint: "ORG.01", state: "said", state_name: "已答未证", open_asks: 0, waived: false,
    cells: ["survey", "observe", "docs"].map((source) => ({ source, state: "none", state_name: "", pending: false, manual: false })) }],
  counts: { none: 3, said: 0, evidenced: 0, verified: 0, conflict: 0 },
  coverage: { total: 1, verified: 0, ratio: 0, threshold: 0.8, untouched: [], waived: [] },
};
function onsiteBase() {
  stub.project = async () => PROJECT;
  stub.evidences = async () => [];
  stub["research.points"] = async () => PTS;
  stub["research.matrix"] = async () => MX;
  stub["research.sessions"] = async () => ({ sessions: [
    { id: 1, seq: 1, day: "2027-03-09", dept: "信息科技部", status: "confirmed", status_name: "已确认" },
    { id: 2, seq: 2, day: "2027-03-10", dept: "风险管理部", status: "planned", status_name: "未开始" }] });
  stub["research.asks"] = async () => ({ asks: [] });
  stub["research.daily"] = async () => ({ day: "2027-03-09", sessions: 1, points: { confirmed: 0, edited: 0, deleted: 0 }, verified: 0, total: 1,
    conflicts: 0, untouched: 1, new_asks: 0, new_receivables: 0, next_day: "", next_sessions: 0, text: "" });
}

test("A-16-1：现场调研页头“现场调研”，页签 总览 · 场次 · 回收", async () => {
  onsiteBase();
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  expect(c.querySelector("h1").textContent).toContain("现场调研");
  expect(tabs(c).map((b) => b.textContent)).toEqual(["总览", "场次", "回收"]);
});

test("A-16-4：页头动作 导出填写表、催办逾期、打开离线记录页 是真实动作", async () => {
  onsiteBase();
  stub.clientMaterialsXlsx = vi.fn(async () => {});
  stub.chaseMaterials = vi.fn(async () => ({}));
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  await click(btn(c, "导出填写表"));
  expect(stub.clientMaterialsXlsx).toHaveBeenCalledWith("BANK-A");
  await click(btn(c, "催办逾期"));
  expect(stub.chaseMaterials).toHaveBeenCalledWith("BANK-A");
  await click(btn(c, "打开离线记录页"));
  expect(loc.search).toContain("tab=sess");
});

test("A-16-2 / A-16-3：总览三区块 取证矩阵、场次完成、今日收工确认；矩阵表头与收工表头；域分组行带域名", async () => {
  onsiteBase();
  const c = await render(<ResearchOverview code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  expect(heads(c)).toEqual(expect.arrayContaining(["取证矩阵", "场次完成", "今日收工确认"]));
  const ths = [...c.querySelectorAll("table")].map((t) => [...t.querySelectorAll("th")].map((h) => h.textContent).join("|"));
  expect(ths).toContain("检查点|问卷|观察|资料|行状态");
  expect(ths).toContain("标签|要点|检查点|");
  expect(btn(c, "▾ ORG 组织与职责")).toBeTruthy();
  expect(c.querySelector('[aria-label="场次完成"]').textContent).toContain("1 / 2 已回录");
});

test("A-16-4：总览按钮与去向——认 / 改 / 删、全部认（N）、去确认、生成催办文本、回收页签、调研准备 › 日程、场次、中期材料 › 事实清单", async () => {
  onsiteBase();
  stub["research.point"] = vi.fn(async () => ({}));
  stub["research.confirmAll"] = vi.fn(async () => ({}));
  const c = await render(<ResearchOverview code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  const shut = c.querySelector('[aria-label="今日收工确认"]');
  await click(btn(shut, "认"));
  expect(stub["research.point"]).toHaveBeenCalledWith("BANK-A", 1, { rev: 0, action: "confirm" });
  expect(btn(shut, "改")).toBeTruthy();
  expect(btn(shut, "删")).toBeTruthy();
  expect(btn(shut, "去确认")).toBeTruthy();   // 矛盾要点去场次收工确认并排处理
  await click(btn(shut, "全部认（2）"));
  expect(stub["research.confirmAll"]).toHaveBeenCalledWith("BANK-A", null);
  expect(hrefOf(c, "去确认")).toBe("/project/BANK-A/n2-run?tab=sess&view=points");
  expect(hrefOf(c, "回收页签")).toBe("/project/BANK-A/n2-run?tab=collect");
  expect(hrefOf(c, "调研准备 › 日程")).toBe("/project/BANK-A/n2-prep?tab=cal");
  expect(hrefOf(shut, "中期材料 › 事实清单")).toBe("/project/BANK-A/n3-report?part=facts");
  expect([...c.querySelectorAll('[aria-label="场次完成"] a')].map((a) => a.getAttribute("href"))).toContain("/project/BANK-A/n2-run?tab=sess");
  await click(btn(c, "生成催办文本"));
  expect(loc.pathname + loc.search).toBe("/project/BANK-A/n2-run?tab=collect&v=ledger&f=over");
});
