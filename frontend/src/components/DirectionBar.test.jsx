// 六期 A129：关键方向条与抽屉（54-v4 n4-plan 目标方案页签）——方向逐个选、自定义、改选标需更新、未定进评审待决点；只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: DirectionBar } = await import("./DirectionBar.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const opt = (key, text) => ({ key, text, pros: `${text}好处`, cons: `${text}代价`, impact: { D5: `${text}测算`, D6: "", D7: `${text}任务` } });
const Q = [
  { id: 11, title: "牵头部门", status: "resolved", recommendation: "A", reason: "监管关注统筹", choice: "A", resolution: "选 A：风险部统筹",
    options: [opt("A", "风险部统筹"), opt("B", "科技部统筹")] },
  { id: 12, title: "分级与访问控制联动", status: "open", recommendation: "B", reason: "三个月见效", choice: "", resolution: "",
    options: [opt("A", "改造现有平台"), opt("B", "先管住三级以上"), opt("C", "管理措施先行")] },
];
const DIRS = [
  { no: 1, id: 11, title: "牵头部门", state: "decided", choice: "A", option: "风险部统筹", custom: "", candidates: ["风险部统筹", "科技部统筹"], recommendation: "A", stale: ["D5", "D7"] },
  { no: 2, id: 12, title: "分级与访问控制联动", state: "pending", choice: "", option: "", custom: "", candidates: ["改造现有平台", "先管住三级以上", "管理措施先行"], recommendation: "B", stale: [] },
];
const VIEW = {
  constraints: [{ source: "启动会回流", label: "预算", value: "分两年投入", pending: false }, { source: "中期汇报回流", label: "上线窗口", value: "", pending: true }],
  questions: Q, decided: [], job: { status: "", error: "" }, directions: DIRS,
  summary: { total: 2, decided: 1, pending: 1, stale: 1 }, review_points: [{ no: 2, id: 12, title: "分级与访问控制联动", candidates: [] }],
};
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.includes(t));
async function type(ta, v) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(ta), "value").set.call(ta, v);
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

test("方向条：每个方向一格，标已定 / 待定 / 需更新，未定方向进评审待决取舍点", async () => {
  stub.tradeoffs = async () => VIEW;
  const c = await render(<DirectionBar code="BANK-A" />);
  const bar = c.querySelector('[aria-label="关键方向"]').textContent;
  expect(bar).toContain("已定 1 / 2 方向");
  const d1 = c.querySelector('[aria-label="方向 1 牵头部门"]').textContent;
  expect(d1).toContain("已定 A");
  expect(d1).toContain("风险部统筹");
  expect(d1).toContain("需更新");
  const d2 = c.querySelector('[aria-label="方向 2 分级与访问控制联动"]').textContent;
  expect(d2).toContain("待客户定");
  expect(d2).toContain("候选 改造现有平台 / 先管住三级以上 / 管理措施先行");
  expect(bar).toContain("方向 1（目标方案、路线图）要按新取舍更新");
  const link = [...c.querySelectorAll("a")].find((a) => a.textContent.includes("待您决定的取舍点"));
  expect(link.getAttribute("href")).toBe("/project/BANK-A/n4-plan?part=slides");
});

