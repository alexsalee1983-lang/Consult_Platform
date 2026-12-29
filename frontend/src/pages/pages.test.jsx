// 页面冒烟级组件测试样板（四期 质量）：接口一律打桩、只用虚拟客户；后续 PR 照此给改动的页面加测试。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};   // 每个用例按需填接口返回；未填的接口一直挂起（页面停在加载中，不影响断言）
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
  assistSection: (...a) => stub.assistSection(...a),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "anon", user: { username: "u1", roles: ["consultant"] }, login: stub.login }),
}));

const { default: Login } = await import("./Login.jsx");
const { Toc, withInserted } = await import("./Deliverable.jsx");
const { default: Projects } = await import("./Projects.jsx");
const { default: Overview } = await import("./Overview.jsx");
const { ClosePage, OutputPage, ProjectLayout } = await import("./ProjectPages.jsx");
const { default: Drawer } = await import("../components/Drawer.jsx");
const { todos } = await import("../cockpit/view.js");
const { default: Members } = await import("../components/Members.jsx");
const { default: Sidebar } = await import("../components/Sidebar.jsx");
const { default: ProjectRail } = await import("../components/ProjectRail.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);   // Node 25+ 自带的 localStorage 会盖住 jsdom 的
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const PROJECT = {
  code: "BANK-A", service: "安全运营中心建设", industry: "银行", tier: "standard", phase: 1, phase_name: "调研",
  week: 3, total_weeks: 12, next_milestone: "现状访谈", posture_score: 72, open_confirmations: 0,
  retention_state: "active", deliverables: [{ code: "D1", title: "现状差距分析", status: "drafting" }], confirmations: [],
};

test("登录页：三项都填了才能点登录", async () => {
  const c = await render(<Login />);
  const btn = c.querySelector("button[type=submit]");
  expect(btn.disabled).toBe(true);
  expect(c.textContent).toContain("安全咨询Agent平台");
});

test("我的项目：列出虚拟项目，链接到项目驾驶舱", async () => {
  stub.projects = async () => [PROJECT];
  let asked = 0;
  stub.confirmations = async () => { asked += 1; return [{ id: 7, title: "组织与人员矛盾", kind: "conflict", agent: "fact", project_code: "BANK-A" }]; };
  const c = await render(<Projects />);
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const link = c.querySelector('a[href="/project/BANK-A"]');
  expect(link?.textContent).toContain("安全运营中心建设");
  // 六期 #919（#910 A7）：人要做的事只在“我的任务”出现一次——这里不再有“待我确认”块，也不显示 Agent 代号
  expect(c.querySelector('[aria-label="待我确认"]')).toBeNull();
  expect(c.textContent).not.toContain("待我确认");
  expect(c.textContent).not.toContain("fact");
  expect(asked).toBe(0);
});

const PJ_HEALTH = {
  code: "BANK-A", light: "r", thresholds_note: "阈值按规则集 r3", rule_version: "r3",
  lights: [
    { axis: "进度", light: "ok", score: 90, why: "按计划", link: "plan" },
    { axis: "范围", light: "y", score: 60, why: "1 条待判定、0 条待签认", link: "change" },
    { axis: "证据", light: "y", score: 60, why: "3 条事实未定", link: "n3-facts" },
    { axis: "客户", light: "r", score: 35, why: "催收逾期 2 项", link: "plan" },
    { axis: "投入", light: "g", score: 50, why: "工期未变", link: "plan" },
  ],
  issues: [
    { group: "客户", items: [{ light: "r", text: "资料：R-15 第三方共享协议清单，01-05 到期（已逾期）", link: "plan" }, { light: "y", text: "2 条事实待客户补证", link: "n3-facts" }] },
    { group: "我方", items: [{ light: "y", text: "变更 1 条待判定", link: "change" }] },
    { group: "知识", items: [{ light: "r", text: "知识 2 章不能写", link: "kb" }] },
  ],
  phase: "调研", next_gate: { stage: "分析", predicted: "2027-01-14" },
  next_meeting: { name: "中期汇报", date: "2027-01-14", stage: "分析", page: "plan" },
  kb: { product: "SOC", defined: true, rate: 40, knowledge_blocked: 2, client_missing: 1, industry: "银行", region: "中国大陆", cell: "SOC:OPS" },
};

test("我的项目 A91：卡片一行知识可写率与不能写章数，点开到健康总览对应格子", async () => {
  stub.projects = async () => [PROJECT];
  stub.confirmations = async () => [];
  stub.projectsHealth = async () => ({ "BANK-A": PJ_HEALTH });
  const c = await render(<Projects />);
  const row = c.querySelector('[aria-label="知识可写"]');
  expect(row?.textContent).toContain("知识可写率 40%");
  expect(row?.textContent).toContain("2 章不能写");
  expect(row?.textContent).not.toContain(String.fromCodePoint(0x26d4));
  expect(row?.querySelector('[role="meter"]')?.getAttribute("aria-valuenow")).toBe("40");
  expect(c.querySelectorAll("a a").length).toBe(0);                 // 链接不嵌套
  expect(row?.querySelector("a")?.getAttribute("href")).toContain("cell=SOC%3AOPS");
});

test("工作项1149 D13 我的项目卡：五灯小雷达按灯色描点，主要问题按客户 / 我方 / 知识分，点一条直达处理页", async () => {
  stub.projects = async () => [PROJECT];
  stub.projectsHealth = async () => ({ "BANK-A": PJ_HEALTH });
  stub.projectHealth = async () => { throw new Error("工作项1422：我的项目页不再逐卡取健康"); };
  const c = await render(<Projects />);
  const card = c.querySelector('[aria-label="项目 BANK-A"]');
  const radar = card.querySelector('svg[role="img"]');
  expect(radar.getAttribute("aria-label")).toContain("客户要处理");
  expect([...radar.querySelectorAll("circle")].map((x) => x.getAttribute("fill")))
    .toEqual(["var(--ok)", "var(--amber)", "var(--amber)", "var(--crim)", "var(--tx3)"]);   // 一色一义：灰 = 没有数据
  expect([...radar.querySelectorAll("text")].map((t) => t.textContent)).toEqual(["进度", "范围", "证据", "客户", "投入"]);
  const groups = [...card.querySelectorAll('[aria-label^="问题 · "]')];
  expect(groups.map((g) => g.getAttribute("aria-label"))).toEqual(["问题 · 客户", "问题 · 我方", "问题 · 知识"]);
  expect(groups[0].querySelector("a").getAttribute("href")).toBe("/project/BANK-A/plan");
  expect(groups[0].querySelector(".l").className).toContain("l-r");
  expect(groups[1].querySelector("a").getAttribute("href")).toBe("/project/BANK-A/change");
  expect(groups[2].querySelector("a").getAttribute("href")).toContain("/kb/health");
  expect(card.querySelector('[aria-label="下一场客户会"]').getAttribute("href")).toBe("/project/BANK-A/plan");
  expect(card.querySelector('[aria-label="下一场客户会"]').textContent).toBe("01-14 中期汇报");
  expect(card.textContent).toContain("下一关口");
  expect(card.textContent).not.toMatch(/D[1-8]\b/);              // 顾问界面不出现 D1～D8
});

// 全景数据（A29：没有 AI·平台 泳道，连线交付件 → 交付件）：确认卡 card:7 卡住 D3 → D4 → 签署 D4（影响 3）；
// card:8 只连 D4 → 签署 D4（影响 2）；D1 待签署（影响 0）；D0 已签署，点开是只读面板；D4 AI 在写
const PANO = {
  project: "BANK-A", product: "soc", product_name: "SOC 建设", current: "c1", my_lanes: ["consultant"],
  columns: [{ id: "c0", name: "启动", status: "done" }, { id: "c1", name: "调研", status: "cur" }, { id: "c2", name: "分析", status: "next" }],
  auto_done: 2, can_manage_runs: false,
  lanes: [{ id: "client", name: "客户" }, { id: "consultant", name: "顾问" }, { id: "manager", name: "项目经理" }],
  nodes: [
    { id: "deliv:D0", col: "c0", lane: "consultant", type: "deliverable", status: "ok", title: "D0 项目启动", subtitle: "已签署", target: "drawer:deliv:D0" },
    { id: "deliv:D1", col: "c1", lane: "consultant", type: "deliverable", status: "cur", title: "D1 现状差距分析", subtitle: "待签署", target: "/project/BANK-A/deliverables/D1" },
    { id: "sign:D1", col: "c1", lane: "manager", type: "signoff", status: "cur", title: "签署 D1", subtitle: "", target: "/project/BANK-A/deliverables/D1" },
    { id: "card:8", col: "c1", lane: "consultant", type: "card", status: "blk", title: "证据缺口 · 机房", subtitle: "补资料 · 影响 1 项", target: "drawer:card:8" },
    { id: "card:7", col: "c1", lane: "consultant", type: "card", status: "blk", title: "组织与人员矛盾", subtitle: "确认卡 · 影响 2 项", target: "drawer:card:7" },
    { id: "deliv:D3", col: "c2", lane: "consultant", type: "deliverable", status: "todo", title: "D3 事实清单", subtitle: "", target: "/project/BANK-A/deliverables/D3" },
    { id: "deliv:D4", col: "c2", lane: "consultant", type: "deliverable", status: "ai", title: "D4 差距分析", subtitle: "处理中", eta: "2026-11-27T08:30:00+00:00", late: false, target: "/project/BANK-A/deliverables/D4" },
    { id: "sign:D4", col: "c2", lane: "manager", type: "signoff", status: "todo", title: "签署 D4", subtitle: "", target: "/project/BANK-A/deliverables/D4" },
  ],
  edges: [{ from: "card:7", to: "deliv:D3" }, { from: "deliv:D3", to: "deliv:D4" }, { from: "deliv:D4", to: "sign:D4" },
    { from: "card:8", to: "deliv:D4" }, { from: "deliv:D1", to: "sign:D1" }],
};

function stubOverview() {
  stub.project = async () => ({ ...PROJECT, open_confirmations: 2,
    confirmations: [{ id: 7, title: "组织与人员矛盾", kind: "conflict", agent: "fact", options: [], recommendation: "", reason: "", impact: "" }] });
  stub.health = async () => ({ llm_external: true });
  stub.evidences = async () => [];
  stub.panorama = async () => PANO;
}

test("待办按影响排序：卡住下游越多越靠前，同影响确认卡在签署前", () => {
  expect(todos(PANO).map((t) => [t.id, t.impact])).toEqual([["card:7", 3], ["card:8", 2], ["sign:D1", 0]]);
});

test("工作项 1087：驾驶舱交付件状态只写中文名，不出编号", async () => {
  stubOverview();
  stub.project = async () => ({ ...PROJECT, deliverables: [{ code: "D1", title: "现状差距分析", status: "signed" }] });
  const c = await render(<Overview code="BANK-A" />);
  const box = c.querySelector('section[aria-label="交付件状态"]');
  expect(box.textContent).toContain("现状差距分析");
  expect(box.textContent).toContain("1/1");
  expect(box.textContent).not.toMatch(/D[1-8]\b/);
});

test("五期 A79：里程碑周次超期时进度栏显示“预警”，悬停看原因", async () => {
  stubOverview();
  stub.panorama = async () => ({ ...PANO, schedule: { week: 4, late: true, reasons: ["启动阶段计划第 2 周结束，现在第 4 周仍未完成"] } });
  const c = await render(<Overview code="BANK-A" />);
  const chip = c.querySelector('section[aria-label="进度"] .u-chip');
  expect(chip.textContent).toContain("预警");
  expect(chip.getAttribute("title")).toContain("第 2 周结束");
});

const PM_PLAN = { plan: { start: "2026-12-07", week: 5, today: "2027-01-08", late: false, phase: "调研", finish: {},
  milestones: [{ stage: "启动", what: "启动会", predicted: "2026-12-10" }, { stage: "调研", what: "现场访谈", predicted: "2027-01-12" },
    { stage: "分析", what: "中期汇报", predicted: "2027-01-14" }] }, summary: { finish: {}, change_candidates: 0, risks: 0, issues: 0 }, issues: { items: [] }, change_orders: { items: [] } };
const HEALTH5 = { lights: [{ axis: "进度", light: "ok", score: 90, why: "按计划", link: "plan" }, { axis: "范围", light: "y", score: 60, why: "1 条待判定", link: "change" },
  { axis: "证据", light: "y", score: 60, why: "3 条事实未定", link: "n3-facts" }, { axis: "客户", light: "r", score: 35, why: "催收逾期 2 项", link: "plan" },
  { axis: "投入", light: "ok", score: 90, why: "工期未变", link: "plan" }], thresholds_note: "阈值按规则集 r3", rule_version: "r3",
  issues: [{ group: "客户", items: [{ light: "r", text: "资料：第三方共享清单（已逾期）", link: "plan" }] },
    { group: "我方", items: [{ light: "y", text: "变更 1 条待判定", link: "change" }] }, { group: "知识", items: [] }] };

test("AC-home-07 / issue 1223 驾驶舱（54-v4）：一行待办数 → 档位对照 → ① 会议轴 → ② 当前节点 → ③ 健康 → ④～⑦，不再列待办", async () => {
  stubOverview();
  stub.pm = async () => PM_PLAN;
  stub.projectHealth = async () => HEALTH5;
  stub.myTasks = async () => ({ tasks: [{ project_code: "BANK-A", kind: "confirmation", ref_id: 7, title: "组织与人员矛盾", overdue: true }] });
  stub.gapJudgement = async () => ({ items: [{ conclusion: "met" }, { conclusion: "unmet" }, { conclusion: "partial" }],
    cards: [{ fid: "F-2", domain: "数据共享", gap: "缺合同约束", risk_level: "中" }, { fid: "F-1", domain: "数据出境", gap: "出境自评估未报", risk_level: "高" }] });
  stub.members = async () => [{ username: "u1", display_name: "经理甲", project_role: "manager" }, { username: "u2", display_name: "顾问乙", project_role: "consultant" }];
  stub.keyPersons = async () => ({ persons: [{ id: 1, role: "科技部总经理", name: "联系人甲", status: "active", signer: true, attitude: "支持", last_contact: "01-07 现场" }, { id: 2, role: "旧接口人", name: "联系人乙", status: "left" }] });
  const c = await render(<Overview code="BANK-A" />);
  expect(c.querySelector("h1").textContent).toBe("驾驶舱");   // issue 910 走查：页头标题按 54-v4 只写“驾驶舱”，服务名进 cap
  expect(c.querySelector(".cap").textContent).toContain("安全运营中心建设");
  expect(c.textContent).toContain("当前为外部测试模型");
  const todo = c.querySelector('a[aria-label="本项目待办"]');
  expect(todo.getAttribute("href")).toBe("/my-tasks?project=BANK-A");
  expect(todo.textContent).toContain("本项目待办 1 · 逾期 1");
  expect(c.querySelector('section[aria-label="现在要你做"]')).toBeNull();      // 驾驶舱不列待办（54-v4 规则 7）
  expect(c.querySelector('section[aria-label="档位对照"]').textContent).toContain("不出具测评、密评或认证结论");
  const prog = c.querySelector('section[aria-label="进度"]');
  expect(prog.querySelector('a[href="/project/BANK-A/plan"]').textContent).toContain("调整会议");
  const axis = [...prog.querySelectorAll(".tl6 > a")];
  expect(axis.map((a) => a.querySelector("b").textContent)).toEqual(["立项", "启动会", "现场访谈", "中期汇报", "方案评审", "结项汇报"]);
  expect(axis.map((a) => a.querySelector(".mono").textContent)).toEqual(["12-07", "12-10", "01-12", "01-14", "未排期", "未排期"]);
  expect(axis[2].getAttribute("aria-current")).toBe("step");                // phase 1 调研 → 现场访谈
  expect(axis[2].getAttribute("href")).toBe("/project/BANK-A/n2-prep");
  const now = c.querySelector('section[aria-label="当前节点"]');
  expect(now.textContent).toContain("② 当前：现场访谈 · 会前准备");
  expect(now.textContent).toContain("01-12 · 还有 4 天");
  expect(now.textContent).toContain("会前待办完成度 0 / 1");
  expect(now.textContent).toContain("卡在：顾问");
  const hl = c.querySelector('section[aria-label="项目健康"]');
  expect([...hl.querySelectorAll("svg text")].map((t) => t.textContent)).toEqual(["进度", "范围", "证据", "客户", "投入"]);
  expect(hl.querySelector('a[href="/project/BANK-A/change"]').textContent).toContain("1 条待判定");
  expect(hl.querySelector('[aria-label="阈值来源"]').textContent).toContain("阈值按规则集 r3");   // #1536 页脚记规则版本
  const find = c.querySelector('section[aria-label="关键发现"]');
  expect([...find.querySelectorAll("li")].map((li) => li.textContent.trim())).toEqual(["数据出境：出境自评估未报（高）", "数据共享：缺合同约束（中）"]);
  expect(find.textContent).toContain("不是测评或认证结论");
  const wait = c.querySelector('section[aria-label="在等谁"]');
  expect(wait.querySelector('[aria-label="等客户"]').textContent).toContain("第三方共享清单");
  expect(wait.querySelector('[aria-label="等我们（对客户的承诺）"]').textContent).toContain("变更 1 条待判定");
  // issue 1332：⑥ 只放客户关键人，带表头的表格（54-v4 P.home ⑥）；我方团队在交付设置 › 团队与转交
  expect(c.querySelector('section[aria-label="团队与客户关键人"]')).toBeNull();
  const team = c.querySelector('section[aria-label="客户关键人"]');
  expect(team.querySelector("b").textContent).toBe("⑥ 客户关键人");
  expect(team.textContent).toContain("只读");
  expect(team.textContent).not.toContain("顾问乙");
  expect([...team.querySelectorAll("thead th")].map((th) => th.textContent)).toEqual(["角色", "姓名", "作用", "态度 / 关注", "上次接触"]);   // issue 1353 补后两列
  expect([...team.querySelectorAll("tbody tr")].map((tr) => [...tr.querySelectorAll("td")].map((td) => td.textContent))).toEqual([["科技部总经理", "联系人甲", "授权书签字人", "支持", "01-07 现场"]]);
  expect(team.textContent).not.toContain("旧接口人");                         // 离任的不列
  expect(team.querySelector('a[href="/project/BANK-A/settings?tab=team"]').textContent).toContain("客户通讯录（维护）");
  expect(team.querySelector("input, button")).toBeNull();
  expect(c.querySelector('section[aria-label="交付管理摘要"]')).toBeTruthy();
});

test("全景：项目只有项目经理一人时，顶部提示先添加成员并链到设置页", async () => {
  stubOverview();
  stub.members = async () => [{ username: "u1", display_name: "经理甲", project_role: "manager" }];
  const c = await render(<Overview code="BANK-A" />);
  expect(c.querySelector('a[href="/project/BANK-A/settings"]')?.textContent).toContain("先添加项目成员");
});

test("确认卡深链：⌖ 带 focus=card 直接在抽屉打开，Esc 关闭", async () => {
  stubOverview();
  const c = await render(<Overview code="BANK-A" focus="card:7" />);
  expect(c.querySelector('dialog[aria-label="确认卡"]')?.textContent).toContain("组织与人员矛盾");
  expect(c.querySelector('dialog a[href="/project/BANK-A/n3-report?part=facts"]')).toBeTruthy();
  await act(async () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })));
  expect(c.querySelector("dialog")).toBeNull();
});

