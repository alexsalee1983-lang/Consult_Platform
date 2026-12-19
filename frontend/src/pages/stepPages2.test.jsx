// 六期 #1147 第二批：现场访谈 › 回收、验证（深度交付），中期汇报 › 报告 替换占位页。接口打桩，只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};   // 未填的接口一直挂起
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (k === "research" || k === "collect"   // issue 1595 / 1505：子接口 api.research.*、api.collect.*，未填的一直挂起
    ? new Proxy({}, { get: (__, j) => (...a) => (stub[k]?.[j] || (() => new Promise(() => {})))(...a) })
    : (...a) => (stub[k] || (() => new Promise(() => {})))(...a)) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "c1", displayName: "许晴", roles: ["consultant"] }, logout: async () => {} }),
}));
vi.mock("./Deliverable.jsx", () => ({ default: ({ dcode }) => <div aria-label="交付件工作台">{dcode}</div> }));
vi.mock("../components/OnsiteResearch.jsx", () => ({
  SessionsTab: ({ code }) => <div aria-label="场次页签">{code}</div>,
  ResearchOverview: () => <div aria-label="取证矩阵主图" />,
}));
const { ReportPage, OnsiteRunPage, parseSample, backSegments } = await import("./StepPages2.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const tab = (c, t) => [...c.querySelectorAll('[role="tab"]')].find((b) => b.textContent === t);
const click = async (b) => { await act(async () => { b.click(); }); await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
const PROJECT = { code: "BANK-A", industry: "银行", service: "数据安全咨询", phase_name: "调研", phase: 1, tier: "standard", week: 4,
  next_milestone: "中期汇报", depth: "standard", deliverables: [{ code: "D4", title: "差距分析报告", status: "drafting" }], confirmations: [] };
const EVS = [
  { code: "E-01", kind: "document", title: "数据安全管理制度", status: "ready", created_at: "2026-12-20T00:00:00" },
  { code: "E-02", kind: "interview", title: "访谈 · 科技部", interviewee_role: "科技部负责人", status: "ready", created_at: "2026-12-21T00:00:00" },
  { code: "E-03", kind: "observation", title: "抽样 · 生产取数审批 · SMP-01～08", status: "ready", created_at: "2026-12-22T00:00:00" },
  { code: "E-04", kind: "observation", title: "机房巡查", status: "ready", created_at: "2026-12-22T00:00:00" },
];
const DAILY = { missing: { items: [{ name: "第三方共享协议清单", provider: "风险部", due_on: "2027-01-05", overdue: true }] } };


test("报告：工作台嵌差距分析报告；判定例外、专家审阅页签；专家意见只列专家来源", async () => {
  stub.project = async () => PROJECT;
  stub.comments = async () => ({ items: [
    { key: "x1", source: "expert", seq: 3, text: "3.1 牵头部门表述需更新", status: "open" },
    { key: "x2", source: "client", seq: 2, text: "客户批注", status: "open" },
    { key: "x3", source: "expert", seq: null, text: "全文口径统一", status: "adopted" },
  ] });
  const c = await render(<ReportPage code="BANK-A" />, "/project/BANK-A/n3-report");
  expect([...c.querySelectorAll('[role="tab"]')].map((b) => b.textContent)).toEqual(["工作台", "判定例外", "专家审阅"]);
  expect(c.querySelector('[aria-label="交付件工作台"]').textContent).toBe("D4");
  await click(tab(c, "专家审阅"));
  const ex = c.querySelector('[aria-label="专家审阅"]').textContent;
  expect(ex).toContain("牵头部门");
  expect(ex).toContain("待处理 1");
  expect(ex).not.toContain("客户批注");
  const go = [...c.querySelectorAll("button")].find((b) => b.textContent === "去工作台逐条处理");
  await click(go);
  expect(c.querySelector('[aria-label="交付件工作台"]')).toBeTruthy();
  await click(tab(c, "判定例外"));
  expect(c.textContent).toContain("只看需你看的例外");
});

test("报告：本项目没有差距分析报告时给空态，不出页签", async () => {
  stub.project = async () => ({ ...PROJECT, deliverables: [{ code: "D4", title: "差距分析报告", status: "drafting", dropped: "2026-12-01" }] });
  const c = await render(<ReportPage code="BANK-A" />, "/project/BANK-A/n3-report");
  expect(c.textContent).toContain("本项目没有这份报告");
  expect(c.querySelector('[role="tab"]')).toBeNull();
});


test("单 1232 回收分段：已回收 / 未到期 / 逾期", () => {
  expect(backSegments(3, [{ overdue: true }, { overdue: false }]).map((x) => x.value)).toEqual([3, 1, 1]);
});

// ---- issue 1595（A238）：现场调研 一页三页签 总览 · 场次 · 回收（总成 5.13.3、5.15；演示 v10 p59-onsite） ----
const tabsOf = (c) => [...c.querySelectorAll('[role="tab"]')].map((b) => b.textContent);
const RS = { sessions: [
  { id: 1, day: "2026-12-17", status: "planned", receivables: 2 },
  { id: 2, day: "2026-12-17", status: "live", receivables: 1 },
  { id: 3, day: "2026-12-16", status: "confirmed", receivables: 0 }] };
const stubResearch = () => {
  stub.research = { sessions: async () => RS, asks: async () => ({ asks: [{ id: 1 }, { id: 2 }, { id: 3 }] }),
    daily: async () => ({ day: "2026-12-17", sessions: 2 }) };
};

test("issue 1595：现场调研三页签 总览 · 场次 · 回收，默认场次；无驻场日报、调研助手、访谈记录旧页签", async () => {
  stub.project = async () => PROJECT;
  stub.evidences = async () => EVS;
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run");
  expect(c.querySelector("h1").textContent).toContain("现场调研");
  expect(tabsOf(c)).toEqual(["总览", "场次", "回收与汇总"]);
  expect(tab(c, "场次").getAttribute("aria-selected")).toBe("true");
  expect(c.querySelector('[aria-label="场次页签"]')).toBeTruthy();
  expect(c.textContent).not.toContain("驻场日报");
  expect(c.textContent).not.toContain("调研助手");
});

test("issue 1595：总览 主图取证矩阵，原六块收成一行数字链接（今日场次 · 未闭合追问 · 应收待导入）", async () => {
  stub.project = async () => PROJECT;
  stub.evidences = async () => EVS;
  stubResearch();
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  expect(c.querySelector('[aria-label="取证矩阵主图"]')).toBeTruthy();
  expect(c.querySelector('[aria-label="现场总览"]')).toBeNull();   // 旧六块下线
  const line = c.querySelector('[aria-label="现场调研数字"]');
  expect(line.textContent.replace(/\s+/g, "")).toContain("今日场次2");
  expect(line.textContent.replace(/\s+/g, "")).toContain("未闭合追问3");
  expect(line.textContent.replace(/\s+/g, "")).toContain("应收待导入3份");
  const hrefs = [...line.querySelectorAll("a")].map((a) => a.getAttribute("href"));
  expect(hrefs).toEqual(["/project/BANK-A/n2-run?tab=sess", "/project/BANK-A/n2-run?tab=collect", "/project/BANK-A/n2-run?tab=collect"]);
  expect(c.textContent).not.toContain("驻场日报");
});

// ---- issue 1505（E4）：回收与汇总 hero 四环 + 到货曲线 + 投放区；页签 台账 / 问卷汇总 / 访谈汇总 / 观察汇总 / 追问清单；回收完成关口 ----
const SUM = {
  rings: [{ key: "materials", name: "资料", total: 10, done: 6, ratio: 0.6 }, { key: "survey", name: "问卷", total: 4, done: 4, ratio: 1 },
    { key: "interview", name: "访谈记录", total: 5, done: 2, ratio: 0.4 }, { key: "observe", name: "观察记录", total: 2, done: 1, ratio: 0.5 }],
  curve: [{ day: "2026-12-15", materials: 3, survey: 1, interview: 0, observe: 0, total: 4 },
    { day: "2026-12-17", materials: 6, survey: 4, interview: 2, observe: 1, total: 13 }],
  gate: { name: "回收完成", ok: false, conditions: [
    { key: "materials", label: "资料收齐（剩余项标替代 / 不适用）", ok: false, missing: ["必需资料还有 4 项未回收"] },
    { key: "survey", label: "问卷全部回收或已陪填", ok: true, missing: [] },
    { key: "sessions", label: "场次记录全部同步（已收尾、要点无待确认）", ok: false, missing: ["还有 3 场未同步"] },
    { key: "asks", label: "追问清单无未闭合（可标放弃 / 转后补）", ok: false, missing: ["还有 2 条追问未闭合"] },
    { key: "conflicts", label: "无未处置的“有冲突”检查点", ok: true, missing: [] },
    { key: "coverage", label: "取证覆盖率达标", ok: true, missing: [] }] },
  asks: [{ id: 1 }, { id: 2 }], asks_closed: 5,
};
const DIG = {
  survey: { radar: [{ control: "组织", avg: 3, n: 2 }, { control: "分级", avg: 1, n: 2 }, { control: "日志", avg: 4.5, n: 2 }],
    conflicts: [{ qid: "Q-03", control: "分级" }], unanswered: [{ qid: "Q-07", control: "日志", dept: "科技部" }] },
  interview: [{ checkpoint: "风险评估", points: [{ code: "P-1", statement: "年度评估未覆盖处理活动", dept: "风险部", state: "conflict", state_name: "矛盾", status: "confirmed", leads: 0 }] }],
  observe: [{ checkpoint: "机房门禁", counts: { meets: 4, partly: 1, fails: 0, not_seen: 2 } }],
  result_names: { meets: "符合", partly: "部分", fails: "不符", not_seen: "未看到" },
};
const stubCollect = () => {
  stub.project = async () => PROJECT;
  stub.evidences = async () => EVS;
  stub.onsiteDaily = async () => DAILY;
  stub.postInterview = async () => ({ open: 0, kinds: [], questions: [], history: [] });
  stub.materials = async () => ({ items: [], counts: {}, required_open: 0, unlinked: [], overdue: 0, chases: [], refusal: "" });
  stub.collect = { summary: async () => SUM, digests: async () => DIG };
};
const subTab = (c, t) => [...c.querySelectorAll('[aria-label="回收与汇总页签"] [role="tab"]')].find((b) => b.textContent.startsWith(t));

test("issue 1505：hero 四环数与接口一致，到货曲线末点 = 四环已到之和；投放区复用统一导入面板", async () => {
  stubCollect();
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  const rings = c.querySelector('[aria-label="回收进度环"]');
  for (const r of SUM.rings) expect(rings.querySelector(`[aria-label="${r.name}回收"]`).textContent).toContain(`${r.done}/${r.total}`);
  const curve = c.querySelector('[aria-label="累积到货曲线"]');
  expect(curve.querySelectorAll("circle").length).toBe(2);
  expect(curve.textContent).toContain(`累计 ${SUM.rings.reduce((n, r) => n + r.done, 0)}`);
  const drop = c.querySelector('[aria-label="投放区"]');
  expect(drop.querySelector('[aria-label="资料回流"]')).toBeTruthy();
  await click([...drop.querySelectorAll("button")].find((b) => b.textContent.startsWith("导入文件夹")));
  expect(drop.querySelector('[aria-label="回收投放区"]')).toBeTruthy();   // 统一导入面板（ImportPanel）
});

test("issue 1505：页签 台账 / 问卷汇总 / 访谈汇总 / 观察汇总 / 追问清单，默认台账，切换只出对应内容", async () => {
  stubCollect();
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  const subs = [...c.querySelectorAll('[aria-label="回收与汇总页签"] [role="tab"]')].map((b) => b.textContent);
  expect(subs).toEqual(["台账", "问卷汇总", "访谈汇总", "观察汇总", "追问清单2"]);
  expect(subTab(c, "台账").getAttribute("aria-selected")).toBe("true");
  expect(c.querySelector('[aria-label="还缺的资料"]').textContent).toContain("第三方共享协议清单");
  expect(c.querySelector('[aria-label="客户资料"]').textContent).toContain("数据安全管理制度");
  expect(c.querySelector('[aria-label="访谈纪要与现场观察"]').textContent).toContain("机房巡查");
  expect(c.querySelector('[aria-label="追问清单"]')).toBeNull();
  await click(subTab(c, "问卷汇总"));
  expect(c.querySelector('[aria-label="还缺的资料"]')).toBeNull();
  expect(c.querySelector('[aria-label="问卷汇总雷达"]').querySelectorAll("line").length).toBe(3);
  expect(c.querySelector('[aria-label="矛盾项"]').textContent).toContain("Q-03");
  expect(c.querySelector('[aria-label="未答项"]').textContent).toContain("科技部");
  await click(subTab(c, "访谈汇总"));
  expect(c.querySelector('[aria-label="访谈汇总"]').textContent).toContain("年度评估未覆盖处理活动");
  await click(subTab(c, "观察汇总"));
  const obs = c.querySelector('[aria-label="观察汇总"]');
  expect([...obs.querySelectorAll("th")].map((t) => t.textContent)).toEqual(["检查点", "符合", "部分", "不符", "未看到"]);
  expect(obs.textContent).toContain("机房门禁");
  await click(subTab(c, "追问清单"));
  expect(c.querySelector('[aria-label="追问清单"]')).toBeTruthy();
  expect(c.querySelector('[aria-label="访谈后待确认"], [aria-label="追问清单"]')).toBeTruthy();
  expect(c.textContent).not.toContain("驻场日报");
});

test("issue 1505：回收完成关口逐条展示满足与否和差什么", async () => {
  stubCollect();
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  const g = c.querySelector('[aria-label="回收完成关口"]');
  expect(g.textContent).toContain("回收完成");
  expect(g.textContent).toContain("未满足 3 条");
  const items = [...g.querySelectorAll("li")];
  expect(items.length).toBe(6);
  for (const [i, cond] of SUM.gate.conditions.entries()) {
    expect(items[i].textContent).toContain(cond.label);
    expect(items[i].querySelector(".u-chip").textContent).toBe(cond.ok ? "满足" : "未满足");
    for (const m of cond.missing) expect(items[i].textContent).toContain(m);
  }
});

test("issue 1595：回收 严格保护只收摘要卡，纪要与观察不收", async () => {
  stub.project = async () => ({ ...PROJECT, tier: "strict" });
  stub.evidences = async () => [];
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  expect(c.textContent).toContain("严格保护不录纪要与观察");
  expect(c.querySelector('[aria-label="访谈纪要与现场观察"]')).toBeNull();
  expect(c.querySelector('[aria-label="资料回流"]')).toBeNull();
});

test("单 1232 / issue 1595 技术验证抽样（深度交付，回收页签）：拆出控制点、样本编号、初判；原文留存计数并提示", async () => {
  expect(parseSample("抽样 · 测试数据脱敏 · SMP-09～13 · 不符合")).toEqual({ control: "测试数据脱敏", ids: "SMP-09～13", verdict: "不符合" });
  expect(parseSample("抽样 · 分级标注 · SMP-20").verdict).toBe("");
  stub.project = async () => ({ ...PROJECT, depth: "deep" });
  stub.evidences = async () => [
    { code: "E-11", kind: "observation", title: "抽样 · 测试数据脱敏 · SMP-09～13 · 不符合", status: "ready", created_at: "2026-12-22T00:00:00" },
    { code: "E-12", kind: "observation", title: "抽样 · 外包账号回收 · SMP-14～19 · 符合", status: "ready", created_at: "2026-12-22T00:00:00" },
    { code: "E-13", kind: "document", title: "抽样配置导出", status: "parsed", created_at: "2026-12-22T00:00:00" },
  ];
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  expect(c.querySelector('[aria-label="抽样汇总"]').textContent).toContain("不符合 1");
  expect(c.querySelector('[aria-label="抽样汇总"]').textContent).toContain("原文留存 1");
  expect(c.textContent).toContain("有原文留存");
  const t = c.querySelector('[aria-label="抽样结果表"]');
  expect(t.querySelector(".c-r").textContent).toBe("不符合");
  expect(t.querySelector(".c-g").textContent).toBe("符合");
  expect(c.textContent).not.toMatch(/测评结论[^，。]*(为|：)/);
});


// issue 1687：追问清单“转交其他部门”（原条闭合、对新部门生成追问）与“已闭合追问”（演示 v10 P9H.xfer、P9H.folclosed）
test("issue 1687：转交其他部门只列别的在用部门，转交后刷新清单并提示新追问；已闭合追问列来源、闭合日期与方式", async () => {
  stubCollect();
  const sent = [];
  let open = [{ id: 7, code: "Z-07", kind_name: "追问", checkpoint: "CP-1", dept: "信息科技部", written: true, text: "评估结果如何进预算" }];
  stub.prepMap = async () => ({ departments: ["信息科技部", "风险管理部", "审计部"] });
  stub.research = {
    asks: async () => ({ asks: open }),
    asksDone: async () => ({ asks: [
      { id: 2, code: "Z-02", checkpoint: "CP-2", kind_name: "访谈会 · 需补证", dept: "审计部", status: "closed", reason: "下一场已问到", closed_at: "2026-12-12T08:00:00" },
      { id: 3, code: "Z-03", checkpoint: "CP-3", dept: "", status: "dropped", reason: "", closed_at: "2026-12-13T08:00:00" }] }),
    askTransfer: async (...a) => { sent.push(a); open = [{ ...open[0], id: 8, code: "Z-08", dept: a[2] }]; return { ask: { id: 8, code: "Z-08", dept: a[2] } }; },
  };
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  await click(subTab(c, "追问清单"));
  const box = c.querySelector('[aria-label="追问清单"]');
  await click([...box.querySelectorAll("button")].find((b) => b.textContent === "转交其他部门"));
  const dlg = box.querySelector('[aria-label="转交其他部门 · Z-07"]');
  expect([...dlg.querySelectorAll("option")].map((o) => o.textContent)).toEqual(["风险管理部", "审计部"]);
  await click([...dlg.querySelectorAll("button")].find((b) => b.textContent === "转交"));
  expect(sent[0]).toEqual(["BANK-A", 7, "风险管理部", ""]);
  expect(box.querySelector('[role="status"]').textContent).toContain("已转交 风险管理部，生成追问 Z-08");
  expect(box.querySelector("li").textContent).toContain("Z-08");
  await click([...box.querySelectorAll("button")].find((b) => b.textContent === "已闭合追问"));
  const done = box.querySelector('[aria-label="已闭合追问"]');
  expect(done.textContent).toContain("已闭合追问 · 2 条");
  const rows = [...done.querySelectorAll("tbody tr")].map((r) => [...r.querySelectorAll("td")].map((t) => t.textContent));
  expect(rows).toEqual([["Z-02", "CP-2", "访谈会 · 需补证", "审计部", "12-12 · 闭合（下一场已问到）"], ["Z-03", "CP-3", "—", "—", "12-13 · 放弃"]]);
});