test("抽屉：看客户约束与候选利弊影响；不选推荐须写理由再选定", async () => {
  stub.tradeoffs = async () => VIEW;
  const sent = [];
  stub.tradeoffChoose = async (code, id, body) => { sent.push([code, id, body]); return {}; };
  const c = await render(<DirectionBar code="BANK-A" />);
  await act(async () => c.querySelector('[aria-label="方向 2 分级与访问控制联动"]').click());
  const dlg = c.querySelector("dialog");
  expect(dlg.getAttribute("aria-label")).toBe("方向 2 · 分级与访问控制联动");
  expect(dlg.querySelector('[aria-label="客户约束"]').textContent).toContain("预算：分两年投入");
  expect(dlg.querySelector('[aria-label="客户约束"]').textContent).toContain("上线窗口：待定");
  const a = dlg.querySelector('[aria-label="候选 A"]').textContent;
  expect(a).toContain("改造现有平台好处");
  expect(a).toContain("目标方案：改造现有平台测算");
  expect(a).toContain("路线图：改造现有平台任务");
  expect(dlg.querySelector('[aria-label="候选 B"]').textContent).toContain("推荐");
  await act(async () => btn(dlg.querySelector('[aria-label="候选 A"]'), "选这个").click());
  expect(btn(dlg, "选定").disabled).toBe(true);
  await type(dlg.querySelector('textarea[aria-label="一句理由"]'), "客户坚持用现有平台");
  await act(async () => btn(dlg, "选定").click());
  expect(sent).toEqual([["BANK-A", 12, { choice: "A", reason: "客户坚持用现有平台", change: false }]]);
  expect(c.querySelector("dialog")).toBeNull();
  expect(c.textContent).toContain("方向 2 已定");
});

test("自定义方案：不选候选、写方案；已定方向改选带 change", async () => {
  stub.tradeoffs = async () => VIEW;
  const sent = [];
  stub.tradeoffChoose = async (code, id, body) => { sent.push([id, body]); return {}; };
  stub.tradeoffCustomAssess = async () => IN_SCOPE;
  const c = await render(<DirectionBar code="BANK-A" />);
  await act(async () => c.querySelector('[aria-label="方向 1 牵头部门"]').click());
  let dlg = c.querySelector("dialog");
  expect(dlg.querySelector('[aria-label="候选 A"]').textContent).toContain("已选");
  expect(btn(dlg, "带到评审会")).toBeUndefined();                         // 已定的不再带到评审会
  await act(async () => btn(dlg, "自定义").click());
  await type(dlg.querySelector('textarea[aria-label="自定义方案"]'), "风险部统筹、科技部设专岗执行");
  await act(async () => btn(dlg, "请 Agent 初评").click());          // issue 1273：改成自定义同样先初评
  await act(async () => btn(dlg, "改选").click());
  expect(sent).toEqual([[11, { choice: "", reason: "风险部统筹、科技部设专岗执行", change: true }]]);
  expect(c.textContent).toContain("已标“需更新”");
  await act(async () => c.querySelector('[aria-label="方向 2 分级与访问控制联动"]').click());
  dlg = c.querySelector("dialog");
  expect([...dlg.querySelectorAll("a")].some((x) => x.textContent.includes("记为变更"))).toBe(false);   // issue 1229：就地登记，不跳页
  await act(async () => btn(dlg, "带到评审会让客户定").click());
  expect(c.querySelector("dialog")).toBeNull();
  expect(c.textContent).toContain("已列入方案评审材料“待您决定的取舍点”");
});

test("issue 1229：客户定制要求就地“记为变更”——抽屉内填表登记进变更登记册，不跳页", async () => {
  stub.tradeoffs = async () => VIEW;
  const sent = [];
  stub.registerChange = async (code, body) => { sent.push([code, body]); return { id: 3, reg_code: "BG-03" }; };
  const c = await render(<DirectionBar code="BANK-A" />);
  await act(async () => c.querySelector('[aria-label="方向 2 分级与访问控制联动"]').click());
  const dlg = c.querySelector("dialog");
  expect(dlg.querySelector('form[aria-label="记为变更"]')).toBeNull();
  await act(async () => btn(dlg, "记为变更").click());
  const f = dlg.querySelector('form[aria-label="记为变更"]');
  expect(f.textContent).toContain("来源：方案取舍 · 方向 2");
  expect(btn(f, "提交项目经理审批").disabled).toBe(true);
  expect(btn(f, "人日")).toBeUndefined();                                // 去人日：影响只记工期与交付件
  await act(async () => btn(f, "客户额外需求").click());
  await type(f.querySelector('textarea[aria-label="变更说明"]'), "客户要求顺带出考核办法");
  await type(f.querySelector('input[aria-label="工期影响"]'), "6");
  await type(f.querySelector('input[aria-label="新增交付件"]'), "考核办法、值班手册");
  await act(async () => f.querySelector('input[type="checkbox"]').click());
  await act(async () => btn(f, "提交项目经理审批").click());
  expect(sent).toEqual([["BANK-A", { request: "客户要求顺带出考核办法", kind: "extra", origin: "方案取舍 · 方向 2", duration_days: 6,
    deliverables_add: ["考核办法", "值班手册"], deliverables_remove: [], commercial: true }]]);
  expect(c.querySelector("dialog")).toBeNull();
  expect(c.textContent).toContain("已记为变更 BG-03");
});