test("⌖ 全景定位：focus 为交付件时高亮“当前节点”清单里对应的项", async () => {
  stubOverview();
  const c = await render(<Overview code="BANK-A" focus="deliv:D1" />);
  expect(c.querySelector('section[aria-label="当前节点"] li.flash')?.getAttribute("data-node")).toBe("deliv:D1");
});

test("项目栏（六期 A127，示意 47；X15 修订按示意 49）：档位一行 + 驾驶舱 + 会议节点工序树（带灯、悬停看状态、点节点展开收拢）+ 项目管理两项（示意 54 v4：交付管理、交付设置）；无项目卡、新建项目、灯例；交付件页算在“交付管理”", async () => {
  stub.project = async () => PROJECT;
  stub.panorama = async () => PANO;
  stub.customizations = async () => ({ items: [{ id: 1, status: "pending_pm" }], needs_update: {} });
  stub.myTasks = async () => ({ tasks: [{ project_code: "BANK-A", kind: "confirmation", ref_id: 1 }, { project_code: "BANK-A", kind: "selfeval", ref_id: 2, overdue: true }, { project_code: "GRID-B", kind: "confirmation", ref_id: 3 }, { project_code: "BANK-A", kind: "poison", ref_id: 4, blocked: true }] });
  const c = await render(
    <Routes><Route path="/project/:code" element={<><ProjectRail code="BANK-A" /><ProjectLayout /></>}><Route path="deliverables/:dcode" element={<p>交付件页</p>} /><Route path="n2-run" element={<p>现场页</p>} /></Route></Routes>,
    "/project/BANK-A/deliverables/D1");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const rail = c.querySelector('nav[aria-label="项目导航"]');
  expect(rail.querySelector(".pcard")).toBeNull();                          // X15：去掉项目信息胶囊
  expect(rail.querySelector('a[href="/projects?new=1"]')).toBeNull();       // 新建项目在“我的项目”页
  expect(rail.querySelector('a.rail-back[href="/projects"]')).toBeTruthy();  // 六期 A139：顶部固定“← 我的项目”
  expect(rail.querySelector(".pjt").textContent).toBe("标准 · 标准保护");   // issue 1223：咨询档 · 数据档
  expect(rail.querySelector('a[href="/project/BANK-A"]').textContent).toBe("驾驶舱2");   // A188：与驾驶舱“本项目待办 N”同源（我的任务里本项目、本人可处理的件数）
  expect(rail.querySelector('a[href="/chat/BANK-A"]')).toBeNull();          // A63：顾问对话只在右侧一个入口
  expect(rail.querySelector('[aria-label="交付链"]')).toBeNull();
  const nodes = [...rail.querySelectorAll('[aria-label="工序"] button.nd')];
  expect(nodes.map((b) => b.textContent.replace("▸", ""))).toEqual(["立项", "启动会", "现场访谈", "中期汇报", "方案评审", "结项汇报"]);
  const kids = [...rail.querySelectorAll('[aria-label="工序"] .kids a')];
  expect(kids).toHaveLength(12);   // issue 1595：调研段只 调研准备 / 现场调研；issue 2013：立项只剩项目全景；issue 2024：中期、方案段各只剩 材料 / 会议
  expect(kids.every((a) => [...a.textContent].length <= 5)).toBe(true);
  expect(kids.every((a) => !/[①-⑳]|D\d/.test(a.textContent))).toBe(true);   // 不显示节点编号与内部编号
  expect(kids.every((a) => a.querySelector(".l"))).toBe(true);              // 每个子项都带状态灯
  expect(kids.every((a) => a.querySelector(".l").title)).toBe(true);        // 状态说明改悬停提示
  const lamp = (seg) => rail.querySelector(`a[href="/project/BANK-A/${seg}"]`).dataset.light;
  expect([lamp("p0-facts"), lamp("n1-meet"), lamp("n2-run"), lamp("n3-report"), lamp("n5-close")]).toEqual(["ok", "ok", "b", "y", "g"]);   // 待定的客户要求不再点亮启动会 › 会议（需求页已删，issue 924）
  // issue 1223：只展开一个节点——交付件页不在工序里，展开项目当前节点（调研 → 现场访谈）；点别的节点换成它，再点收起
  expect(nodes.map((b) => b.getAttribute("aria-expanded"))).toEqual(["false", "false", "true", "false", "false", "false"]);
  await act(async () => nodes[3].click());
  expect(nodes.map((b) => b.getAttribute("aria-expanded"))).toEqual(["false", "false", "false", "true", "false", "false"]);
  expect(nodes[3].nextElementSibling.hidden).toBe(false);
  expect(nodes[2].nextElementSibling.hidden).toBe(true);
  await act(async () => nodes[3].click());
  expect(nodes.every((b) => b.getAttribute("aria-expanded") === "false")).toBe(true);
  const manage = [...rail.querySelectorAll('[aria-label="项目管理"] a')];
  expect(manage.map((a) => a.textContent)).toEqual(["交付管理1", "交付设置"]);   // issue 1223：交付管理角标 = 变更待判定
  expect(manage[0].classList.contains("on")).toBe(true);                    // 交付件工作台算在“交付管理”
  expect(rail.querySelector('[aria-label="灯例"]')).toBeNull();
  expect(c.querySelector('nav[aria-label="面包屑"]')).toBeNull();          // #1236：独立交付件页下线，不再有交付件面包屑
  expect(c.textContent).toContain("交付件页");
  await act(async () => rail.querySelector('a[href="/project/BANK-A/n2-run"]').click());
  expect(c.textContent).toContain("现场页");
  expect(rail.querySelector('a[href="/project/BANK-A/n2-run"]').classList.contains("on")).toBe(true);
});

