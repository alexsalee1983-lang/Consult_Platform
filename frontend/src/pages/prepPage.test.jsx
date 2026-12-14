// 六期 #1179（#924 前置①）：现场访谈 › 准备 = 访谈准备页，对照 54 v4 `#n2-prep`。接口打桩，只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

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
const tab = (c, t) => tabs(c).find((b) => b.textContent === t);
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

test("访谈准备（issue 1360，54 v4 n2-prep）：四页签（问卷对齐 / 提纲 / 观察清单 / 日程），离线包是页头导出动作", async () => {
  base();
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep");
  expect(c.querySelector("h1").textContent).toContain("访谈准备");
  expect(tabs(c).map((b) => b.textContent)).toEqual(["问卷对齐", "提纲", "观察清单", "日程"]);
  expect(c.querySelector('[aria-label="本次离线包"]')).toBeNull();
  await click(btn(c, "导出离线包"));
  expect(c.querySelector('[aria-label="本次离线包"]')).toBeTruthy();
  expect(btn(c, "收起离线包")).toBeTruthy();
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
  expect(tab(c, "观察清单").getAttribute("aria-selected")).toBe("true");
  const rows = [...c.querySelectorAll('table[aria-label="观察清单"] tbody tr')].map((r) => r.textContent);
  expect(rows).toHaveLength(2);
  expect(rows[0]).toContain("S-20");
  expect(rows[0]).toContain("科技部负责人、开发中心");
  expect(rows[1]).toContain("关键控制项");
  expect(c.textContent).toContain("不拍屏、不记 IP 和拓扑");
});

test("观察清单：轻量不做现场观察", async () => {
  base();
  stub.project = async () => ({ ...PROJECT, depth: "lite" });
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=obsl");
  expect(c.textContent).toContain("轻量深度不做现场观察");
  expect(c.querySelector('table[aria-label="观察清单"]')).toBeNull();
});

test("提纲与日程页签各只显示访谈计划的一面，不再套一层页签", async () => {
  base();
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=outline");
  expect(c.querySelector('[aria-label="提纲 科技部负责人"]')).toBeTruthy();
  expect(c.textContent).not.toContain("自动排");
  await click(tab(c, "日程"));
  expect(c.textContent).toContain("自动排");
  expect(c.querySelector('[aria-label="提纲 科技部负责人"]')).toBeNull();
  expect(tabs(c)).toHaveLength(4);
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

test("离线包：严格保护不导出，按钮灰掉并写原因", async () => {
  base();
  stub.project = async () => ({ ...PROJECT, tier: "strict" });
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=pack");
  expect([...c.querySelectorAll("button")].find((b) => b.textContent === "导出离线包").disabled).toBe(true);
  expect(c.textContent).toContain("严格保护资料不出现场");
});

test("导出离线包：下载访谈计划与提纲（含各场现场要看），给出结果提示", async () => {
  base();
  stub.interviewExport = vi.fn(async () => ({ name: "BANK-A-访谈计划与提纲.docx" }));
  const c = await render(<PrepPage code="BANK-A" />, "/project/BANK-A/n2-prep?tab=pack");
  await click([...c.querySelectorAll("button")].find((b) => b.textContent === "导出离线包"));
  expect(stub.interviewExport).toHaveBeenCalledWith("BANK-A");
  expect(c.textContent).toContain("已导出 BANK-A-访谈计划与提纲.docx");
});

test("App 的 n2-prep 挂访谈准备页，不再挂四期输入页", () => {
  const app = readFileSync(join(process.cwd(), "src", "App.jsx"), "utf8");
  expect(app).toMatch(/"n2-prep": Prep\b/);
  expect(app).not.toMatch(/"n2-prep": Input\b/);
});