test("还没有方向时请 Agent 出题；取数失败给重试", async () => {
  stub.tradeoffs = async () => ({ ...VIEW, questions: [], directions: [], summary: { total: 0, decided: 0, pending: 0, stale: 0 } });
  let called = 0;
  stub.tradeoffsGenerate = async () => { called += 1; return { job_id: 1 }; };
  const c = await render(<DirectionBar code="BANK-A" />);
  expect(c.textContent).toContain("还没有关键方向");
  await act(async () => btn(c, "请 Agent 出题").click());
  expect(called).toBe(1);
  act(() => root.unmount()); el.remove();
  stub.tradeoffs = async () => { throw new Error("x"); };
  const c2 = await render(<DirectionBar code="BANK-A" />);
  expect(c2.textContent).toContain("重试");
});

test("单 1232 客户自定义方案（54-v4 MD.custom）：说明“候选只是起点”，写方案后作为第 N+1 个选项加入并选定", async () => {
  stub.tradeoffs = async () => VIEW;
  const sent = [];
  stub.tradeoffCustomAssess = async () => IN_SCOPE;
  stub.tradeoffChoose = async (code, id, body) => { sent.push([id, body]); return {}; };
  const c = await render(<DirectionBar code="BANK-A" />);
  await act(async () => c.querySelector('[aria-label="方向 2 分级与访问控制联动"]').click());
  const dlg = c.querySelector("dialog");
  await act(async () => btn(dlg, "自定义").click());
  const box = dlg.querySelector('[aria-label="客户自定义方案"]');
  expect(box.textContent).toContain("候选只是起点");
  expect(box.textContent).toContain("超出合同范围的走“记为变更”");
  const add = btn(box, "作为第 4 个选项加入");
  expect(add.disabled).toBe(true);
  await type(box.querySelector('textarea[aria-label="自定义方案"]'), "集中管控，两家分行保留本地审批，过渡期 6 个月");
  expect(btn(box, "作为第 4 个选项加入").disabled).toBe(true);     // issue 1273：先出 Agent 初评
  await act(async () => btn(box, "请 Agent 初评").click());
  await act(async () => btn(box, "作为第 4 个选项加入").click());
  expect(sent).toEqual([[12, { choice: "", reason: "集中管控，两家分行保留本地审批，过渡期 6 个月", change: false }]]);
});

const IN_SCOPE = { id: 12, feasible: "yes", feasible_name: "可行", effort_days: 3, duration_days: 0, in_scope: true, need_change: false,
  reason: "过渡期在合同周期内", line: "可行；人日 +3，在合同范围内，不需变更单。", change: null };
const OUT = { id: 12, feasible: "conditional", feasible_name: "有条件可行", effort_days: 12, duration_days: 20, in_scope: false,
  need_change: true, reason: "分行本地审批需另建流程", line: "有条件可行；人日 +12，超出合同范围基线，需记为变更（变更单）。",
  change: { request: "方向 2 自定义方案：分行自建审批平台", kind: "scope", duration_days: 20, commercial: true } };