test("issue 1223 项目栏：节点后带会议日期（从主计划来），切到页面所在节点时只展开它", async () => {
  stub.project = async () => ({ ...PROJECT, tier: "strict", depth: "deep" });
  stub.panorama = async () => PANO;
  stub.pm = async () => PM_PLAN;
  const c = await render(
    <Routes><Route path="/project/:code/*" element={<ProjectRail code="BANK-A" />} /></Routes>, "/project/BANK-A/n3-report?part=facts");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const rail = c.querySelector('nav[aria-label="项目导航"]');
  expect(rail.querySelector(".pjt").textContent).toBe("深度 · 严格保护");
  const nodes = [...rail.querySelectorAll('[aria-label="工序"] button.nd')];
  expect(nodes.map((b) => b.querySelector(".w")?.textContent || "")).toEqual(["12-07", "12-10", "01-12", "01-14", "", "", ""]);
  expect(nodes.filter((b) => b.getAttribute("aria-expanded") === "true").map((b) => b.querySelector(".lbl").textContent)).toEqual(["中期汇报"]);
});

test("交付件总表：每行链到交付件工作台；旧按阶段列表下线（issue 1229 / 924）", async () => {
  stub.project = async () => PROJECT;
  const c = await render(<OutputPage code="BANK-A" />);
  expect(c.querySelector('table[aria-label="交付件总表"] a[href="/project/BANK-A/n1-mat?d=D1"]')?.textContent).toBe("现状差距分析");
  expect(c.querySelector('section[aria-label="交付件"]')).toBeNull();
});

test("交付件总表（A33 输出包）：类型取组件格式，组件编号不上页面，阶段包一键导出", async () => {
  stub.project = async () => PROJECT;
  stub.outputs = async () => ({
    stages: [{ stage: "启动", deliverables: [{ code: "D1", title: "现状差距分析", status: "signed", signed: true,
      components: [{ id: "D1-C01", name: "范围确认单", format: "docx", default: true, client_signs: true },
        { id: "D1-C09", name: "外包方案", format: "pptx", default: false }] }] }],
    closeout: [{ id: "R-C01", name: "项目复盘", format: "docx", default: true }],
  });
  stub.exportStage = vi.fn(async () => ({ name: "BANK-A-启动阶段包.zip" }));
  const c = await render(<OutputPage code="BANK-A" />);
  const t = c.querySelector('table[aria-label="交付件总表"]');
  expect(c.innerHTML).not.toContain("D1-C0");
  expect([...c.querySelectorAll(".mono")].map((m) => m.textContent)).not.toContain("D1");
  expect(t.querySelector("tbody tr td:nth-child(6)").textContent).toBe("Word · PPT");   // issue 2033：前面加了 所在节点 / 起草 / 复核 / 签署
  await act(async () => [...c.querySelectorAll("button")].find((b) => b.textContent === "导出阶段包 · 启动").click());
  expect(stub.exportStage).toHaveBeenCalledWith("BANK-A", "启动");
  expect(c.textContent).toContain("已导出 BANK-A-启动阶段包.zip");
});

test("抽屉：✕ 关闭，“查看全部”跳子页面", async () => {
  const onClose = vi.fn();
  const c = await render(<Drawer title="证据缺口" onClose={onClose} more={{ to: "/project/BANK-A/input", label: "查看全部" }}><p>BANK-A 机房</p></Drawer>);
  expect(c.querySelector("dialog[open]")?.getAttribute("aria-label")).toBe("证据缺口");
  expect(c.querySelector('a[href="/project/BANK-A/input"]').textContent).toBe("→ 查看全部");
  await act(async () => c.querySelector('button[aria-label="关闭"]').click());
  expect(onClose).toHaveBeenCalledTimes(1);
});

// ---- 四期 A26 交付件页四模式 ----
const { default: Deliverable } = await import("./Deliverable.jsx");
const { modeOf, separationNote, reviseNote, statusLabel, nowTodos } = await import("../delivModes.js");

test("交付件模式：由状态推出 ① 起草 ② 评审与修订 ③ 定稿签署 ④ 客户确认", () => {
  expect(modeOf({ status: "drafting" }, { status: "drafting", latest_review: null })).toBe(0);
  expect(modeOf({}, { status: "drafting", latest_review: { id: 1 } })).toBe(1);
  expect(modeOf({}, { status: "drafting", latest_review: null }, { status: "running" })).toBe(1);
  expect(modeOf({}, { status: "review" })).toBe(2);
  expect(modeOf({}, { status: "signed" })).toBe(3);
  expect(separationNote({ separation_exempt: true })).toContain("对内");
  expect(separationNote({ drafters: ["u2"], last_modifiers: ["u3"] })).toContain("u2、u3");
  expect(reviseNote({ status: "done", handoff: true, max_rounds: 2, mechanical_open: 1 })).toContain("转人工");
});

const DELIV = {
  code: "D4", title: "差距分析报告", status: "review", revision: 1, updated_by: "u2", updated_at: "2026-11-25T08:00:00Z",
  sections: [], totals: { evidence: 0, knowledge: 0, inferred: 0, knowledge_updates: 0 }, edit: "doc",
  tabs: [{ format: "docx", label: "现状评估报告 · Word", view: "doc", components: ["现状评估报告"] },
    { format: "xlsx", label: "发现表、成熟度初判 · Excel", view: "findings", components: ["发现表", "成熟度初判"] },
    { format: "pptx", label: "分析汇报 PPT", view: "slides", components: ["分析汇报 PPT"] }],
};
const SO = {
  deliverable: "D4", status: "review", revision: 1, gate: true, reasons: [], latest_review: null, history: [],
  drafters: ["u1"], last_modifiers: ["u1"], separation_exempt: false, merged: false, merged_ready: false,
  sign_block: "写签分离：你是 D4 的起草人和最后修改人，不能签署自己写的对客户交付件，请由本项目另一位项目经理签署",
};
function stubDeliverable(d, so) {
  stub.project = async () => ({ ...PROJECT, deliverables: [{ code: d.code, title: d.title, status: d.status }] });
  stub.members = async () => [{ username: "u1", project_role: "manager" }];
  stub.deliverable = async () => d;
  stub.signoff = async () => so;
  stub.projectConfirmations = async () => [];
  stub.deliverableForm = async () => null;
  stub.reviseState = async () => ({ status: "", max_rounds: 2, mechanical_open: 0, pending_feedback: 0, handoff: false });
}

test("交付件页 ③ 定稿签署：写签分离时签署按钮禁用并给出中文原因", async () => {
  stubDeliverable(DELIV, SO);
  const c = await render(<Deliverable code="BANK-A" dcode="D4" />);
  expect(c.querySelector('[aria-label="状态"]').textContent).toBe("待签署");
  expect(c.querySelector('[aria-label="交付件模式"]')).toBeNull();   // A55：一个状态，不再列模式条
  expect(c.textContent).toContain("不能签署自己写的对客户交付件");
  const sign = [...c.querySelectorAll("button")].find((b) => b.textContent === "签署");
  expect(sign.disabled).toBe(true);
});

test("issue 1231 交付件页一个“导出”按钮打开统一导出框，选内部版导出后提示已自动登记", async () => {
  stubDeliverable({ ...DELIV, sections: [{ seq: 1, title: "现状概述", current_version: 1, unresolved: [], knowledge_updates: [] }] }, SO);
  const calls = [];
  stub.exportWord = async (code, dcode, edition) => { calls.push([code, dcode, edition]); return { name: "BANK-A-差距分析.docx", exportId: "AB12CD34" }; };
  stub.exportPrecheck = async () => ({ items: [{ key: "qualification", name: "资质用语与机密级", level: "ok", detail: "未出现" }],
    format: [], blocked: false, warnings: 0 });   // #1277 导出前自动检查
  const c = await render(<Deliverable code="BANK-A" dcode="D4" />);
  const btns = () => [...c.querySelectorAll("button")];
  expect(btns().some((b) => b.textContent === "导出 Word")).toBe(false);
  await act(async () => btns().find((b) => b.textContent === "导出").click());
  const dlg = c.querySelector("dialog");
  expect(dlg.getAttribute("aria-label")).toContain("导出：");
  const internal = [...dlg.querySelectorAll('input[type="radio"]')].find((r) => r.closest("label").textContent.includes("内部版"));
  await act(async () => internal.click());
  expect(dlg.textContent).toContain("导出前自动检查");
  await act(async () => [...dlg.querySelectorAll("button")].find((b) => b.textContent === "导出").click());
  expect(calls).toEqual([["BANK-A", "D4", "internal"]]);
  expect(c.querySelector("dialog")).toBeNull();
  expect(c.textContent).toContain("已自动登记");
});

test("A83 按章复核：等你复核的章看修订痕迹后复核通过；写过的章提前提示要别人复核", async () => {
  const sent = [];
  const so = { ...SO, sign_block: "", reviewable: [{ seq: 2, title: "主要差距", version: 2, author: "u2", waiting: ["u2"] }], sign_conflicts: [] };
  stubDeliverable({ ...DELIV, sections: [{ seq: 2, title: "主要差距", current_version: 2, unresolved: [], knowledge_updates: [] }] }, so);
  stub.sectionDiff = async () => ({ diff: ["--- v1", "+++ v2", "@@ -1 +1 @@", "-旧", "+新"] });
  stub.reviewSection = async (code, dcode, seq, version) => { sent.push([seq, version]); return so; };
  const c = await render(<Deliverable code="BANK-A" dcode="D4" />);
  expect(c.textContent).toContain("复核第 2 章（u2 写的第 2 版）");
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "看修订痕迹").click(); });
  expect(c.querySelector('[aria-label="版本差异"]').textContent).toContain("+新");
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "复核通过").click(); });
  expect(sent).toEqual([[2, 2]]);
  const rows = nowTodos({ d: { sections: [{ seq: 1 }] }, so: { status: "drafting", gate: true, reasons: [], sign_conflicts: [1, 3], sign_block: "x" }, isManager: true });
  expect(rows.find((x) => x.key === "sep").text).toBe("你起草或改过第 1、3 章，需另一位项目经理复核后才能签");
  expect(nowTodos({ d: { sections: [{ seq: 1 }] }, so: { status: "drafting", gate: true, sign_conflicts: [1], reviewable: [{ seq: 1 }] } })
    .some((x) => x.key === "sep" || x.act === "section-review")).toBe(false);   // 非项目经理不显示
});

test("issue 2075 按章复核：上一章复核通过的回包晚到，不收起已点开的下一章", async () => {
  const so = { ...SO, sign_block: "", sign_conflicts: [], reviewable: [1, 2].map((seq) => ({ seq, title: `第${seq}章`, version: 2, author: "u2", waiting: ["u2"] })) };
  stubDeliverable({ ...DELIV, sections: [1, 2].map((seq) => ({ seq, title: `第${seq}章`, current_version: 2, unresolved: [], knowledge_updates: [] })) }, so);
  stub.sectionDiff = async () => ({ diff: ["--- v1", "+++ v2", "@@ -1 +1 @@", "-旧", "+新"] });
  let release;
  stub.reviewSection = () => new Promise((r) => { release = () => r(so); });
  const c = await render(<Deliverable code="BANK-A" dcode="D4" />);
  const look = () => [...c.querySelectorAll("button")].find((b) => b.textContent === "看修订痕迹");
  await act(async () => { look().click(); });
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "复核通过").click(); });
  await act(async () => { look().click(); });   // 第 1 章回包未到，先点开第 2 章
  expect(c.querySelector('[aria-label="复核第 2 章"]')).not.toBeNull();
  await act(async () => { release(); });
  expect(c.querySelector('[aria-label="复核第 2 章"]')).not.toBeNull();
});

test("六期 1133 深度交付：知识专家看到审阅行，项目经理签署被专家审阅拦住，成员看到等专家", () => {
  const d = { sections: [{ seq: 1 }] };
  const so = { status: "review", gate: true, reasons: [], expert_required: true, expert_block: "深度交付：须经知识专家审阅通过后才能签署" };
  expect(nowTodos({ d, so: { ...so, can_expert_review: true } }).map((x) => x.act)).toContain("expert");
  const sign = nowTodos({ d, so, isManager: true }).find((x) => x.key === "sign");
  expect(sign.hint).toContain("知识专家审阅");
  expect(nowTodos({ d, so }).find((x) => x.key === "sign").text).toBe("等知识专家审阅");
  expect(nowTodos({ d, so: { ...so, expert_block: "", expert_required: false } }).find((x) => x.key === "sign").text).toBe("等项目经理签署");
});

