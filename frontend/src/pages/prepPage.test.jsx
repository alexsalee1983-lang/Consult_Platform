// 六期 #1179（#924 前置①）：现场访谈 › 准备 = 访谈准备页，对照 54 v4 `#n2-prep`。接口打桩，只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};   // 未填的接口一直挂起
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => (stub[k] || (() => new Promise(() => {})))(...a) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "c1", displayName: "许晴", roles: ["consultant"] }, logout: async () => {} }),
}));
const { PrepPage } = await import("./PrepPage.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const tabs = (c) => [...c.querySelectorAll('[role="tab"]')];
const tab = (c, t) => tabs(c).find((b) => b.textContent.startsWith(t));   // issue 1528：外壳页签带形态小字
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent === t);
const click = async (b) => { await act(async () => { b.click(); }); await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
const PROJECT = { code: "BANK-A", industry: "银行", service: "数据安全咨询", phase_name: "调研", phase: 1, tier: "standard", week: 3,
  next_milestone: "现场访谈", depth: "standard", deliverables: [{ code: "D2", title: "调研包", status: "signed" }], confirmations: [] };
const Q = (qid, control, text, extra = {}) => ({ qid, control, kind: "closed", key_control: false, text, ...extra });
const AGENDA = {
  roles: [
    { role: "科技部负责人", quick_confirm: [Q("S-01", "组织", "是否已设数据安全岗", { reason: "confirm" })],
      agenda: [Q("S-07", "组织职责", "数据安全牵头部门是谁", { reason: "conflict" }), Q("S-12", "出境", "出境自评估报告是否存在", { reason: "insufficient" })],
      followup: [Q("S-20", "机房", "机房出入登记", { reason: "observe" })] },
    { role: "风险部负责人", quick_confirm: [],
      agenda: [Q("S-07", "组织职责", "数据安全牵头部门是谁", { reason: "conflict" })], followup: [] },
  ],
  requests: [], manual: [{ qid: "S-30", reason: "insufficient", card_kind: "证据不足" }], counts: { questions: 5 },
};
const OUTLINE = { counts: { roles: 2, derived: 0 }, cards: [
  { role: "科技部负责人", manager: true, minutes: 60, purpose: "了解组织的现状与差距", main: [{ qid: "S-07", text: "数据安全牵头部门是谁", key_control: true }],
    followup: [], observe: [{ qid: "S-20", text: "机房出入登记", key_control: false }, { qid: "S-21", text: "打印区遗留文件", key_control: true }], deep_dive: [] },
  { role: "开发中心", manager: false, minutes: 45, purpose: "了解开发的现状与差距", main: [],
    followup: [], observe: [{ qid: "S-20", text: "机房出入登记", key_control: false }], deep_dive: [] },
] };
const F = (id, qid, role, domain, value, options, extra = {}) => ({ id, qid, control: "C", kind: "closed", respondent_role: role, value, label: "",
  text: "", fact_status: "pending", conflict: false, confirmed_role: "", confirmed_at: null, channel: "questionnaire", source: "", credibility: 1,
  spot_check: "", domain, options: options.map((k) => ({ key: k, label: k })), report: [], ...extra });
const FACTS = [
  F(1, "S-07", "科技部", "组织与职责", "D", ["A", "B", "C", "D"], { conflict: true }),
  F(2, "S-07", "风险部", "组织与职责", "A", ["A", "B", "C", "D"], { conflict: true }),
  F(3, "S-12", "科技部", "数据出境", "B", ["A", "B", "C"]),
  F(4, "S-13", "科技部", "数据出境", "C", ["A", "B", "C"]),
  F(5, "S-14", "科技部", "数据出境", "C", ["A", "B", "C"], { fact_status: "superseded" }),
];
function base() {
  stub.surveyFacts = async () => FACTS;
  stub.project = async () => PROJECT;
  stub.surveyPacks = async () => [];
  stub.selfevalPacks = async () => [];
  stub.d2Pack = async () => ({ qids: [] });
  stub.surveyAgenda = async () => AGENDA;
  stub.interviewInputs = async () => ({ people: [], window: { start: "", end: "" }, blackout: [] });
  stub.interviewOutline = async () => OUTLINE;
  stub.interviewSaved = async () => null;
  stub.clientFiles = async () => ({ exports: [] });
}

test("访谈准备（issue 1528 第 7 条，v7 调研准备）：工作台外壳五页签，默认停在问卷；离线包在“发放”页签，导出编辑 = 导出离线包", async () => {
  base();
  stub.interviewExport = vi.fn(async () => ({ name: "BANK-A-访谈计划与提纲.docx" }));
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep");
  expect(c.querySelector("h1").textContent).toContain("调研准备");
  expect(tabs(c).map((b) => b.textContent.split(" ")[0])).toEqual(["信息源地图", "问卷", "提纲与观察表", "日程", "发放"]);   // issue 2034：提纲、观察清单合成一个页签
  expect(tab(c, "问卷").getAttribute("aria-selected")).toBe("true");
  expect(c.querySelector('[aria-label="本次离线包"]')).toBeNull();
  await click(tab(c, "发放"));
  expect(c.querySelector('[aria-label="本次离线包"]')).toBeTruthy();
  await click(btn(c, "导出编辑"));
  expect(stub.interviewExport).toHaveBeenCalledWith("BANK-A");
  expect(c.textContent).toContain("已导出 BANK-A-访谈计划与提纲.docx");
});

test("问卷全景（issue 1360，f-m2-survey）：回收部门、自评已具备、部门间矛盾、待确认四块 + 分领域自评", async () => {
  base();
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep");
  const k = c.querySelector('[aria-label="问卷全景"]').textContent;
  expect(k).toContain("回收2 部门");
  expect(k).toContain("自评“已具备”50%");
  expect(k).toContain("部门间矛盾1");
  expect(k).toContain("待确认2");
  expect(k).toContain("含无证据 1");
  const rows = [...c.querySelectorAll('table[aria-label="分领域自评"] tbody tr')].map((r) => r.textContent);
  expect(rows).toHaveLength(2);
  expect(rows[0]).toContain("组织与职责");
  expect(rows[0]).toContain("部门间矛盾 1 题");
  expect(rows[1]).toContain("数据出境");
  expect(c.querySelector('table[aria-label="分领域自评"] svg[role="img"]')).toBeTruthy();
});

test("待确认清单（issue 1360）：默认全勾、可取消、标访谈要追问；你的审阅进度；审阅完成注入提纲并记住", async () => {
  base();
  localStorage.clear();
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep");
  const boxes = [...c.querySelectorAll('table[aria-label="本场先确认"] input[type="checkbox"]')];
  expect(boxes).toHaveLength(2);
  expect(boxes.every((b) => b.checked)).toBe(true);
  const mine = () => c.querySelector('[aria-label="你的审阅"]').textContent;
  expect(mine()).toContain("待确认 2 项 · 已勾 2");
  await click(boxes[1]);
  expect(mine()).toContain("已勾 1");
  await click(btn(c, "标追问"));
  expect(mine()).toContain("标“访谈要追问” 1 题");
  expect(c.textContent).toContain("审阅完才能开始访谈");
  await click(btn(c, "审阅完成，注入提纲"));
  expect(c.textContent).toContain("已完成访谈前对齐");
  expect(JSON.parse(localStorage.getItem("prep-review:BANK-A")).done).toBe(true);
});

test("问卷对齐：待确认按题去重、合并放进哪场，标类型；转人工的给条数", async () => {
  base();
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep");
  const t = c.querySelector('table[aria-label="本场先确认"]');
  const rows = [...t.querySelectorAll("tbody tr")].map((r) => r.textContent);
  expect(rows).toHaveLength(2);
  expect(rows[0]).toContain("数据安全牵头部门是谁");
  expect(rows[0]).toContain("科技部负责人、风险部负责人");
  expect(rows[0]).toContain("部门矛盾");
  expect(rows[1]).toContain("无证据");
  expect(c.textContent).toContain("转人工 1 项");
});

test("问卷对齐：调研包未发布时提示先发布调研包并给链接", async () => {
  base();
  stub.d2Pack = async () => { throw new Error("调研包还没签署发布"); };
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep");
  expect(c.textContent).toContain("先发布调研包");
  expect(c.querySelector('a[href="/project/BANK-A/n2-prep?d=D2"]')).toBeTruthy();
});

test("严格保护：问卷对齐页签里是摘要卡导入（D09 保持在准备层），不发客户自评包", async () => {
  base();
  stub.project = async () => ({ ...PROJECT, tier: "strict" });
  stub.summaryCards = async () => [];
  stub.members = async () => [];
  stub.consents = async () => [];
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep");
  expect(c.textContent).toContain("严格保护不发客户自评包");
  expect(c.querySelector('[aria-label="客户自评"]')).toBeNull();
});

test("观察清单：取各场“现场要看”去重，列出编号、观察项、哪几场；页签可从地址直达", async () => {
  base();
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=obsl");
  expect(tab(c, "提纲与观察表").getAttribute("aria-selected")).toBe("true");
  const rows = [...c.querySelectorAll('table[aria-label="观察清单"] tbody tr')].map((r) => r.textContent);
  expect(rows).toHaveLength(2);
  expect(rows[0]).toContain("S-20");
  expect(rows[0]).toContain("科技部负责人、开发中心");
  expect(rows[1]).toContain("关键控制项");
  expect(c.textContent).toContain("不拍屏、不记 IP 和拓扑");
});

test("提纲与日程页签各只显示访谈计划的一面，不再套一层页签", async () => {
  base();
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=outline");
  expect(c.querySelector('[aria-label="提纲 科技部负责人"]')).toBeTruthy();
  expect(c.textContent).not.toContain("自动排");
  await click(tab(c, "日程"));
  expect(c.textContent).toContain("自动排");
  expect(c.querySelector('[aria-label="提纲 科技部负责人"]')).toBeNull();
  expect(tabs(c)).toHaveLength(5);
});

test("离线包页签（issue 1336，f-m2-pack）：内容/格式/数量、上次导出版本、现场模式三选、禁拍照", async () => {
  base();
  stub.clientFiles = async () => ({ exports: [
    { kind: "weekly", version: 3, at: "2026-12-16T09:00:00" },
    { kind: "interview", version: 1, at: "2026-12-14T18:20:00" },
    { kind: "interview", version: 2, at: "2026-12-15T08:05:00" },
  ] });
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=pack");
  const t = c.querySelector('[aria-label="离线包内容"]').textContent;
  expect(t).toContain("访谈日程与提纲");
  expect(t).toContain(`${OUTLINE.cards.length} 场`);
  expect(t).toContain("资料回收台账");
  expect(c.textContent).toContain("上次导出 12-15 16:05 · v2");   // issue 1426：UTC 08:05 按北京时间显示
  const modes = c.querySelector('[aria-label="现场模式"]').textContent;
  for (const m of ["在线", "离线包", "严格保护现场工具"]) expect(modes).toContain(m);
  expect(c.textContent).toContain("已查看，未记录");
});

test("AC-p59-survey-prep-17：离线包：严格保护不导出，按钮灰掉并写原因", async () => {
  base();
  stub.project = async () => ({ ...PROJECT, tier: "strict" });
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=pack");
  expect([...c.querySelectorAll("button")].find((b) => b.textContent === "导出离线包").disabled).toBe(true);
  expect(c.textContent).toContain("严格保护资料不出现场");
});

test("AC-p59-survey-prep-17：导出离线包：下载访谈计划与提纲（含各场现场要看），给出结果提示", async () => {
  base();
  stub.interviewExport = vi.fn(async () => ({ name: "BANK-A-访谈计划与提纲.docx" }));
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=pack");
  await click([...c.querySelectorAll("button")].find((b) => b.textContent === "导出离线包"));
  expect(stub.interviewExport).toHaveBeenCalledWith("BANK-A");
  expect(c.textContent).toContain("已导出 BANK-A-访谈计划与提纲.docx");
});

// A242（总成 v3.5 5.13.2，v10 p59-survey-prep cal / dist）
const SAVED = { rev: 4, status: "sent", status_name: "已发客户确认", sent_at: "2026-12-07T02:00:00", confirmed_at: null, review: null,
  sessions: [
    { name: "王一", role: "科技部负责人", date: "2026-12-14", start: "09:30", end: "10:30" },
    { name: "李二", role: "科技部运维岗", date: "2026-12-14", start: "14:00", end: "15:00" },
    { name: "赵三", role: "风险部负责人", date: "2026-12-15", start: "09:30", end: "10:30" },
  ] };
const PACKS = [
  { code: "SE-1", pack: "P1", version: 1, respondent_role: "科技部", questions: 20, due_date: "2026-12-11", status: "imported", sent_at: "2026-12-04T01:00:00" },
  { code: "SE-2", pack: "P1", version: 2, respondent_role: "风险部", questions: 18, due_date: "2026-12-19", status: "sent", sent_at: "2026-12-12T01:00:00" },
  { code: "SE-0", pack: "P1", version: 1, respondent_role: "风险部", questions: 18, due_date: "2026-12-11", status: "superseded", sent_at: null },
];
const DEPTS = { departments: [
  { name: "科技部", contact: "接口人甲", active: true, note: "" },
  { name: "风险部", contact: "接口人乙", active: true, note: "" },
  { name: "法律合规部", contact: "", active: true, note: "" },
  { name: "旧部门", contact: "", active: false, note: "停用" },
] };

test("AC-p59-survey-prep-27：A242 日程页签：原日程页搬入，?tab=cal 直达；日程版本读保存记录；延期分段内 / 出段 / 超合同", async () => {
  base();
  stub.interviewSaved = async () => SAVED;
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=cal");
  expect(tab(c, "日程").getAttribute("aria-selected")).toBe("true");
  const v = c.querySelector('[aria-label="日程版本"]').textContent;
  expect(v).toContain("日程 v4");
  expect(v).toContain("已发客户确认");
  expect(c.textContent).toContain("自动排");
  const d = c.querySelector('[aria-label="延期怎么办"]');
  for (const t of ["段内", "出段", "超合同"]) expect(d.textContent).toContain(t);
  expect([...d.querySelectorAll("a")].map((a) => a.getAttribute("href"))).toEqual(expect.arrayContaining(["/project/BANK-A/plan", "/project/BANK-A/change"]));
});

test("AC-p59-survey-prep-06：A242 老链接 ?tab=sched 与 v10 锚点 ?tab=dist 分别直达日程、发放", async () => {
  base();
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=sched");
  expect(tab(c, "日程").getAttribute("aria-selected")).toBe("true");
  act(() => root.unmount()); el.remove();
  const c2 = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=dist");
  expect(tab(c2, "发放").getAttribute("aria-selected")).toBe("true");
});

test("A242 日程页签：还没保存过日程时版本写“未保存”，信息源地图页签不再带日程", async () => {
  base();
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=cal");
  expect(c.querySelector('[aria-label="日程版本"]').textContent).toContain("未保存");
  await click(tab(c, "信息源地图"));
  expect(c.textContent).not.toContain("自动排");
});

test("AC-p59-survey-prep-22、AC-p59-survey-prep-27：A242 发放页签：三渠道计数、发放表按部门（接口人读全景）、部门卡，流水线终点链到回收", async () => {
  base();
  stub.interviewSaved = async () => SAVED;
  stub.selfevalPacks = async () => PACKS;
  stub.sourceMap = async () => DEPTS;
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=dist");
  expect(tab(c, "发放").getAttribute("aria-selected")).toBe("true");
  const pipe = c.querySelector('[aria-label="发放流水线"]');
  expect(pipe.textContent).toContain("来源");
  expect(pipe.textContent).toContain("邮件发问卷 2 份");
  expect(pipe.textContent).toContain("已回 1");
  expect(pipe.textContent).toContain("现场访谈 3 场");
  expect(pipe.textContent).toContain("现场观察 2 项");
  expect(pipe.querySelector('a[href="/project/BANK-A/n2-run?tab=collect"]').textContent).toContain("去回收");
  const rows = [...c.querySelectorAll('[aria-label="发放表"] tbody tr')].map((r) => r.textContent);
  expect(rows).toHaveLength(3);
  expect(rows[0]).toContain("科技部");
  expect(rows[0]).toContain("接口人甲");
  expect(rows[0]).toContain("问卷 v1 · 20 题");
  expect(rows[0]).toContain("12-11");
  expect(rows[0]).toContain("已导入");
  expect(rows[0]).toContain("访谈 2 场");
  expect(rows[1]).toContain("问卷 v2 · 18 题");
  expect(rows[1]).toContain("已发出");
  expect(rows[2]).toContain("法律合规部");
  expect(rows[2]).toContain("未登记");
  expect(rows[2]).toContain("未生成");
  const cards = [...c.querySelectorAll('[aria-label^="部门卡 "]')];
  expect(cards.map((x) => x.getAttribute("aria-label"))).toEqual(["部门卡 科技部", "部门卡 风险部", "部门卡 法律合规部"]);
  expect(c.querySelector('[aria-label="本次离线包"]')).toBeTruthy();
});

test("issue 1687：观察要点抽屉按场次列完整要点与知识条目", async () => {
  const { ObsGuide } = await import("./PrepPage.jsx");
  stub.observeGuide = async () => ({ areas: [
    { area: "柜面", count: 2, points: [
      { qid: "S-20", text: "证件号显示位数；弹窗、打印预览是否同样遮蔽", control: "C-1", key_control: false,
        entries: [{ doc_id: "KB-000101", title: "个人信息展示遮蔽实践" }] },
      { qid: "S-21", text: "销毁登记是否与打印量对得上", control: "C-2", key_control: true, entries: [] }] }] });
  const c = await render(<ObsGuide code="BANK-A" />, "/");
  const b = [...c.querySelectorAll("button")].find((x) => x.textContent === "柜面 · 2 项");
  await click(b);
  const t = document.body.querySelector('[aria-label="完整要点"]');
  expect(t.textContent).toContain("弹窗、打印预览是否同样遮蔽");
  expect(t.textContent).toContain("KB-000101 个人信息展示遮蔽实践");
  expect(t.textContent).toContain("关键控制项");
  expect(t.textContent).toContain("暂无挂在该控制项上的条目");
});

test("AC-p59-survey-prep-21（issue 1797）：发放流水线渠道“现场访谈 N 场”到日程、“现场观察 N 项”到提纲与观察表，点了切页签", async () => {
  base();
  stub.interviewSaved = async () => SAVED;
  stub.selfevalPacks = async () => PACKS;
  stub.sourceMap = async () => DEPTS;
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=dist");
  const pipe = c.querySelector('[aria-label="发放流水线"]');
  const itv = pipe.querySelector('a[aria-label="现场访谈渠道"]');
  const obs = pipe.querySelector('a[aria-label="现场观察渠道"]');
  expect(itv.getAttribute("href")).toBe("/project/BANK-A/n2-prep?tab=cal");
  expect(obs.getAttribute("href")).toBe("/project/BANK-A/n2-prep?tab=guide");
  await act(async () => itv.click());
  expect(tab(c, "日程").getAttribute("aria-selected")).toBe("true");
});

test("AC-p59-survey-prep-03（issue 1797）：项目还没取到时只出加载提示，不渲染页签", async () => {
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep");
  expect(c.textContent).toContain("加载中");
  expect(tabs(c)).toHaveLength(0);
});

// issue 1802（总成 5.13.2 动作表 · 调研准备 › 发放；AC-p59-survey-prep-20、23、24、25）
const DPACKS = [
  { code: "SE-1", pack: "P1", version: 1, respondent_role: "科技部", questions: 20, due_date: "2026-12-28", status: "issued", sent_at: null },
  { code: "SE-2", pack: "P1", version: 2, respondent_role: "风险部", questions: 18, due_date: "2026-12-29", status: "sent", sent_at: "2026-12-12T01:00:00" },
];
function distBase() {
  base();
  stub.selfevalPacks = async () => DPACKS;
  stub.sourceMap = async () => DEPTS;
  stub.members = async () => [{ username: "c1", project_role: "member" }];
}
const rowOf = (c, dept) => [...c.querySelectorAll('[aria-label="发放表"] tbody tr')].find((r) => r.textContent.startsWith(dept));
const btnIn = (n, t) => [...n.querySelectorAll("button")].find((b) => b.textContent === t);

test("AC-p59-survey-prep-20（issue 1802）：点渠道“邮件发问卷 N 份”发放表只留有问卷的行，再点恢复", async () => {
  distBase();
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=dist");
  const ch = c.querySelector('[aria-label="邮件发问卷渠道"]');
  expect(ch.textContent).toContain("邮件发问卷 2 份");
  await click(ch);
  expect(ch.getAttribute("aria-pressed")).toBe("true");
  expect(c.querySelectorAll('[aria-label="发放表"] tbody tr')).toHaveLength(2);
  expect(tab(c, "发放").getAttribute("aria-selected")).toBe("true");
  await click(ch);
  expect(c.querySelectorAll('[aria-label="发放表"] tbody tr')).toHaveLength(3);
});

test("AC-p59-survey-prep-23、AC-p59-survey-prep-24（issue 1802）：导出 Excel 后才可复制通知文本，复制只进剪贴板不调接口", async () => {
  distBase();
  stub.selfevalDispatch = vi.fn(async () => ({ name: "BANK-A-SE-1-v1-客户自评.xlsx" }));
  const write = vi.fn(async () => {});
  vi.stubGlobal("navigator", { ...globalThis.navigator, clipboard: { writeText: write } });
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=dist");
  const r1 = rowOf(c, "科技部");
  expect(btnIn(r1, "复制通知文本").disabled).toBe(true);           // 还没导出
  expect(btnIn(rowOf(c, "法律合规部"), "导出 Excel").disabled).toBe(true);   // 没有问卷
  DPACKS[0].status = "sent";
  await click(btnIn(r1, "导出 Excel"));
  DPACKS[0].status = "issued";
  expect(stub.selfevalDispatch).toHaveBeenCalledWith("BANK-A", "SE-1");
  expect(c.textContent).toContain("已导出 BANK-A-SE-1-v1-客户自评.xlsx");
  const r2 = rowOf(c, "风险部");
  await click(btnIn(r2, "复制通知文本"));
  expect(write).toHaveBeenCalledTimes(1);
  expect(write.mock.calls[0][0]).toContain("2026-12-29");
  expect(write.mock.calls[0][0]).toContain("风险部");
  expect(c.textContent).toContain("已复制风险部的通知文本");
  vi.unstubAllGlobals();
  vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
});

test("AC-p59-survey-prep-25（issue 1802）：一键发放只给项目经理，确认框列部门与截止，确认后调接口", async () => {
  distBase();
  let c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=dist");
  expect(btn(c, "一键发放（全部部门）")).toBeUndefined();
  act(() => root.unmount()); el.remove();
  stub.members = async () => [{ username: "c1", project_role: "manager" }];
  stub.selfevalDispatchAll = vi.fn(async () => ({ name: "BANK-A-问卷发放-2部门.zip" }));
  c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=dist");
  await click(btn(c, "一键发放（全部部门）"));
  const dlg = document.body.querySelector('dialog[aria-label="一键发放 2 个部门的问卷？"]');
  expect(dlg.textContent).toContain("科技部（截止 12-28）");
  expect(dlg.textContent).toContain("风险部（截止 12-29）");
  await click([...dlg.querySelectorAll("button")].find((b) => b.textContent === "一键发放"));
  expect(stub.selfevalDispatchAll).toHaveBeenCalledWith("BANK-A");
  expect(c.textContent).toContain("已导出 BANK-A-问卷发放-2部门.zip");
});

// issue 1825（总成 5.13.2，AC-p59-survey-prep-19 新口径）：日程“导出给客户确认”= 下载 + 外发登记；版本行读外发登记
test("AC-p59-survey-prep-19 日程：保留发确认 / 登记确认，旁加下载日程（Word / Excel），下载即外发登记，版本行显示“vN · MM-DD 已导出”", async () => {
  base();
  const draft = { ...SAVED, status: "draft", status_name: "草稿", sent_at: null };
  stub.interviewSaved = async () => draft;
  let ledger = { exports: [{ kind: "schedule", ref: "3", version: 1, at: "2026-12-05T02:00:00" }] };   // 旧版本的导出不算
  stub.clientFiles = async () => ledger;
  stub.interviewDownload = vi.fn(async (_, fmt) => {
    ledger = { exports: [{ kind: "schedule", ref: "4", version: 1, at: "2026-12-08T02:00:00" }, ...ledger.exports] };
    return { name: `BANK-A-调研日程-v4.${fmt}`, version: 1 };
  });
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=cal");
  const v = () => c.querySelector('[aria-label="日程版本"]').textContent;
  expect(v()).toContain("日程 v4");
  expect(v()).toContain("未导出");
  expect(btn(c, "发客户接口人确认")).toBeTruthy();
  await click(btn(c, "下载日程（Word）"));
  expect(stub.interviewDownload).toHaveBeenCalledWith("BANK-A", "docx");
  expect(c.textContent).toContain("已下载 BANK-A-调研日程-v4.docx，已自动外发登记");
  expect(v()).toContain("12-08");
  expect(v()).toContain("已导出");
  await click(btn(c, "下载日程（Excel）"));
  expect(stub.interviewDownload).toHaveBeenLastCalledWith("BANK-A", "xlsx");
});

// issue 2424（v10 p59-survey-prep 日程“客户确认”块）：按“上次已导出版本 → 当前”出变动通知文本，改期逐行，可复制，平台不发邮件
test("issue 2424 日程 › 客户确认：有上次外发场次时逐行列改期 / 新增 / 取消，不含受访人姓名，可复制", async () => {
  base();
  const prev = SAVED.sessions.map((s) => s.role === "风险部负责人" ? { ...s, date: "2026-12-16" } : s);
  stub.interviewSaved = async () => ({ ...SAVED, last_export: { rev: 3, sessions: [...prev, { name: "钱四", role: "合规部负责人", date: "2026-12-16", start: "14:00", end: "15:00" }] } });
  stub.clientFiles = async () => ({ exports: [{ kind: "schedule", ref: "3", version: 1, at: "2026-12-05T02:00:00" }] });
  const writeText = vi.fn(async () => {});
  vi.stubGlobal("navigator", { ...globalThis.navigator, clipboard: { writeText } });
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=cal");
  const box = c.querySelector('[aria-label="客户确认"]');
  expect(box.textContent).toContain("平台不发邮件");
  const t = box.querySelector("pre").textContent;
  expect(t).toContain("现场调研日程 v4");
  expect(t).toContain("v3 → v4");
  expect(t).toContain("改期：12-16（周三）09:30 风险部负责人访谈改至 12-15（周二）09:30");
  expect(t).toContain("取消：12-16（周三）14:00 合规部负责人访谈");
  expect(t).toContain("其余场次不变");
  expect(t).not.toContain("赵三");
  await click(btn(box, "复制通知文本"));
  expect(writeText).toHaveBeenCalledWith(t);
  expect(box.textContent).toContain("已复制");
  vi.unstubAllGlobals();
  vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
});

test("issue 2424 日程 › 客户确认：当前版本已导出时说明无新变动；后端没有上次外发场次时出完整日程", async () => {
  base();
  stub.interviewSaved = async () => ({ ...SAVED, last_export: { rev: 4, sessions: SAVED.sessions } });
  stub.clientFiles = async () => ({ exports: [] });
  let c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=cal");
  expect(c.querySelector('[aria-label="客户确认"] pre').textContent).toContain("与已导出的 v4 相同，无新变动");
  act(() => root.unmount()); el.remove();
  stub.interviewSaved = async () => SAVED;
  c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=cal");
  const t = c.querySelector('[aria-label="客户确认"] pre').textContent;
  expect(t).toContain("完整日程如下");
  expect(t).toContain("12-14（周一）09:30～10:30 科技部负责人访谈");
  expect(t).not.toContain("王一");
});