async function openCustom(c) {
  await act(async () => c.querySelector('[aria-label="方向 2 分级与访问控制联动"]').click());
  const dlg = c.querySelector("dialog");
  await act(async () => btn(dlg, "自定义").click());
  return dlg;
}

test("issue 1273 自定义方案 Agent 初评：在范围内显示可行与人日，改了方案要重评", async () => {
  stub.tradeoffs = async () => VIEW;
  const asked = [];
  stub.tradeoffCustomAssess = async (code, id, text) => { asked.push([code, id, text]); return IN_SCOPE; };
  const c = await render(<DirectionBar code="BANK-A" />);
  const dlg = await openCustom(c);
  const box = dlg.querySelector('[aria-label="客户自定义方案"]');
  expect(box.textContent).toContain("Agent 评估与合同、现状的差距与成本");
  await type(box.querySelector('textarea[aria-label="自定义方案"]'), "集中管控，过渡期 6 个月");
  await act(async () => btn(box, "请 Agent 初评").click());
  expect(asked).toEqual([["BANK-A", 12, "集中管控，过渡期 6 个月"]]);
  const note = box.querySelector('[aria-label="Agent 初评"]');
  expect(note.textContent).toContain("Agent 初评：可行；人日 +3，在合同范围内，不需变更单。");
  expect(btn(note, "记为变更")).toBeUndefined();
  expect(btn(box, "作为第 4 个选项加入").disabled).toBe(false);
  await type(box.querySelector('textarea[aria-label="自定义方案"]'), "集中管控，过渡期 9 个月");
  expect(box.querySelector('[aria-label="Agent 初评"]')).toBeNull();
  expect(btn(box, "作为第 4 个选项加入").disabled).toBe(true);
});

test("issue 1273 初评超出范围：一键转“记为变更”，预填说明、类型、工期与超合同", async () => {
  stub.tradeoffs = async () => VIEW;
  stub.tradeoffCustomAssess = async () => OUT;
  const reg = [];
  stub.registerChange = async (code, body) => { reg.push(body); return { reg_code: "BG-07" }; };
  const c = await render(<DirectionBar code="BANK-A" />);
  const dlg = await openCustom(c);
  const box = dlg.querySelector('[aria-label="客户自定义方案"]');
  await type(box.querySelector('textarea[aria-label="自定义方案"]'), "分行自建审批平台");
  await act(async () => btn(box, "请 Agent 初评").click());
  expect(box.textContent).toContain("超出合同范围基线，需记为变更（变更单）");
  await act(async () => btn(box, "超出范围 → 记为变更").click());
  const form = dlg.querySelector('form[aria-label="记为变更"]');
  expect(form.querySelector('textarea[aria-label="变更说明"]').value).toBe("方向 2 自定义方案：分行自建审批平台");
  expect(form.querySelector('input[aria-label="工期影响"]').value).toBe("20");
  await act(async () => btn(form, "提交项目经理审批").click());
  expect(reg).toEqual([{ request: "方向 2 自定义方案：分行自建审批平台", kind: "scope", origin: "方案取舍 · 方向 2",
    duration_days: 20, deliverables_add: [], deliverables_remove: [], commercial: true }]);
});

test("issue 1273 初评不可用：说明原因，仍可先加入", async () => {
  stub.tradeoffs = async () => VIEW;
  stub.tradeoffCustomAssess = async () => { throw new Error("Agent 初评暂时不可用，请稍后再评"); };
  const c = await render(<DirectionBar code="BANK-A" />);
  const dlg = await openCustom(c);
  const box = dlg.querySelector('[aria-label="客户自定义方案"]');
  await type(box.querySelector('textarea[aria-label="自定义方案"]'), "集中管控");
  await act(async () => btn(box, "请 Agent 初评").click());
  expect(box.querySelector('[role="alert"]').textContent).toContain("可先加入，项目经理判定时再核范围");
  expect(btn(box, "作为第 4 个选项加入").disabled).toBe(false);
});