test("六期 1308 标准深度签署后抽检：被抽中且本人可审的知识专家看到抽检行，其他人不显示", () => {
  const d = { sections: [{ seq: 1 }] };
  const so = { status: "signed", gate: false, reasons: [], sample_pending: true };
  const row = nowTodos({ d, so: { ...so, can_sample_review: true } }).find((x) => x.act === "sample");
  expect(row.text).toBe("知识专家事后抽检");
  expect(row.hint).toContain("质量事件");
  expect(nowTodos({ d, so }).some((x) => x.act === "sample")).toBe(false);
});

test("六期 1888 严格保护项目签署前审阅：审阅行标明只看摘要卡版本，标准保护不标", () => {
  const d = { sections: [{ seq: 1 }] };
  const so = { status: "review", gate: true, reasons: [], expert_required: true, can_expert_review: true, expert_block: "深度交付：须经知识专家审阅通过后才能签署" };
  const strict = nowTodos({ d, so: { ...so, review_basis: "summary_cards" } }).find((x) => x.act === "expert");
  expect(strict.hint).toContain("只看摘要卡版本");
  expect(strict.hint).toContain("审阅通过后项目经理才能签");
  expect(nowTodos({ d, so: { ...so, review_basis: "evidence" } }).find((x) => x.act === "expert").hint).not.toContain("摘要卡");
});

