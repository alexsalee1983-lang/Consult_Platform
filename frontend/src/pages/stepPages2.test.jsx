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
  OnsiteActs: () => <div aria-label="现场调研动作" />,
}));
const { ReportPage, OnsiteRunPage, parseSample } = await import("./StepPages2.jsx");
const { arrivalLines, ledgerView } = await import("../components/CollectSummary.jsx");
const { LOADING_TEXT } = await import("../components/common.jsx");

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
const LEDGER = [
  { code: "M-01", name: "第三方共享协议清单", provider: "风险部", status: "missing", status_name: "未提供", due_on: "2027-01-05", overdue: true },
  { code: "M-02", name: "数据分类分级清单", provider: "信息科技部", status: "offline", status_name: "已收未传", due_on: "2027-01-08", overdue: false },
  { code: "M-03", name: "数据安全管理制度", provider: "信息科技部", status: "stored", status_name: "已入库", due_on: "", overdue: false },
  { code: "R-3-1", name: "访谈补证：审批记录", provider: "", status: "missing", status_name: "未提供", due_on: "", overdue: false, source: "S-3" },
];


test("报告：工作台嵌差距分析报告；判定例外、专家审阅页签；专家意见只列专家来源", async () => {
  stub.project = async () => PROJECT;
  stub.comments = async () => ({ items: [
    { key: "x1", source: "expert", seq: 3, text: "3.1 牵头部门表述需更新", status: "open" },
    { key: "x2", source: "client", seq: 2, text: "客户批注", status: "open" },
    { key: "x3", source: "expert", seq: null, text: "全文口径统一", status: "adopted" },
  ] });
  const c = await render(<ReportPage code="BANK-A" />, "/project/BANK-A/n3-report");
  expect([...c.querySelectorAll('[role="tab"]')].map((b) => b.textContent)).toEqual(["工作台", "判定例外", "专家审阅", "导入刷新"]);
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


test("AC-p59-onsite-collect-05 / issue 1647 台账筛选与分组：只看逾期 / 待我确认 默认，按来源 / 按部门", () => {
  const v = ledgerView(LEDGER);
  expect(v.counts).toEqual({ focus: 2, over: 1, mine: 1, todo: 3, all: 4 });   // issue 1816 加“待导入”
  expect(v.groups.map(([g, rs]) => [g, rs.map((x) => x.code)])).toEqual([["资料清单", ["M-01", "M-02"]]]);
  expect(ledgerView(LEDGER, "all", "src").groups.map(([g]) => g)).toEqual(["资料清单", "场次 S-3"]);
  expect(ledgerView(LEDGER, "all", "dept").groups.map(([g, rs]) => [g, rs.length])).toEqual([["风险部", 1], ["信息科技部", 2], ["未指定部门", 1]]);
  expect(ledgerView(LEDGER, "over").groups[0][1].map((x) => x.code)).toEqual(["M-01"]);
});

test("issue 1647 到货曲线：计划 / 实际 从 0 起累计，末点到应收总数顶线；没有应收返回 null", () => {
  const s = { total: 4, got: 2, overdue: 1, plan: [{ day: "2026-12-10", n: 2 }, { day: "2026-12-20", n: 4 }], actual: [{ day: "2026-12-12", n: 2 }] };
  const L = arrivalLines(s, "2026-12-20", 100, 50, 0);
  expect(L.plan).toBe("0.0,50.0 0.0,25.0 100.0,0.0");
  expect(L.actual).toBe("20.0,50.0 20.0,25.0");
  expect(L.todayX).toBe(100);
  expect(arrivalLines({ ...s, total: 0 }, "2026-12-20")).toBeNull();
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
  expect(tabsOf(c)).toEqual(["总览", "场次", "回收"]);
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
  expect(hrefs).toEqual(["/project/BANK-A/n2-run?tab=sess", "/project/BANK-A/n2-run?tab=collect", "/project/BANK-A/n2-run?tab=collect&v=ledger&f=todo"]);   // issue 1816 待导入带筛选
  expect(c.textContent).not.toContain("驻场日报");
});

// ---- issue 1505（E4）：回收与汇总 hero 四环 + 到货曲线 + 投放区；页签 台账 / 问卷汇总 / 访谈汇总 / 观察汇总 / 追问清单；回收完成关口 ----
const SUM = {
  rings: [{ key: "materials", name: "资料", total: 10, done: 6, ratio: 0.6 }, { key: "survey", name: "问卷", total: 4, done: 4, ratio: 1 },
    { key: "interview", name: "访谈记录", total: 5, done: 2, ratio: 0.4 }, { key: "observe", name: "观察记录", total: 2, done: 1, ratio: 0.5 }],
  curve: [{ day: "2026-12-15", materials: 3, survey: 1, interview: 0, observe: 0, total: 4 },
    { day: "2026-12-17", materials: 6, survey: 4, interview: 2, observe: 1, total: 13 }],
  arrival: { today: "2026-12-19", depts: ["信息科技部", "风险部"],
    all: { total: 10, got: 6, overdue: 2, plan: [{ day: "2026-12-10", n: 5 }, { day: "2026-12-18", n: 10 }], actual: [{ day: "2026-12-12", n: 3 }, { day: "2026-12-17", n: 6 }] },
    by_dept: { 信息科技部: { total: 6, got: 5, overdue: 0, plan: [{ day: "2026-12-10", n: 6 }], actual: [{ day: "2026-12-17", n: 5 }] },
      风险部: { total: 4, got: 1, overdue: 2, plan: [{ day: "2026-12-18", n: 4 }], actual: [{ day: "2026-12-12", n: 1 }] } } },
  gate: { name: "回收完成", ok: false, conditions: [
    { key: "materials", go: "n2-run?tab=collect&v=ledger", label: "资料收齐（剩余项标替代 / 不适用）", ok: false, missing: ["必需资料还有 4 项未回收"] },
    { key: "survey", go: "n2-prep?tab=survey", label: "问卷全部回收或已陪填", ok: true, missing: [] },
    { key: "sessions", go: "n2-run?tab=sess", label: "场次记录全部同步（已收尾、要点无待确认）", ok: false, missing: ["还有 3 场未同步"] },
    { key: "asks", go: "n2-run?tab=collect&v=asks", label: "追问清单无未闭合（可标放弃 / 转后补）", ok: false, missing: ["还有 2 条追问未闭合"] },
    { key: "conflicts", go: "n2-run?tab=ov", label: "无未处置的“有冲突”检查点", ok: true, missing: [] },
    { key: "coverage", go: "n2-run?tab=ov", label: "取证覆盖率达标", ok: true, missing: [] }] },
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
  stub.postInterview = async () => ({ open: 0, kinds: [], questions: [], history: [] });
  stub.materials = async () => ({ items: LEDGER, counts: {}, required_open: 0, unlinked: [], overdue: 1, chases: [], refusal: "" });
  stub.collect = { summary: async () => SUM, digests: async () => DIG };
};
const subTab = (c, t) => [...c.querySelectorAll('[aria-label="回收与汇总页签"] [role="tab"]')].find((b) => b.textContent.startsWith(t));

test("issue 1505：hero 四环数与接口一致，到货曲线末点 = 四环已到之和；投放区复用统一导入面板", async () => {
  stubCollect();
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  const rings = c.querySelector('[aria-label="回收进度环"]');
  for (const r of SUM.rings) expect(rings.querySelector(`[aria-label="${r.name}回收"]`).textContent).toContain(`${r.done}/${r.total}`);
  const curve = c.querySelector('[aria-label="累积到货曲线"]');   // #1647 计划 / 实际 / 逾期，按部门筛
  expect(curve.querySelector('[aria-label="计划"]')).toBeTruthy();
  expect(curve.querySelector('[aria-label="实际"]')).toBeTruthy();
  expect(curve.querySelectorAll('[aria-label="逾期"]').length).toBe(2);
  expect(curve.textContent).toContain("已到 6 / 应收 10");
  const sel = curve.querySelector('select[aria-label="按部门筛"]');
  expect([...sel.options].map((o) => o.textContent)).toEqual(["全部部门", "信息科技部", "风险部"]);
  await act(async () => { sel.value = "信息科技部"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(curve.textContent).toContain("已到 5 / 应收 6");
  expect(curve.querySelectorAll('[aria-label="逾期"]').length).toBe(0);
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
  const led = c.querySelector('[aria-label="回收台账"]');   // #1647 默认只看逾期 / 待我确认
  expect(led.textContent).toContain("第三方共享协议清单");
  expect(led.textContent).toContain("数据分类分级清单");
  expect(led.textContent).not.toContain("访谈补证");
  const ledTab = (t) => [...led.querySelectorAll('[role="tab"]')].find((b) => b.textContent.startsWith(t));
  await click(ledTab("全部"));
  expect(led.textContent).toContain("访谈补证");
  expect(led.textContent).toContain("场次 S-3");
  await click(ledTab("按部门"));
  expect([...led.querySelectorAll("tr.grp")].map((r) => r.querySelector("b").textContent)).toEqual(["风险部", "信息科技部", "未指定部门"]);
  expect(c.querySelector('[aria-label="客户资料"]').textContent).toContain("数据安全管理制度");
  expect(c.querySelector('[aria-label="访谈纪要与现场观察"]').textContent).toContain("机房巡查");
  expect(c.querySelector('[aria-label="追问清单"]')).toBeNull();
  await click(subTab(c, "问卷汇总"));
  expect(c.querySelector('[aria-label="回收台账"]')).toBeNull();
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
    const go = items[i].querySelector("a");   // #1647 未满足才有“→ 去处理”（RelLink 胶囊），去处由后端 go 给
    if (cond.ok) expect(go).toBeNull();
    else expect([go.textContent, go.getAttribute("href")]).toEqual(["→ 去处理", `/project/BANK-A/${cond.go}`]);
  }
});

test("AC-p59-onsite-collect-15 / issue 1595：回收 严格保护只收摘要卡，纪要与观察不收", async () => {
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
  await click([...box.querySelectorAll("button")].find((b) => b.textContent.startsWith("已闭合")));
  const done = box.querySelector('[aria-label="已闭合追问"]');
  expect(done.textContent).toContain("已闭合追问 · 2 条");
  const rows = [...done.querySelectorAll("tbody tr")].map((r) => [...r.querySelectorAll("td")].map((t) => t.textContent));
  expect(rows).toEqual([["Z-02", "CP-2", "访谈会 · 需补证", "审计部", "12-12 · 闭合（下一场已问到）"], ["Z-03", "CP-3", "—", "—", "12-13 · 放弃"]]);
});

// 六期 issue 1811：总成附录 F.10 续第二批——现场调研 › 回收（`p59-onsite?tab=collect`）验收用例转前端测试。
const ledgerCodes = (c) => [...c.querySelectorAll('[aria-label="回收台账清单"] tbody tr:not(.grp)')].map((r) => r.querySelector("td").textContent);
test("AC-p59-onsite-collect-07 场次角标“应收 N”到台账：地址带 src=场次编号只列来源 = 本场的应收，可清除回默认筛选", async () => {
  stubCollect();
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect&src=S-3");
  expect(ledgerCodes(c)).toEqual(["R-3-1"]);
  const note = c.querySelector('[aria-label="只看本场应收"]');
  expect(note.textContent).toContain("场次 S-3");
  await click([...note.querySelectorAll("button")].find((b) => b.textContent === "清除"));
  expect(c.querySelector('[aria-label="只看本场应收"]')).toBeNull();
  expect(ledgerCodes(c)).toEqual(["M-01", "M-02"]);   // 回默认“只看逾期 / 待我确认”
});

test("AC-p59-onsite-collect-04 追问清单：按钮写“已闭合 N”（N 与接口同源），点开为列表不是提示框", async () => {
  stubCollect();
  stub.prepMap = async () => ({ departments: [] });
  stub.research = {
    asks: async () => ({ asks: [{ id: 7, code: "Z-07", kind_name: "追问", checkpoint: "CP-1", dept: "信息科技部", written: true, text: "" }], done: 2 }),
    asksDone: async () => ({ asks: [
      { id: 2, code: "Z-02", checkpoint: "CP-2", dept: "审计部", status: "closed", reason: "", closed_at: "2026-12-12T08:00:00" },
      { id: 3, code: "Z-03", checkpoint: "CP-3", dept: "", status: "dropped", reason: "", closed_at: "2026-12-13T08:00:00" }] }),
  };
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect&v=asks");
  const box = c.querySelector('[aria-label="追问清单"]');
  const b = [...box.querySelectorAll("button")].find((x) => x.textContent.startsWith("已闭合"));
  expect(b.textContent).toBe("已闭合 2");
  await click(b);
  expect(box.querySelectorAll('[aria-label="已闭合追问表"] tbody tr').length).toBe(2);
});

test("AC-p59-onsite-collect-01、AC-p59-onsite-collect-02、AC-p59-onsite-collect-03 五态：加载只出加载提示；台账接口出错给重试且重试后恢复；台账为空写下一步", async () => {
  stubCollect();
  stub.materials = () => new Promise(() => {});
  let c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  expect(c.textContent).toContain(LOADING_TEXT);
  expect(c.querySelector('[aria-label="回收台账"]')).toBeNull();
  act(() => root.unmount()); el.remove();
  let ok = false;
  stub.materials = async () => { if (!ok) throw new Error("x"); return { items: LEDGER, counts: {} }; };
  c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  const fail = [...c.querySelectorAll('[role="alert"]')].find((x) => x.textContent.includes("回收台账"));
  expect(fail.textContent).toContain("这部分没取到");
  ok = true;
  await click([...fail.querySelectorAll("button")].find((x) => x.textContent === "重试"));
  expect(ledgerCodes(c)).toEqual(["M-01", "M-02"]);
  act(() => root.unmount()); el.remove();
  stub.materials = async () => ({ items: [], counts: {} });
  c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  const led = c.querySelector('[aria-label="回收台账"]');
  expect(led.textContent).toContain("没有逾期或待我确认的项");
  expect(led.textContent).toContain("切到“全部”看全部应收");
  await click([...led.querySelectorAll('[role="tab"]')].find((x) => x.textContent.startsWith("全部")));
  expect(led.textContent).toContain("台账还没有应收项");                 // AC-p59-onsite-collect-03：全部为空写来源说明
  expect(led.textContent).toContain("会自动进台账");
  expect(c.textContent).not.toMatch(/undefined|NaN|null/);
});

// 六期 issue 1816：F.10 续第二批续单——回收放行、台账行导入 / 催办、待导入筛选
const OK_SUM = { ...SUM, gate: { ...SUM.gate, ok: true, conditions: SUM.gate.conditions.map((x) => ({ ...x, ok: true, missing: [] })),
  released: null, allowed_actions: ["release"], blocked_reason: "" } };
test("AC-p59-onsite-collect-08 放行（回收完成）：未满足置灰并列缺项；项目经理六条全满足 → 确认框 → 关口快照", async () => {
  stubCollect();
  let c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  let g = c.querySelector('[aria-label="回收完成关口"]');
  let b = [...g.querySelectorAll("button")].find((x) => x.textContent === "放行（回收完成）");
  expect(b.disabled).toBe(true);
  expect(g.querySelector('[aria-label="不能放行原因"]').textContent).toContain("资料收齐");
  act(() => root.unmount()); el.remove();
  stubCollect();
  const calls = [];
  stub.collect.summary = async () => OK_SUM;
  stub.collect.release = async (code) => { calls.push(code); stub.collect.summary = async () => ({ ...OK_SUM, gate: { ...OK_SUM.gate, allowed_actions: [],
    released: { by: "c1", at: "2099-01-02T08:00:00", hash: "abcd1234abcd1234" } } }); return {}; };
  c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  g = c.querySelector('[aria-label="回收完成关口"]');
  b = [...g.querySelectorAll("button")].find((x) => x.textContent === "放行（回收完成）");
  expect(b.disabled).toBe(false);
  await click(b);
  const dlg = document.querySelector('dialog[aria-label="放行回收完成关口？"]');
  expect(dlg.textContent).toContain("中期材料解锁");
  await click(dlg.querySelector(".confirm-ok"));
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(calls).toEqual(["BANK-A"]);
  g = c.querySelector('[aria-label="回收完成关口"]');
  expect(g.textContent).toContain("已放行");
  expect(g.querySelector('[aria-label="放行记录"]').textContent).toContain("abcd1234abcd1234");
  expect([...g.querySelectorAll("button")].find((x) => x.textContent === "放行（回收完成）")).toBeUndefined();
});

const LEDGER_DUE = [{ ...LEDGER[0], due_on: "2000-01-05" }, ...LEDGER.slice(1)];
test("AC-p59-onsite-collect-12 台账行“催办”：弹框选渠道生成通知文本可复制，台账行记“已催 MM-DD”；“导入这份”开统一导入抽屉预选该行", async () => {
  stubCollect();
  let led = LEDGER_DUE;
  stub.materials = async () => ({ items: led, counts: {}, required_open: 0, unlinked: [], overdue: 1, chases: [], refusal: "" });
  const sent = [];
  stub.nudgeMaterial = async (code, item, ch) => { sent.push([code, item, ch]); led = [{ ...LEDGER_DUE[0], nudged_on: "2000-01-06" }, ...LEDGER_DUE.slice(1)];
    return { text: "贵方接口人您好：\n1. 第三方共享协议清单（原承诺 2000-01-05）", item: led[0] }; };
  const write = vi.fn(async () => {});
  vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText: write } });
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  const row = (code) => [...c.querySelectorAll('[aria-label="回收台账清单"] tbody tr:not(.grp)')].find((r) => r.querySelector("td").textContent === code);
  expect([...row("M-02").querySelectorAll("button")].map((x) => x.textContent)).toEqual(["导入这份"]);   // 未到约定日期不给催办
  await click([...row("M-01").querySelectorAll("button")].find((x) => x.textContent === "催办"));
  const box = c.querySelector('[aria-label="催办"]');
  const sel = box.querySelector('select[aria-label="催办渠道"]');
  await act(async () => { sel.value = "email"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  await click([...box.querySelectorAll("button")].find((x) => x.textContent === "生成通知文本"));
  expect(sent).toEqual([["BANK-A", "M-01", "email"]]);
  expect(box.querySelector('[aria-label="通知文本"]').value).toContain("第三方共享协议清单");
  await click([...box.querySelectorAll("button")].find((x) => x.textContent === "复制"));
  expect(write).toHaveBeenCalledWith(expect.stringContaining("第三方共享协议清单"));
  expect(row("M-01").querySelector('[aria-label="M-01 已催"]').textContent).toContain("已催 01-06");
  vi.unstubAllGlobals();
  vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
  await click([...c.querySelectorAll("button")].find((x) => x.getAttribute("aria-label") === "关闭" || x.textContent === "关闭"));
  const marks = [];
  stub.markMaterial = async (...a) => { marks.push(a); return {}; };
  stub.materialsIntake = async () => ({ results: [{ filename: "协议.pdf", result: "stored", evidence_code: "D-09", item_code: "" }], ledger: {} });
  stub.importFile = async () => ({ batch: "u1", filename: "协议.pdf", status: "unmatched", items: [], types: [{ type: "material", name: "资料" }] });
  await click([...row("M-02").querySelectorAll("button")].find((x) => x.textContent === "导入这份"));
  expect(c.querySelector('[aria-label="预选台账行"]').textContent).toContain("M-02");
  const input = c.querySelector('[aria-label="预选台账行"] ~ [aria-label="导入面板"] input[type="file"]');
  Object.defineProperty(input, "files", { value: [new File(["x"], "协议.pdf")], configurable: true });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  await click([...c.querySelectorAll("button")].find((x) => x.textContent.startsWith("归入资料台账")));
  expect(marks).toEqual([["BANK-A", "M-02", { status: "stored", note: "", evidence_code: "D-09" }]]);
});

test("AC-p59-onsite-collect-13 总览“应收待导入 N 份”链到 ?tab=collect 并筛待导入", async () => {
  stubCollect();
  stub.research = { sessions: async () => ({ sessions: [{ receivables: 2 }, { receivables: 1 }] }), asks: async () => ({ asks: [] }), daily: async () => ({ sessions: 1 }) };
  let c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  const a = [...c.querySelectorAll('[aria-label="现场调研数字"] a')].find((x) => x.textContent.includes("回收台账"));
  expect(a.getAttribute("href")).toBe("/project/BANK-A/n2-run?tab=collect&v=ledger&f=todo");
  act(() => root.unmount()); el.remove();
  c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect&v=ledger&f=todo");
  const led = c.querySelector('[aria-label="回收台账"]');
  const t = [...led.querySelectorAll('[role="tab"]')].find((b) => b.textContent.startsWith("待导入"));
  expect(t.getAttribute("aria-selected")).toBe("true");
  expect(ledgerCodes(c)).toEqual(["M-01", "M-02", "R-3-1"]);   // 已入库 M-03 不列
});