test("交付件页 ④ 客户确认：录入客户意见生成确认卡", async () => {
  const sent = [];
  stubDeliverable({ ...DELIV, status: "signed", sections: [{ seq: 1, title: "现状概述", current_version: 1, unresolved: [], knowledge_updates: [] }] },
    { ...SO, status: "signed", sign_block: "" });
  stub.clientFeedback = async (code, dcode, items) => { sent.push(items); return { confirmations: [11] }; };
  const c = await render(<Deliverable code="BANK-A" dcode="D4" />);
  expect(c.querySelector('[aria-label="状态"]').textContent).toBe("已签署");
  const box = c.querySelector('textarea[aria-label="第 1 条客户意见"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(box, "BANK-A 希望写明白班人数口径");
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const btn = [...c.querySelectorAll("button")].find((b) => b.textContent === "录入客户意见");
  await act(async () => { btn.click(); });
  expect(sent).toEqual([[{ section: null, text: "BANK-A 希望写明白班人数口径" }]]);
  expect(c.textContent).toContain("已录入 1 条客户意见");
});

test("提交送签后提示等项目经理签署，并给下一份未起草的交付件和回驾驶舱（issue 965 CS21）", async () => {
  const sent = [];
  stubDeliverable({ ...DELIV, status: "drafting", sections: [{ seq: 1, title: "现状概述", current_version: 1, unresolved: [], knowledge_updates: [] }] },
    { ...SO, status: "drafting", sign_block: "" });
  stub.project = async () => ({ ...PROJECT, deliverables: [{ code: "D3", title: "访谈纪要", status: "signed" },
    { code: "D4", title: "差距分析报告", status: "drafting" }, { code: "D5", title: "整改建议", status: "not_started" }] });
  stub.signoffAction = async (...a) => { sent.push(a[2]); stub.signoff = async () => ({ ...SO, status: "review", sign_block: "" }); return {}; };
  const c = await render(<Deliverable code="BANK-A" dcode="D4" />);
  expect(c.textContent).not.toContain("已提交，等项目经理签署");
  const btn = [...c.querySelectorAll('[aria-label="现在要你做"] button')].find((b) => b.textContent === "提交签署");
  await act(async () => { btn.click(); });
  expect(sent).toEqual(["submit"]);
  const box = c.querySelector('[aria-label="提交后下一步"]');
  expect(box.textContent).toContain("已提交，等项目经理签署");
  const links = [...box.querySelectorAll("a")].map((a) => [a.textContent, a.getAttribute("href")]);
  expect(links).toEqual([["接着写 D5 整改建议", "/project/BANK-A/n4-plan?d=D5"], ["回驾驶舱", "/project/BANK-A"]]);
});

test("D3 核对并签署：门禁 0 问题才给合并签；有问题回到逐条核对（走提交签署），不留灰按钮死路（issue 1962 r15）", () => {
  const d = { sections: [{ seq: 1 }] };
  const ready = nowTodos({ d, so: { status: "drafting", gate: true, reasons: [], merged: true, merged_ready: true }, isManager: true });
  expect(ready.map((x) => x.act)).toContain("merged");
  const notReady = nowTodos({ d, so: { status: "drafting", gate: true, reasons: [], merged: true, merged_ready: false }, isManager: true });
  expect(notReady.map((x) => x.act)).not.toContain("merged");
  expect(notReady.find((x) => x.act === "submit")).toMatchObject({ text: "提交项目经理签署", wait: false });
});

const REGEN = "评审有 1 项“重要”问题：D3 只读，须重新生成后重新评审再签，不能带“重要”项签署";

test("D3 只读评审有“重要”项：不给签、不给提交，只给项目经理“重新生成”（issue 2301 / issue 2263 第 6 项）", () => {
  const d = { sections: [{ seq: 1 }] };
  const so = { status: "drafting", gate: false, reasons: [REGEN], merged: true, merged_ready: false };
  const pm = nowTodos({ d, so, isManager: true, edit: "tool" });
  expect(pm.map((x) => x.act)).not.toContain("merged");
  expect(pm.find((x) => x.act === "regenerate")).toMatchObject({ text: REGEN, wait: false });
  expect(pm.find((x) => x.act === "submit")).toMatchObject({ wait: true });          // 提交签署是灰的，出路是“重新生成”
  const member = nowTodos({ d, so, isManager: false, edit: "tool" });
  expect(member.map((x) => x.act)).not.toContain("regenerate");
  expect(member.find((x) => x.text === REGEN)).toMatchObject({ wait: true, hint: "等项目经理重新生成" });
});

test("D3 页点“重新生成”发起只生成 D3 的运行（issue 2301）", async () => {
  const calls = [];
  stubDeliverable({ ...DELIV, code: "D3", title: "事实清单", status: "drafting", edit: "tool" },
    { ...SO, deliverable: "D3", status: "drafting", gate: false, reasons: [REGEN], separation_exempt: true, merged: true, merged_ready: false, sign_block: "" });
  stub.batchCandidates = async () => [];
  stub.regenerateFacts = async (code) => { calls.push(code); return { id: 9, chain: "facts-only", status: "queued" }; };
  const c = await render(<Deliverable code="BANK-A" dcode="D3" />);
  const btns = () => [...c.querySelectorAll('[aria-label="现在要你做"] button')];
  expect(btns().some((b) => b.textContent === "核对并签署")).toBe(false);
  const regen = btns().find((b) => b.textContent === "重新生成");
  expect(regen.disabled).toBe(false);
  await act(async () => { regen.click(); });
  expect(calls).toEqual(["BANK-A"]);
});

test("D3 批量签：只能勾选门禁 0 问题的，签后逐份回报", async () => {
  const signed = [];
  stubDeliverable({ ...DELIV, code: "D3", title: "访谈纪要", status: "drafting" },
    { ...SO, deliverable: "D3", status: "drafting", separation_exempt: true, merged: true, merged_ready: true, sign_block: "" });
  stub.batchCandidates = async () => [
    { project: "BANK-A", deliverable: "D3", title: "访谈纪要", ready: true, reasons: [] },
    { project: "GRID-B", deliverable: "D3", title: "访谈纪要", ready: false, reasons: ["质量门禁还有问题，请回到逐条核对"] },
  ];
  stub.batchSign = async (items) => { signed.push(items); return [{ project: "BANK-A", deliverable: "D3", ok: true }]; };
  const c = await render(<Deliverable code="BANK-A" dcode="D3" />);
  expect(c.textContent).toContain("对内交付件，不要求写签分离");
  expect([...c.querySelectorAll('[aria-label="现在要你做"] button')].some((b) => b.textContent === "核对并签署")).toBe(true);
  const boxes = c.querySelectorAll('section[aria-label="调研事实清单批量签"] input[type=checkbox]');
  expect(boxes[1].disabled).toBe(true);
  await act(async () => { boxes[0].click(); });
  const btn = [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith("签署选中的"));
  await act(async () => { btn.click(); });
  expect(signed).toEqual([[{ project: "BANK-A", deliverable: "D3" }]]);
  expect(c.textContent).toContain("BANK-A 已签");
});

test("按表单成稿：每个输入框下有填写示例；已预填章节收起，表格逐格编辑", async () => {
  const { default: DeliverableForm } = await import("../components/DeliverableForm.jsx");
  const form = { code: "D1", title: "启动包", writable: true, sections: [
    { title: "项目概况", fixed: "", fields: [
      { key: "goal", label: "项目目标", type: "textarea", required: true, max: 2000, default: "", example: "帮助 BANK-A 建立安全运营体系" }] },
    { title: "风险与变更管理", fixed: "", fields: [
      { key: "risks", label: "主要风险与应对", type: "table", columns: ["风险", "应对"], required: false, max: 4000,
        default: "访谈难排期｜提前锁定", example: "资料滞后｜每周跟踪" }] },
  ] };
  const el = await render(<DeliverableForm code="BANK-A" dcode="D1" form={form} onDone={() => {}} onCancel={() => {}} />);
  const ex = [...el.querySelectorAll(".form-ex")].map((x) => x.textContent);
  expect(ex).toEqual(["示例：帮助 BANK-A 建立安全运营体系", "示例：资料滞后｜每周跟踪"]);
  expect(el.querySelector("details summary").textContent).toContain("已预填");
  expect(el.querySelector('table[aria-label="主要风险与应对"] input').value).toBe("访谈难排期");
});

test("按表单成稿：从合同导入后回填表单（含表格），等顾问核对再成稿", async () => {
  const { default: DeliverableForm } = await import("../components/DeliverableForm.jsx");
  const sent = [];
  stub.importContract = async (code, dcode, file) => { sent.push([code, dcode, file.name]); return { job_id: 1, status: "queued" }; };
  stub.contractImport = async () => ({ status: "done", error: "", values: { goal: "建立 BANK-A 安全运营体系", risks: "资料滞后｜每周跟踪", nope: "x" } });
  const form = { code: "D1", title: "启动包", writable: true, sections: [
    { title: "项目概况", fixed: "", fields: [{ key: "goal", label: "项目目标", type: "textarea", required: true, max: 2000, default: "" }] },
    { title: "风险与变更管理", fixed: "", fields: [
      { key: "risks", label: "主要风险与应对", type: "table", columns: ["风险", "应对"], required: false, max: 4000, default: "" }] },
  ] };
  const el = await render(<DeliverableForm code="BANK-A" dcode="D1" form={form} onDone={() => {}} onCancel={() => {}} />);
  const input = el.querySelector('input[aria-label="合同文件"]');
  const file = new File(["合同"], "合同.docx");
  Object.defineProperty(input, "files", { value: [file] });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(sent).toEqual([["BANK-A", "D1", "合同.docx"]]);
  expect(el.querySelector("textarea").value).toBe("建立 BANK-A 安全运营体系");
  expect(el.querySelector('table[aria-label="主要风险与应对"] input').value).toBe("资料滞后");
  expect(el.textContent).toContain("已从合同回填 2 项");
});

test("项目成员：项目经理不用输入就能看到全部可加入的同事，勾选后一次添加", async () => {
  const added = [];
  stub.members = async () => [{ username: "u1", display_name: "经理甲", project_role: "manager" }];
  stub.lookupUsers = async (q) => [{ username: "u1", display_name: "经理甲" }, { username: "u2", display_name: "顾问乙" },
    { username: "u3", display_name: "顾问丙" }].filter((u) => !q || u.display_name.includes(q));
  stub.putMember = async (code, username, role) => { added.push([username, role]); return [{ username: "u1", display_name: "经理甲", project_role: "manager" }]; };
  const c = await render(<Members code="BANK-A" />);
  await act(async () => { await new Promise((r) => setTimeout(r, 350)); });
  const pick = c.querySelector('[aria-label="可添加的同事"]');
  expect([...pick.querySelectorAll("label")].map((l) => l.textContent)).toEqual(["顾问乙u2", "顾问丙u3"]);
  const boxes = pick.querySelectorAll("input[type=checkbox]");
  await act(async () => { boxes[0].click(); boxes[1].click(); });
  const btn = [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith("添加选中的 2 人"));
  await act(async () => btn.click());
  expect(added).toEqual([["u2", "member"], ["u3", "member"]]);
});

// 交付设置（原项目设置页）的立项提示测试移到 delivery.test.jsx（六期 A171）

const D1_FORM = { code: "D1", title: "启动包", writable: true, sections: [
  { title: "项目概况", fixed: "", fields: [{ key: "goal", label: "项目目标", type: "textarea", required: true, max: 2000, default: "" }] }] };

test("启动包两种成稿入口：大纲上方并排“从合同生成”“按表单成稿”，选了合同文件即交给表单去抽取", async () => {
  const { StartChoices } = await import("../components/DeliverableForm.jsx");
  const calls = [];
  const el = await render(<StartChoices form={D1_FORM} onForm={() => calls.push("form")} onContract={(f) => calls.push(f.name)} />);
  const box = el.querySelector('[aria-label="成稿方式"]');
  expect(box.textContent).toContain("按合同生成");
  const btn = [...box.querySelectorAll("button")].find((b) => b.textContent === "按表单成稿");
  await act(async () => btn.click());
  const input = box.querySelector('input[aria-label="合同文件"]');
  Object.defineProperty(input, "files", { value: [new File(["合同"], "合同.docx")] });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(calls).toEqual(["form", "合同.docx"]);
});

test("五期 A77：有已核对的合同要点卡时不再给“按合同生成”，表单里说明已按要点卡预填", async () => {
  const { StartChoices, default: DeliverableForm } = await import("../components/DeliverableForm.jsx");
  const form = { ...D1_FORM, card: { version: 2, provisional: false } };
  const el = await render(<StartChoices form={form} onForm={() => {}} onContract={() => {}} />);
  const box = el.querySelector('[aria-label="成稿方式"]');
  expect(box.textContent).toContain("按表单成稿");
  expect(box.textContent).not.toContain("按合同生成");
  expect(box.querySelector('input[aria-label="合同文件"]')).toBeNull();
  const f = await render(<DeliverableForm code="BANK-A" dcode="D1" form={form} onDone={() => {}} onCancel={() => {}} />);
  expect(f.querySelector('input[aria-label="合同文件"]')).toBeNull();
  expect(f.textContent).toContain("已按合同要点卡（第 2 版）预填");
  const tmp = await render(<DeliverableForm code="BANK-A" dcode="D1" form={{ ...D1_FORM, card: { version: 1, provisional: true } }}
    onDone={() => {}} onCancel={() => {}} />);
  expect(tmp.textContent).toContain("先行启动临时要点卡");
});

test("启动包两种成稿入口：已有正文时不给按钮，说明原因（表单只用于首次成稿）", async () => {
  const { StartChoices } = await import("../components/DeliverableForm.jsx");
  const el = await render(<StartChoices form={{ ...D1_FORM, writable: false }} onForm={() => {}} onContract={() => {}} />);
  const box = el.querySelector('[aria-label="成稿方式"]');
  expect(box.querySelectorAll("button").length).toBe(0);
  expect(box.textContent).toContain("已有正文");
});

test("按表单成稿：带着合同文件打开时，一打开就开始抽取并回填", async () => {
  const { default: DeliverableForm } = await import("../components/DeliverableForm.jsx");
  const sent = [];
  stub.importContract = async (code, dcode, file) => { sent.push(file.name); return { job_id: 1, status: "queued" }; };
  stub.contractImport = async () => ({ status: "done", error: "", values: { goal: "建立 BANK-A 安全运营体系" } });
  const el = await render(<DeliverableForm code="BANK-A" dcode="D1" form={D1_FORM} initialFile={new File(["合同"], "合同.docx")}
    onDone={() => {}} onCancel={() => {}} />);
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(sent).toEqual(["合同.docx"]);
  expect(el.querySelector("textarea").value).toBe("建立 BANK-A 安全运营体系");
});

const LAYOUT = (path) => render(<Routes><Route path="/project/:code" element={<ProjectLayout />}>
  <Route index element={<p>驾驶舱</p>} /><Route path="settings" element={<p>设置</p>} /></Route></Routes>, path);

test("issue 976（54-v4 定稿）：项目页头入口统一叫“交付管理”，不再叫“项目管理”", async () => {
  stub.members = async () => [];
  const c = await render(<Routes><Route path="/project/:code" element={<><ProjectRail code="BANK-A" /><ProjectLayout /></>}>
    <Route index element={<p>驾驶舱</p>} /></Route></Routes>, "/project/BANK-A");
  expect(c.querySelector('main a[href="/project/BANK-A/pm"], .pnl a[href="/project/BANK-A/pm"]')).toBeNull();
  // 六期 A127：入口在左栏“项目管理”组（交付管理一页四页签），页头不再另放按钮
  expect(c.querySelector('[aria-label="项目管理"] a[href="/project/BANK-A/docs"]')?.textContent).toBe("交付管理");
  expect(c.querySelector('[aria-label="项目管理"]').textContent).not.toContain("项目管理");
});

test("issue 1223（54-v4 STRICTBAR）：严格保护项目各页页头下一条“严格保护 · 只收摘要卡”提示条，标准保护不出", async () => {
  stub.members = async () => [];
  stub.project = async () => ({ ...PROJECT, code: "GRID-B", tier: "strict" });
  let c = await LAYOUT("/project/GRID-B/settings");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const bar = c.querySelector('[aria-label="严格保护提示"]');
  expect(bar?.className).toContain("sbn");
  expect(bar.textContent).toContain("严格保护 · 只收摘要卡");
  expect(bar.textContent).toContain("资料不出客户现场");
  expect(bar.textContent).toContain("【单位A】");
  act(() => root.unmount()); el.remove();
  stub.project = async () => ({ ...PROJECT, tier: "standard" });
  c = await LAYOUT("/project/BANK-A");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(c.querySelector('[aria-label="严格保护提示"]')).toBeNull();
});

test("配人提示：项目经理进项目时项目里只有他一人，顶部提示去设置加成员（项目经理是别人立的项也一样）", async () => {
  stub.members = async () => [{ username: "u1", display_name: "经理甲", project_role: "manager" }];
  const c = await LAYOUT("/project/BANK-A");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const tip = c.querySelector('[aria-label="待配项目成员"]');
  expect(tip?.textContent).toContain("还没有其他成员");
  expect(tip.querySelector('a[href="/project/BANK-A/settings?new=1"]')).toBeTruthy();
});

test("配人提示：已有其他成员、不是项目经理、或已在设置页时都不出", async () => {
  stub.members = async () => [{ username: "u1", project_role: "manager" }, { username: "u2", project_role: "member" }];
  let c = await LAYOUT("/project/BANK-A");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(c.querySelector('[aria-label="待配项目成员"]')).toBeNull();
  act(() => root.unmount()); el.remove();
  stub.members = async () => [{ username: "u9", project_role: "manager" }];
  c = await LAYOUT("/project/BANK-A");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(c.querySelector('[aria-label="待配项目成员"]')).toBeNull();
  act(() => root.unmount()); el.remove();
  stub.members = async () => [{ username: "u1", project_role: "manager" }];
  c = await LAYOUT("/project/BANK-A/settings");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(c.querySelector('[aria-label="待配项目成员"]')).toBeNull();
});

test("写大纲那一行右边直接并排“按表单成稿”“按合同生成”，不用展开（负责人 11-28）", async () => {
  const calls = [];
  const d = { sections: [] };
  const el = await render(<Toc d={d} seq={0} onPick={() => {}} editable onOutline={async () => {}}
    form={D1_FORM} onForm={() => calls.push("form")} onContract={(f) => calls.push(f.name)} />);
  const row = el.querySelector('[aria-label="目录"] .sb');
  const labels = [...row.querySelectorAll("button, label")].map((b) => b.textContent.trim());
  expect(labels).toEqual(["写大纲", "按表单成稿", "按合同生成"]);
  await act(async () => [...row.querySelectorAll("button")].find((b) => b.textContent === "按表单成稿").click());
  const input = row.querySelector('input[aria-label="合同文件"]');
  Object.defineProperty(input, "files", { value: [new File(["合同"], "合同.docx")] });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(calls).toEqual(["form", "合同.docx"]);
});

// ---- 五期 A55 交付件页四样统一：现在要你做 / 预览页签 / 待确认卡 / 一个状态；工具类只读、文稿类标人工定稿 ----
test("A55 一个状态 + 现在要你做：一行一件，核对通过不显示，做完消失", () => {
  const sec = [{ seq: 1, title: "现状", current_version: 1, unresolved: [], knowledge_updates: [] }];
  expect(statusLabel({ sections: [] }, { status: "drafting" })).toBe("起草中");
  expect(statusLabel({ sections: [] }, { status: "not_started" })).toBe("未开始");
  expect(statusLabel({}, { status: "review" })).toBe("待签署");
  expect(statusLabel({}, { status: "signed" })).toBe("已签署");
  // 没正文：只有一行“等待起草”
  expect(nowTodos({ d: { sections: [] }, so: { status: "not_started" } }).map((x) => x.text)).toEqual(["等待起草"]);
  // 起草中：卡片、核对没过的原因、提交各一行；门禁过了只剩“审一遍”和“提交”
  const rows = nowTodos({ d: { sections: sec }, so: { status: "drafting", gate: false, reasons: ["还没有完成的质量评审", "评审 Agent 提出 2 项阻断问题未处理：修改后重新评审，或由项目经理写理由驳回"] }, cards: 3 });
  expect(rows.map((x) => x.act || x.key)).toEqual(["cards", "read", "review", "blocking", "submit"]);
  expect(rows[0].text).toBe("处理 3 张待确认卡");
  expect(rows.at(-1).text).toBe("提交签署（还差 2 项）");
  const ok = nowTodos({ d: { sections: sec }, so: { status: "drafting", gate: true, reasons: [] } });
  expect(ok.map((x) => x.text)).toEqual(["审一遍正文", "提交项目经理签署"]);
  // 工具类不出“审一遍正文”
  expect(nowTodos({ d: { sections: sec }, so: { status: "drafting", gate: true, reasons: [] }, edit: "tool" }).map((x) => x.key)).toEqual(["submit"]);
  // 待签署：项目经理看到“签署”，其他人只看到等待
  expect(nowTodos({ d: { sections: sec }, so: { status: "review", gate: true }, isManager: true })[0].act).toBe("sign");
  expect(nowTodos({ d: { sections: sec }, so: { status: "review", gate: true } })[0].text).toBe("等项目经理签署");
  // 已签署且无变化：没有要做的事
  expect(nowTodos({ d: { sections: sec }, so: { status: "signed" } })).toEqual([]);
});

test("A55 交付件页：不显示程序核对面板、来源标注、模式条、生成方式；文稿类章节标人工定稿", async () => {
  stubDeliverable({ ...DELIV, status: "drafting", sections: [
    { seq: 1, title: "现状概述", current_version: 2, unresolved: [], knowledge_updates: [], human_final: true }] },
  { ...SO, status: "drafting", gate: true, sign_block: "" });
  stub.reviewList = async () => ({ ...RL, items: [], sections: [] });
  stub.section = async () => ({ seq: 1, title: "现状概述", current_version: 2, version: 2, body: "BANK-A 值班交接为纸质记录 [O-01] [L2-OPS-SOC-TPL-001]。",
    sources: { evidence: [{ ref: "O-01", found: true }] }, note: "", author: "u1", agent_code: "", created_at: null, versions: [], blocks: [{ i: 0 }] });
  const c = await render(<Deliverable code="BANK-A" dcode="D4" />);
  for (const label of ["质量门禁", "来源构成", "本章来源", "交付件模式", "签署流程", "项目定制项"]) {
    expect(c.querySelector(`[aria-label="${label}"]`)).toBeNull();
  }
  expect(c.textContent).not.toContain("按段看来源");
  expect(c.textContent).not.toContain("report-writer");
  const doc = c.querySelector('[aria-label="章节正文"]');
  expect(doc.textContent).toContain("纸质记录");
  expect(doc.textContent).not.toContain("O-01");
  expect(doc.querySelector("sup.src")).toBeNull();
  expect(doc.textContent).toContain("人工定稿");
  expect(c.querySelector('[aria-label="目录"]').textContent).toContain("人工定稿");
  expect([...c.querySelectorAll('[aria-label="组件切换"] button')].map((b) => b.textContent))
    .toEqual(["现状评估报告 · Word", "发现表、成熟度初判 · Excel", "分析汇报 PPT"]);
  expect(c.querySelector('[aria-label="成熟度与符合性"]')).not.toBeNull();   // 五期 A74：成熟度图从分析页移到 D4
  expect(c.querySelector('[aria-label="现在要你做"]').textContent).toContain("提交项目经理签署");
  expect([...c.querySelectorAll("button")].some((b) => b.textContent === "修改本章")).toBe(true);
  expect([...c.querySelectorAll("button")].some((b) => b.textContent === "导入")).toBe(true);
});

test("A55 工具类交付件（D3）只读：没有改稿入口，提示改生成依据", async () => {
  stubDeliverable({ ...DELIV, code: "D3", title: "事实清单", status: "drafting", edit: "tool",
    tabs: [{ format: "xlsx", label: "事实清单表 · Excel", view: "table", components: ["事实清单表"] }, { format: "docx", label: "事实清单文稿 · Word", view: "doc", components: ["事实清单文稿"] }],
    sections: [{ seq: 1, title: "组织与人员", current_version: 1, unresolved: [], knowledge_updates: [], human_final: false }] },
  { ...SO, deliverable: "D3", status: "drafting", gate: true, sign_block: "" });
  stub.reviewList = async () => ({ ...RL, items: [], sections: [] });
  stub.section = async () => ({ seq: 1, title: "组织与人员", current_version: 1, version: 1, body: "值班 3 人", sources: {}, note: "", author: "u1", agent_code: "", created_at: null, versions: [] });
  const c = await render(<Deliverable code="BANK-A" dcode="D3" />);
  expect(c.textContent).toContain("只读：由程序按依据生成");
  expect(c.querySelector('[aria-label="事实清单表 · Excel"]').textContent).toContain("只读");
  await act(async () => { [...c.querySelectorAll('[aria-label="组件切换"] button')][1].click(); });
  expect(c.querySelector('[aria-label="章节正文"]').textContent).toContain("值班 3 人");
  const names = [...c.querySelectorAll("button")].map((b) => b.textContent);
  for (const n of ["修改本章", "写正文", "改大纲", "导入", "不满意，刷新"]) expect(names).not.toContain(n);
  expect(c.querySelector('[aria-label="审阅清单"]')).toBeNull();
  expect(c.textContent).not.toContain("人工定稿");
});

// ---- 五期 A56 只有你知道的 + 项目画像：字段由产品配置声明，立项与 D1 一次收齐，D5、D7、D8 自动带入 ----
test("A56 现在要你做：缺必填的“只有你知道的”出一行，起草前也问", () => {
  const sec = [{ seq: 1, title: "现状", current_version: 1, unresolved: [], knowledge_updates: [] }];
  expect(nowTodos({ d: { sections: [] }, so: { status: "not_started" }, ask: 2 }).map((x) => x.text)).toEqual(["补 2 项只有你知道的", "等待起草"]);
  expect(nowTodos({ d: { sections: sec }, so: { status: "drafting", gate: true, reasons: [] }, ask: 1 }).map((x) => x.key)).toEqual(["ask", "read", "submit"]);
  expect(nowTodos({ d: { sections: sec }, so: { status: "drafting", gate: true, reasons: [] } }).map((x) => x.key)).toEqual(["read", "submit"]);
});

test("A54 待确认卡进门禁：一键按推荐、提示卡只提醒、签署时显示按默认写法处数", () => {
  const sec = [{ seq: 1 }];
  const card = "还有 2 张影响正文的待确认卡未处理（方案取舍）：确认，或写理由不采纳后才能提交签署";
  const rows = nowTodos({ d: { sections: sec }, so: { status: "drafting", gate: false, reasons: [card], notes: ["另有 1 张提示卡未处理（不影响提交签署）"] }, cards: 2, recommended: 1 });
  expect(rows.map((x) => x.act || x.key)).toEqual(["accept-all", "read", "note-另有 1 张提示卡未处理（不影响提交签署）", "submit"]);
  expect(rows.at(-1).text).toBe("提交签署（还差 1 项）");
  const sign = nowTodos({ d: { sections: sec }, so: { status: "review", gate: true, defaulted: 2, defaulted_sections: [1, 3] }, isManager: true })[0];
  expect(sign.hint.startsWith("其中 2 处按默认写法（第 1、3 章）")).toBe(true);
});

test("A56 D5 页：项目画像已填的自动带入，只存改过的项", async () => {
  const saved = [];
  stubDeliverable({ ...DELIV, code: "D5", title: "设计方案", status: "drafting",
    sections: [{ seq: 1, title: "目标运营模型", current_version: 1, unresolved: [], knowledge_updates: [] }] },
  { ...SO, deliverable: "D5", status: "drafting", gate: true, sign_block: "" });
  stub.reviewList = async () => ({ ...RL, items: [], sections: [] });
  stub.section = async () => ({ seq: 1, title: "目标运营模型", current_version: 1, version: 1, body: "草稿", sources: {}, note: "", author: "u1", agent_code: "", created_at: null, versions: [] });
  stub.projectProfile = async (code, dcode) => (dcode === "D5" ? { missing: ["budget"], fields: [
    { key: "headcount_cap", label: "编制上限", hint: "例如 专职 6 人", required: true, profile: true, section: "目标运营模型", value: "专职 6 人" },
    { key: "budget", label: "预算区间与周期", hint: "例如 首年 300 万", required: true, profile: true, section: "", value: "" }] } : null);
  stub.saveProjectProfile = async (code, values) => { saved.push(values); return { changed: Object.keys(values) }; };
  const c = await render(<Deliverable code="BANK-A" dcode="D5" />);
  const panel = c.querySelector('[aria-label="只有你知道的"]');
  expect(panel.textContent).toContain("编制上限 * · 已从项目画像带入");
  expect(panel.querySelector('textarea[aria-label="编制上限"]').value).toBe("专职 6 人");
  expect(c.querySelector('[aria-label="现在要你做"]').textContent).toContain("补 1 项只有你知道的");
  const box = panel.querySelector('textarea[aria-label="预算区间与周期"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(box, "首年 300～500 万");
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { [...panel.querySelectorAll("button")].find((b) => b.textContent === "保存").click(); });
  expect(saved).toEqual([{ budget: "首年 300～500 万" }]);
});

// ---- issue 2202：回收完成关口放行后 D3 还没生成，页面给一行原因，不再静默 ----
test("issue 2202 D3 未生成：显示事实清单运行卡在哪", async () => {
  stubDeliverable({ ...DELIV, code: "D3", title: "事实清单", status: "not_started", sections: [],
    facts_hint: "事实清单运行在等确认卡（证据不足：本项目还没有访谈纪要或客户资料），处理确认卡后继续生成 D3" },
  { ...SO, deliverable: "D3", status: "drafting", gate: true, sign_block: "" });
  stub.reviewList = async () => ({ ...RL, items: [], sections: [] });
  const c = await render(<Deliverable code="BANK-A" dcode="D3" />);
  expect(c.querySelector('[aria-label="事实清单未生成原因"]').textContent).toContain("证据不足");
});

// ---- 五期 A57 定制项整份去掉：项目经理确认后变灰只读，不出“现在要你做” ----
test("A57 去掉的交付件：状态“已去掉”、说明定制项，无待办、无改稿入口", async () => {
  stubDeliverable({ ...DELIV, code: "D6", title: "实施计划", status: "not_started", dropped: 3,
    sections: [{ seq: 1, title: "路线图", current_version: 1, unresolved: [], knowledge_updates: [] }] },
  { ...SO, deliverable: "D6", status: "drafting", gate: true, sign_block: "" });
  stub.reviewList = async () => ({ ...RL, items: [], sections: [] });
  stub.section = async () => ({ seq: 1, title: "路线图", current_version: 1, version: 1, body: "草稿", sources: {}, note: "", author: "u1", agent_code: "", created_at: null, versions: [] });
  const c = await render(<Deliverable code="BANK-A" dcode="D6" />);
  expect(c.querySelector('[aria-label="状态"]').textContent).toBe("已去掉");
  expect(c.querySelector('[aria-label="已去掉"]').textContent).toContain("定制项 C-3");
  expect(c.querySelector('[aria-label="现在要你做"]')).toBeNull();
  expect(c.querySelector('[aria-label="只有你知道的"]')).toBeNull();
  const names = [...c.querySelectorAll("button")].map((b) => b.textContent);
  for (const n of ["修改本章", "写正文", "导入"]) expect(names).not.toContain(n);
});

// ---- 四期 A35 改稿：审阅清单、不满意刷新先问原因 ----
const RL = {
  round: 2, refresh: { status: "", error: "" }, refresh_max: 2,
  reasons: [{ reason: "事实不对", action: "fact", hint: "去改事实" }, { reason: "口径不对", action: "customization", hint: "写成定制项" },
    { reason: "结构不对", action: "outputs", hint: "调组件清单" }, { reason: "写得不好", action: "redraft", hint: "重新起草" }],
  sections: [{ seq: 1, title: "现状概述", version: 2, human_final: false, changed: true, stale: "", refresh_rounds: 1 },
    { seq: 2, title: "主要差距", version: 1, human_final: true, changed: false, stale: "", refresh_rounds: 0 }],
  items: [{ seq: 2, kind: "门禁提醒", hint: "Q-001 阻断：对客结论无证据", rank: 0, changed: false },
    { seq: 1, kind: "无来源句子", hint: "1 句没有来源标注", rank: 2, changed: true }],
};

test("交付件页 A35：审阅清单按风险列出、标人工定稿；不满意刷新先问原因", async () => {
  const sent = [];
  stubDeliverable({ ...DELIV, status: "drafting", sections: [
    { seq: 1, title: "现状概述", current_version: 2, unresolved: [], knowledge_updates: [] },
    { seq: 2, title: "主要差距", current_version: 1, unresolved: [], knowledge_updates: [] }] }, { ...SO, status: "drafting", sign_block: "" });
  stub.reviewList = async () => RL;
  stub.section = async () => ({ seq: 1, title: "现状概述", current_version: 2, version: 2, body: "正文 [O-01]", sources: {}, note: "", author: "u1", agent_code: "report-writer", created_at: null, versions: [] });
  stub.refreshDeliverable = async (code, dcode, reason, seq) => { sent.push([reason, seq]); return { reason, action: "customization", hint: "写成定制项", job_id: null, seqs: [], skipped: [], handoff: [] }; };
  const c = await render(<Deliverable code="BANK-A" dcode="D4" />);
  const list = c.querySelector('[aria-label="审阅清单"]');
  expect(list.textContent).toContain("第 1 章有改动");
  expect(list.textContent).toContain("人工定稿（刷新时跳过）：第 2 章");
  expect(list.querySelectorAll("li")[0].textContent).toContain("门禁提醒");
  const panel = c.querySelector('[aria-label="不满意刷新"]');
  expect(panel.textContent).toContain("回退到上一版");
  await act(async () => { [...panel.querySelectorAll("button")].find((b) => b.textContent === "不满意，刷新").click(); });
  await act(async () => { [...panel.querySelectorAll("button")].find((b) => b.textContent === "口径不对").click(); });
  expect(sent).toEqual([["口径不对", 1]]);
  expect(panel.textContent).toContain("写成定制项");
});

// ---- 四期 A35③ 按组件改稿：PPT 先选页再选元素、Excel 按行改并同步 ----
test("交付件页 A35③：切到 PPT 选页选元素改要点，切到 Excel 改优先级须写理由", async () => {
  const sent = [];
  stubDeliverable({ ...DELIV, status: "drafting", sections: [
    { seq: 1, title: "现状概述", current_version: 1, unresolved: [], knowledge_updates: [] }] }, { ...SO, status: "drafting", sign_block: "" });
  stub.reviewList = async () => ({ ...RL, items: [], sections: [] });
  stub.section = async () => ({ seq: 1, title: "现状概述", current_version: 1, version: 1, body: "正文 [O-01]", sources: {}, note: "", author: "u1", agent_code: "report-writer", created_at: null, versions: [] });
  stub.slidePages = async () => ({ code: "D4", actions: [], pages: [
    { no: 1, seq: 1, title: "1　现状概述", status: "", elements: [{ kind: "title", index: 0, text: "1　现状概述" }] },
    { no: 2, seq: 1, title: "1　现状概述 · 值守", status: "需更新", elements: [
      { kind: "title", index: 0, text: "1　现状概述 · 值守" }, { kind: "point", index: 0, text: "夜间无人值守" }] }] });
  stub.pageAction = async (code, dcode, no, body) => { sent.push(["page", no, body]); return { no, seq: 1, version: 2, status: "人工定稿", hint: "只改了 PPT 这一页对应的正文" }; };
  stub.findingRows = async () => ({ actions: [], priorities: ["高", "中", "低"], rows: [
    { fid: "F-01", control_code: "G-01", domain: "值守", item: "7×24 值守", current: "夜间无人值守", recommendation: "", priority: "高",
      conclusion: "unmet", status: "draft", editable: true, places: [{ deliverable: "D4", seq: 1, pages: [2] }] }] });
  stub.findingAction = async (code, fid, body) => { sent.push(["row", fid, body]); return { fid, op: body.action, synced: [{ deliverable: "D4", seq: 1, version: 3 }] }; };
  const c = await render(<Deliverable code="BANK-A" dcode="D4" />);
  const tabs = c.querySelector('[aria-label="组件切换"]');
  await act(async () => { [...tabs.querySelectorAll("button")].find((b) => b.textContent === "分析汇报 PPT").click(); });
  const ppt = c.querySelector('[aria-label="PPT 汇报"]');
  expect(ppt.textContent).toContain("需更新");
  await act(async () => { [...ppt.querySelectorAll('[aria-label="页缩略图"] button')][1].click(); });
  await act(async () => { [...ppt.querySelectorAll('[aria-label="当前页"] button')].find((b) => b.textContent.includes("夜间无人值守")).click(); });
  const input = ppt.querySelector('[aria-label="改后的文字"]');
  await act(async () => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, "夜间由外包值守"); input.dispatchEvent(new Event("input", { bubbles: true })); });
  await act(async () => { [...ppt.querySelectorAll("button")].find((b) => b.textContent === "改这一处").click(); });
  expect(sent[0]).toEqual(["page", 2, { action: "edit", element: "point", index: 0, text: "夜间由外包值守" }]);
  expect(ppt.textContent).toContain("标人工定稿");
  await act(async () => { [...tabs.querySelectorAll("button")].find((b) => b.textContent === "发现表、成熟度初判 · Excel").click(); });
  const xl = c.querySelector('[aria-label="Excel 发现表"]');
  expect(xl.textContent).toContain("PPT 第 2 页");
  await act(async () => { xl.querySelector("tbody tr").click(); });
  const btn = [...xl.querySelectorAll("button")].find((b) => b.textContent === "改优先级");
  expect(btn.disabled).toBe(true);
  const sel = xl.querySelector('[aria-label="优先级"]');
  const why = xl.querySelector('[aria-label="改优先级的理由"]');
  await act(async () => { sel.value = "中"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  await act(async () => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(why, "客户已有夜班外包合同"); why.dispatchEvent(new Event("input", { bubbles: true })); });
  await act(async () => { btn.click(); });
  expect(sent[1]).toEqual(["row", "F-01", { action: "priority", priority: "中", reason: "客户已有夜班外包合同" }]);
  expect(xl.textContent).toContain("同步到 差距分析报告 第 1 章");
});

// ---- 四期 A35② 选中一段给 2～3 种改法 ----
test("写稿助手 A35②：选中一段给几种改法，一键选用替换原区间", async () => {
  const { default: AssistPanel } = await import("../components/AssistPanel.jsx");
  const sel = { from: 0, to: 11, text: "值班台交接记录为纸质。" };
  const replaced = [];
  let sent;
  stub.assistSection = async (code, dcode, seq, body) => { sent = body;
    return { text: "【改法1】…", options: ["交接仍为纸质记录。", "值班交接靠纸质。"], sources: { counts: {}, unresolved: [] } }; };
  const c = await render(<AssistPanel code="BANK-A" dcode="D4" seq={1} getContext={() => sel.text} getRange={() => sel}
    onInsert={() => {}} onReplace={(t, x) => { replaced.push([t.text, x]); return true; }} request={null} />);
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "几种改法").click(); });
  const box = c.querySelector("textarea");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(box, "更直接");
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "给几种改法").click(); });
  expect(sent.mode).toBe("options");
  expect(sent.selection).toBe(sel.text);
  const list = c.querySelector('[aria-label="几种改法"]');
  expect(list.querySelectorAll("li").length).toBe(2);
  await act(async () => { [...list.querySelectorAll("button")].find((b) => b.textContent === "选用改法 2").click(); });
  expect(replaced).toEqual([[sel.text, "值班交接靠纸质。"]]);
  expect(c.textContent).toContain("回退这次改写");
});

// ---- 六期 issue 1586（总成 6.8 A3）：“知识有更新 · 重写本章”带要求打开写稿助手 ----
test("AC-kact-02：写稿助手：外部请求带 prompt 时预填要求框并锁定全章", async () => {
  const { default: AssistPanel } = await import("../components/AssistPanel.jsx");
  const body = "第 4 章正文。";
  const c = await render(<AssistPanel code="BANK-A" dcode="D4" seq={4} getContext={() => body} getRange={() => null}
    onInsert={() => {}} onReplace={() => true} request={{ from: 0, to: body.length, text: body, prompt: "按更新后的知识重写本章", at: 1 }} />);
  expect(c.querySelector("textarea").value).toBe("按更新后的知识重写本章");
});

// ---- 六期 issue 1586（总成 6.7 项目侧）：章头“依据已换版 · 看勘误”→ 勘误卡 → 保留并注明存新版本 ----
test("AC-kact-02 AC-fresh-08：在办章节依据换版：章头角标开勘误卡，保留并注明在受影响段末加注存新版本", async () => {
  const basis = { doc_id: "L3-X-001", ref: "L3-X-001", change: "basis", old: "L4-REG-009 已被替代", new: "某办法（2031 修订）" };
  stubDeliverable({ ...DELIV, status: "drafting", sections: [
    { seq: 1, title: "现状概述", current_version: 2, unresolved: [], knowledge_updates: [basis], human_final: false }] },
  { ...SO, status: "drafting", gate: true, sign_block: "" });
  stub.reviewList = async () => ({ ...RL, items: [], sections: [] });
  const body = "BANK-A 值班交接为纸质记录。" + String.fromCharCode(10, 10) + "日志应集中分析 [L3-X-001]。";
  stub.section = async () => ({ seq: 1, title: "现状概述", current_version: 2, version: 2, body,
    sources: {}, note: "", author: "u1", agent_code: "", created_at: null, versions: [] });
  const puts = [];
  stub.putSection = async (...a) => { puts.push(a); return {}; };
  const c = await render(<Deliverable code="BANK-A" dcode="D4" />);
  const badge = [...c.querySelectorAll("button")].find((b) => b.textContent.includes("依据已换版 · 看勘误"));
  expect(badge).toBeTruthy();
  await act(async () => badge.click());
  const card = c.querySelector('[aria-label="依据换版勘误卡"]');
  expect(card.textContent).toContain("L4-REG-009 已被替代");
  expect(card.textContent).toContain("受影响段落：日志应集中分析");
  await act(async () => { [...card.querySelectorAll("button")].find((b) => b.textContent === "保留并注明").click(); });
  expect(puts[0][3]).toContain("[L3-X-001]。（注：所引依据 L4-REG-009 已被替代 → 某办法（2031 修订），经核对本段表述仍适用。）");
  expect(puts[0][4]).toBe("依据已换版，保留并注明");
});

// ---- 六期 issue 1586（总成 6.7）：质量事件“引用已废止依据”去向勘误卡（?errata=1 直接打开） ----
test("AC-fresh-10：带 errata=1 进在办件：跳到受影响章节并直接打开依据换版勘误卡", async () => {
  const basis = { doc_id: "L3-X-001", ref: "L3-X-001", change: "basis", old: "L4-REG-009 已废止", new: "" };
  stubDeliverable({ ...DELIV, status: "drafting", sections: [
    { seq: 1, title: "现状概述", current_version: 1, unresolved: [], knowledge_updates: [], human_final: false },
    { seq: 2, title: "日志管理", current_version: 2, unresolved: [], knowledge_updates: [basis], human_final: false }] },
  { ...SO, status: "drafting", gate: true, sign_block: "" });
  stub.reviewList = async () => ({ ...RL, items: [], sections: [] });
  const asked = [];
  stub.section = async (code, dcode, seq) => { asked.push(seq); return { seq, title: seq === 2 ? "日志管理" : "现状概述",
    current_version: seq, version: seq, body: "日志应集中分析 [L3-X-001]。", sources: {}, note: "", author: "u1",
    agent_code: "", created_at: null, versions: [] }; };
  const c = await render(<Deliverable code="BANK-A" dcode="D4" />, "/project/BANK-A/n3-report?tab=wb&errata=1");
  expect(asked).toContain(2);
  const card = c.querySelector('[aria-label="依据换版勘误卡"]');
  expect(card).toBeTruthy();
  expect(card.textContent).toContain("L4-REG-009 已废止");
});

test("带 errata=1 进已签件：勘误卡直接展开勘误页", async () => {
  const retired = { doc_id: "L3-X-001", ref: "L3-X-001", change: "retired" };
  stubDeliverable({ ...DELIV, status: "signed", sections: [
    { seq: 1, title: "现状概述", current_version: 1, unresolved: [], knowledge_updates: [retired], human_final: true }] },
  { ...SO, status: "signed", gate: true, sign_block: "" });
  stub.reviewList = async () => ({ ...RL, items: [], sections: [] });
  let calls = 0;
  stub.errata = async () => { calls += 1; return { items: [] }; };
  await render(<Deliverable code="BANK-A" dcode="D4" />, "/project/BANK-A/n3-report?tab=wb&errata=1");
  expect(calls).toBe(1);
});

// ---- 四期 A32：合同要点卡（输入页） ----
const { default: Intake, defaultState } = await import("../components/Intake.jsx");
const INTAKE_FIELDS = [{ key: "goal", name: "目标", drives: "D1" }, { key: "payments", name: "付款节点", drives: "进度" }];
const INTAKE = {
  intake: true, tier: "standard", is_manager: true, fields: INTAKE_FIELDS,
  states: { verified: "已核对", unstated: "合同未写明", clarify: "待与客户澄清", extra: "合同外新增" },
  basis_kinds: { contract: "合同", supplement: "补充协议", award: "中标通知书" },
  card: { version: 1, status: "draft", provisional: true, basis_name: "中标通知书",
    fields: { goal: { value: "建立安全运营体系", state: "", source: "中标通知书" }, payments: { value: "", state: "unstated", source: "" } } },
  versions: [], ledger: [{ kind: "annex3", name: "附件三合同条款", required: true, current: null }], history: [],
  strict_consent: null, gate1: { missing: ["合同要点卡未核对", "附件三合同条款未签"] },
  data_refusal: "授权台账里附件三合同条款还没有登记签署，客户资料暂不能导入",
  early_start: { days: 3, approved: false, contract_signed: false, overdue: false, escalate_days: 30 },
};

test("字段状态默认：有内容为已核对，无内容为合同未写明", () => {
  expect(defaultState({ value: "x", state: "" })).toBe("verified");
  expect(defaultState({ value: "", state: "" })).toBe("unstated");
  expect(defaultState({ value: "x", state: "clarify" })).toBe("clarify");
});

test("合同要点卡：先行启动提示、关口 1 还差、核对完成时按状态提交", async () => {
  const saved = [];
  stub.intake = async () => INTAKE;
  stub.saveContractCard = async (code, fields, checked) => { saved.push([code, fields, checked]); return {}; };
  const c = await render(<Intake code="BANK-A" step={2} />);
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(c.textContent).toContain("先行启动第 3 天 · 合同未签 · 待部门负责人确认");
  expect(c.textContent).toContain("关口 1 还差：合同要点卡未核对、附件三合同条款未签");
  expect(c.textContent).toContain("客户资料暂不能导入");
  expect(c.querySelector('[aria-label="目标状态"]').value).toBe("verified");
  const btn = [...c.querySelectorAll("button")].find((b) => b.textContent === "核对完成");
  await act(async () => { btn.click(); await new Promise((r) => setTimeout(r, 0)); });
  expect(saved[0][0]).toBe("BANK-A");
  expect(saved[0][1].goal).toEqual({ value: "建立安全运营体系", state: "verified" });
  expect(saved[0][1].payments.state).toBe("unstated");
  expect(saved[0][2]).toBe(true);
});

test("六期 1296 号单：合同要点只列低置信与不一致项，其余折叠为自动通过", async () => {
  const saved = [];
  const fields = [...INTAKE_FIELDS, { key: "scope", name: "范围", drives: "D1" }, { key: "period", name: "周期", drives: "关口" }];
  stub.intake = async () => ({ ...INTAKE, fields, card: { ...INTAKE.card, basis_kind: "contract", fields: {
    goal: { value: "建立安全运营体系", state: "", source: "合同", confidence: "low" },
    payments: { value: "", state: "unstated", source: "", confidence: "" },
    scope: { value: "现状评估", state: "verified", source: "合同第 1 条", confidence: "high" },
    period: { value: "三个月", state: "clarify", source: "合同（与第 1 版要点卡不一致）", confidence: "high" } } } });
  stub.saveContractCard = async (code, f) => { saved.push(f); return {}; };
  const c = await render(<Intake code="BANK-A" step={2} />);
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const review = c.querySelector('[aria-label="需要核对的要点"]');
  expect([...review.querySelectorAll("tbody tr")].map((r) => r.cells[0].firstChild.textContent)).toEqual(["目标", "周期"]);
  expect(review.textContent).toContain("低置信");
  expect(c.querySelector('[aria-label="目标状态"]').value).toBe("");
  const auto = c.querySelector("details");
  expect(auto.querySelector("summary").textContent).toBe("其余 2 项已自动通过（展开查看）");
  expect(auto.querySelector('[aria-label="范围状态"]').value).toBe("verified");
  const sel = c.querySelector('[aria-label="目标状态"]');
  await act(async () => { sel.value = "verified"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "核对完成").click(); await new Promise((r) => setTimeout(r, 0)); });
  expect(saved[0].goal.state).toBe("verified");
  expect(saved[0].period.state).toBe("clarify");
});

test("旧流程项目不显示合同要点卡", async () => {
  stub.intake = async () => ({ ...INTAKE, intake: false });
  const c = await render(<Intake code="BANK-A" />);
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(c.textContent).toBe("");
});

test("五期 B30 写稿助手插入内容随保存带上：去空、截断、最多 50 段", () => {
  expect(withInserted(undefined, "  ")).toEqual([]);
  expect(withInserted(["a"], " b ")).toEqual(["a", "b"]);
  const many = Array.from({ length: 60 }, (_, i) => `s${i}`).reduce((l, x) => withInserted(l, x), []);
  expect(many.length).toBe(50);
  expect(many[49]).toBe("s59");
  expect(withInserted([], "x".repeat(30000))[0].length).toBe(20000);
});

// 五期 A51：左栏统一（全局导航与项目栏合成一栏）+ 驾驶舱联动
const HEALTH = async () => ({ status: "ok", checks: { database: "ok", redis: "ok" } });

test("左栏统一：项目外是全局导航，不再重复项目驾驶舱、交付件、顾问对话；系统状态收成一行，点开看明细", async () => {
  stub.myTasks = async () => ({ tasks: [] });
  stub.health = HEALTH;
  const c = await render(<Sidebar />, "/my-tasks");
  const aside = c.querySelector("aside.side");
  expect(aside.querySelector('nav[aria-label="交付导航"] a[href="/projects"]')).toBeTruthy();
  expect(aside.textContent).not.toContain("项目驾驶舱");
  expect(aside.querySelector('nav[aria-label="项目导航"]')).toBeNull();
  const sys = aside.querySelector('[aria-label="系统状态"]');
  expect(sys.textContent).toContain("系统正常");
  expect(sys.textContent).not.toContain("数据库");
  await act(async () => sys.querySelector("button").click());
  expect(sys.textContent).toContain("数据库");
});

test("左栏统一：进项目后同一栏换成项目栏，全局导航收成图标条，点图标弹出该组菜单", async () => {
  stub.myTasks = async () => ({ tasks: [] });
  stub.health = HEALTH;
  stub.project = async () => PROJECT;
  stub.panorama = async () => PANO;
  stub.customizations = async () => ({ items: [] });
  const c = await render(<Sidebar />, "/project/BANK-A");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const aside = c.querySelector("aside.side");
  expect(aside.querySelector('nav[aria-label="项目导航"] a.rail-back[href="/projects"]').textContent).toBe("← 我的项目");
  expect(aside.querySelector('nav[aria-label="交付导航"]')).toBeNull();
  const kb = aside.querySelector('[aria-label="全局导航"] button[aria-label="知识中心"]');
  expect(c.querySelector('[role="menu"]')).toBeNull();
  await act(async () => kb.click());
  expect(c.querySelector('[role="menu"][aria-label="知识中心"] a[href="/kb/intake"]')).toBeTruthy();
  expect(c.querySelector('[role="menu"][aria-label="知识中心"] a[href="/kb/health"]')).toBeTruthy();   // 六期 A170：健康总览全体业务角色只读
  expect(c.querySelector('[role="menu"][aria-label="知识中心"] a[href="/kb/gaps"]')).toBeNull();      // 顾问不看缺口与补齐
  expect(c.querySelector('[role="menu"][aria-label="知识中心"] a[href="/kb/search"]')).toBeNull();   // 五期 A64
});

test("左上角标志：项目里点它回到首页（整体桌面）", async () => {
  stub.myTasks = async () => ({ tasks: [] });
  stub.health = HEALTH;
  stub.project = async () => PROJECT;
  stub.panorama = async () => PANO;
  stub.customizations = async () => ({ items: [] });
  const c = await render(<Sidebar />, "/project/BANK-A");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const logo = c.querySelector('aside.side a.logo[href="/"]');
  expect(logo).toBeTruthy();
  expect(logo.getAttribute("aria-label")).toBe("回到首页");
});

// ---- 六期 A100：新建项目四步、交付件逐条、存疑进 A 类、初版主计划 ----
const { srcText, ContractOutputs } = await import("../components/Intake.jsx");

test("六期 A100 字段来源显示“已带入，来源合同第 n 条，可改”", () => {
  expect(srcText("合同第 3 条")).toBe("已带入，来源合同第 3 条，可改");
  expect(srcText("项目经理填写")).toBe("项目经理填写");
  expect(srcText("")).toBe("");
});

test("单 1232 新建项目一步完成（54-v4 M6.new）：不再出四步条，一句说明 + 咨询档位卡（只标准 / 深度）+“创建并进入项目”", async () => {
  const { default: NewProject } = await import("../components/NewProject.jsx");
  const c = await render(<NewProject onClose={() => {}} />);
  expect(c.querySelector('[aria-label="新建项目步骤"]')).toBeNull();
  expect(c.textContent).toContain("一步：放合同包、选档位，创建后直接进入项目");
  const g = c.querySelector('[aria-label="咨询档位"]');
  expect(g.textContent).not.toContain("轻量");
  expect([...g.querySelectorAll("b")].map((x) => x.textContent)).toEqual(["标准 · 建体系", "深度 · 证据充分"]);
  expect(g.textContent).toContain("流程骨架不变");
  expect([...c.querySelectorAll("button")].some((b) => b.textContent === "创建并进入项目")).toBe(true);
});

test("单 1299 立项可选上一期项目；承接块只列去标识通过的结论，不显示现场证据编号", async () => {
  stub.projects = async () => [{ code: "BANK-A" }, { code: "GRID-B" }];
  const { default: NewProject } = await import("../components/NewProject.jsx");
  const c = await render(<NewProject onClose={() => {}} />);
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const sel = c.querySelector('[aria-label="上一期项目"]');
  expect([...sel.options].map((o) => o.value)).toEqual(["", "BANK-A", "GRID-B"]);
  expect(sel.closest("label").textContent).toContain("不承接原文");

  const { default: Carryover } = await import("../components/Carryover.jsx");
  stub.carryover = async () => ({ predecessor: "", cards: [], skipped: 0, note: "" });
  const none = await render(<Carryover code="BANK-B" />);
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(none.querySelector('[aria-label="承接上一期"]')).toBeNull();
  stub.carryover = async () => ({ predecessor: "BANK-A", skipped: 1, note: "只承接去标识结论",
    cards: [{ item: "特权账号复核", finding: "近 12 个月未复核", magnitude: "约 30 个", deid: "通过" }] });
  const d = await render(<Carryover code="BANK-B" />);
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const box = d.querySelector('[aria-label="承接上一期"]');
  expect(box.textContent).toContain("承接上一期 · BANK-A");
  expect(box.textContent).toContain("特权账号复核");
  expect(box.textContent).toContain("1 张去标识检查未通过");
  delete stub.projects; delete stub.carryover;
});

test("六期 A100 交付件逐条、培训标项目管理任务、存疑与初版主计划", async () => {
  const st = { card: { status: "draft" },
    items: [{ name: "现状评估与差距分析报告", acceptance: "经甲方确认", codes: ["D4"], titles: ["D4 现状评估报告"], pm_task: false, mapped_to: "D4", source: "合同第 4 条" },
      { name: "培训 1 次", acceptance: "", codes: [], titles: [], pm_task: true, mapped_to: "项目管理任务", source: "合同第 4 条" }],
    kickoff_confirm: [{ category: "A", item: "交付件“培训 1 次”的验收标准", suggestion: "合同未写验收标准，建议启动会确认", source: "合同第 4 条" }],
    plan: { weeks: 12, weeks_source: "合同第 5 条", start: "2027-01-04", rows: [{ code: "D4", title: "现状评估报告", stage: "分析", weeks: "第 5–7 周", draft_on: "2027-02-01", due_on: "2027-02-21" }] } };
  const c = await render(<ContractOutputs st={st} />);
  const rows = c.querySelectorAll('[aria-label="合同交付件"] tbody tr');
  expect(rows.length).toBe(2);
  expect(rows[1].textContent).toContain("平台无对应，标为项目管理任务");
  expect(rows[1].textContent).toContain("未写");
  expect(c.querySelector('[aria-label="存疑"]').textContent).toContain("存疑 1 处");
  expect(c.textContent).toContain("初版主计划已按 12 周");
  expect(c.querySelector('[aria-label="初版主计划"]').textContent).toContain("2027-02-01");
});

test("六期 我的项目去确认块：从任务卡进入交付件有“回到我的任务”，签署后回到我的任务", async () => {
  stubDeliverable(DELIV, { ...SO, sign_block: "" });
  const acts = [];
  stub.signoffAction = async (code, dcode, a) => { acts.push(a); return {}; };
  const c = await render(<Routes><Route path="/project/:code/deliverables/:dcode" element={<Deliverable code="BANK-A" dcode="D4" />} />
    <Route path="/my-tasks" element={<p>我的任务页</p>} /></Routes>, "/project/BANK-A/deliverables/D4?from=tasks");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(c.querySelector('a[href="/my-tasks"]')?.textContent).toBe("回到我的任务");
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "签署").click(); });
  await act(async () => { [...document.querySelectorAll("dialog.confirm-dlg button")].find((b) => b.textContent === "签署").click(); });
  await act(async () => {});
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(acts).toEqual(["sign"]);
  expect(c.textContent).toContain("我的任务页");
});

test("六期 我的项目去确认块：不是从任务卡进来的，签署后留在交付件页、没有“回到我的任务”", async () => {
  stubDeliverable(DELIV, { ...SO, sign_block: "" });
  stub.signoffAction = async () => ({});
  const c = await render(<Routes><Route path="/project/:code/deliverables/:dcode" element={<Deliverable code="BANK-A" dcode="D4" />} />
    <Route path="/my-tasks" element={<p>我的任务页</p>} /></Routes>, "/project/BANK-A/deliverables/D4");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(c.querySelector('a[href="/my-tasks"]')).toBeNull();
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "签署").click(); });
  await act(async () => { [...document.querySelectorAll("dialog.confirm-dlg button")].find((b) => b.textContent === "签署").click(); });
  await act(async () => {});
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(c.textContent).not.toContain("我的任务页");
});

test("工作项 1087：收尾页只有一条“收尾顺序”（带状态与倒计时的那条），不再另画一条静态的", async () => {
  stub.project = async () => PROJECT;
  const c = await render(<ClosePage code="BANK-A" />);
  expect(c.querySelector("h1")).toBeTruthy();
  expect(c.querySelectorAll('ol[aria-label="收尾顺序"]').length).toBe(0);
});
