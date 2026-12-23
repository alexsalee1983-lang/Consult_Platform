// issue 1373（六期 issue 910 子单，54-v4 CUST / P.settings / CUST12 / P.docs / n1-mat）：自检断言转前端测试。接口打桩，只用虚拟客户（BANK-A）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { BANNED } from "../delivery.js";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "u1", roles: ["consultant"] } }) }));
const { DeliveryManagePage, DeliverySettingsPage } = await import("./Delivery.jsx");
const { default: SlidesPage } = await import("../components/SlidesPage.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const PROJECT = { code: "BANK-A", service: "数据安全差距分析", industry: "银行", tier: "standard", phase: 1, phase_name: "调研",
  week: 3, deliverables: [{ code: "D1", title: "启动会材料", status: "signed", revision: 1 }], confirmations: [] };
const base = (p = PROJECT) => {
  stub.project = async () => p;
  stub.pm = async () => ({ plan: { milestones: [], finish: {} }, issues: { items: [], counts: {} }, change_orders: { items: [], counts: {} }, chase: { items: [], counts: {} }, summary: {} });
  stub.planVersions = async () => ({ current: 1, items: [] });
  stub.members = async () => [{ username: "u1", display_name: "经理甲", project_role: "manager" }];
  stub.customizations = async () => ({ items: [] });
  stub.clientMeetings = async () => ({ items: [] });
};
const MANAGE = (path) => render(<Routes>{["docs", "plan"].map((s) => (
  <Route key={s} path={`/project/:code/${s}`} element={<DeliveryManagePage code="BANK-A" />} />))}</Routes>, path);
const SETTINGS = (q) => render(<Routes><Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes>, `/project/BANK-A/settings${q}`);

// issue 1465：按后端真实字段（app/project/client_side.view）；编辑细节见 components/clientSide1465.test.jsx
const SCHED = { limit: 4, depts: { weeks: ["2027-01-04", "2027-01-11"], this_week: "2027-01-04", rows: [
  { dept: "科技部", over: true, cells: [{ hours: 2, over: false, items: [{ id: 1, label: "资料补交 2 份" }] },
    { hours: 6, over: true, items: [{ id: 2, label: "预读" }, { id: 3, label: "关口签字" }] }] },
  { dept: "合规部", over: false, cells: [{ hours: 0, over: false, items: [] }, { hours: 2, over: false, items: [{ id: 4, label: "预读" }] }] }] },
  suggestions: [{ task_id: 1, to_week: "2027-01-04", text: "科技部第 7 周 6 小时，超过约定每周 4 小时。Agent 建议：资料补交提前到第 6 周。" }],
  prereads: [{ meeting: "中期汇报", date: "2027-01-14", next: true, rows: [
    { id: 1, dept: "科技部", material: "报告第 3、4 章（18 页）", minutes: 30, decision: "确认出境数据口径", attendees: "赵工必到", draft: false },
    { id: 2, dept: "合规部", material: "报告附录 B（4 页）", minutes: 10, decision: "", attendees: "可选", draft: false }] }] };

test("issue 1373 客户侧安排：部门 × 周小时热力，超约定每周 4 小时红框；按建议调整；会前预读说明", async () => {
  base();
  let applied = 0;
  stub.clientSchedule = async () => SCHED;
  stub.adoptClientSuggestion = async () => { applied += 1; return {}; };
  const c = await MANAGE("/project/BANK-A/plan?pn=cust");
  const cs = c.querySelector('[aria-label="客户侧安排"]');
  expect(cs.textContent).toContain("单位：小时");
  expect(cs.textContent).toContain("超过约定每周 4 小时");
  const t = cs.querySelector('table[aria-label="客户侧热力"]');
  expect([...t.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["部门", "01-04 周", "01-11 周"]);
  const cells = [...t.querySelectorAll(".heat")];
  expect(cells.map((x) => x.textContent)).toEqual(["2 · 资料补交 2 份", "6 · 预读、关口签字", "2 · 预读"]);
  expect(cells.map((x) => x.classList.contains("over"))).toEqual([false, true, false]);
  expect(cells[1].className).toContain("h4");
  expect(t.querySelectorAll("tbody tr")[1].textContent).toContain("—");
  expect(cs.querySelector('[aria-label="每周小时上限"]')).not.toBeNull();   // 项目经理（manage）有编辑入口
  await act(async () => [...cs.querySelectorAll("button")].find((b) => b.textContent === "按建议调整").click());
  await tick();
  expect(applied).toBe(1);
  expect(c.textContent).toContain("已按建议调整");
  const pre = c.querySelector('[aria-label="会前预读说明"]');
  expect(pre.textContent).toContain("中期汇报 01-14");
  expect([...pre.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["部门", "要读什么", "约几分钟", "会上要做的决定", "谁必须到", "操作"]);
  expect(pre.textContent).toContain("—（知悉）");
  expect(pre.textContent).toContain("平台不代发邮件");
  expect(c.textContent).not.toMatch(BANNED);
});

test("issue 1373 客户侧安排：没有调整建议时不出“按建议调整”；只读成员没有编辑入口", async () => {
  base({ ...PROJECT, allowed_actions: [] });
  stub.clientSchedule = async () => ({ ...SCHED, suggestions: [], prereads: [] });
  const c = await MANAGE("/project/BANK-A/plan?pn=cust");
  expect([...c.querySelectorAll("button")].some((b) => b.textContent === "按建议调整")).toBe(false);
  expect(c.querySelector('[aria-label="会前预读说明"]')).toBeNull();
  expect(c.querySelector('[aria-label="每周小时上限"]')).toBeNull();
});

test("AC-settings-14 issue 1373 定制：数据档位条在页首，申请切换走变更（须客户书面同意）", async () => {
  base();
  const c = await SETTINGS("?tab=custom");
  const bar = c.querySelector('[aria-label="数据档位"]');
  expect(bar.textContent).toContain("标准保护");
  const first = [...c.querySelectorAll("section")].find((s) => !s.closest("nav") && s.getAttribute("aria-label"));
  expect(first).toBe(bar);
  const a = [...bar.querySelectorAll("a")].find((x) => x.textContent.includes("申请切换"));
  expect(a.getAttribute("href")).toBe("/project/BANK-A/change");
  expect(a.textContent).toContain("须客户书面同意");
});

test("AC-settings-14 issue 1373 定制：只读成员不出“申请切换”", async () => {
  base({ ...PROJECT, allowed_actions: [] });
  const c = await SETTINGS("?tab=custom");
  expect(c.querySelector('[aria-label="数据档位"]').textContent).not.toContain("申请切换");
});

const CT = { level: "密级：敏感 · 仅限 BANK-A 项目使用", terms: null, template: null, strict: false, storage: true,
  format: { language: "zh", co_sign: false, co_sign_name: "", term_map: [{ ours: "数据出境", theirs: "跨境传输" }], cover_title: "BANK-A 数据安全差距分析报告" } };

test("AC-settings-15 issue 1373 对外格式：交付语言下拉、联合署名、术语映射新增、封面预览", async () => {
  base();
  const sent = [];
  stub.clientTemplate = async () => CT;
  stub.saveClientFormat = async (code, body) => { sent.push(body); return body; };
  const c = await SETTINGS("?tab=fmt");
  const fmt = c.querySelector('section[aria-label="对外格式"]');
  const sel = fmt.querySelector('select[aria-label="交付语言"]');
  expect([...sel.options].map((o) => o.textContent)).toEqual(["中文", "中英对照", "英文"]);
  await act(async () => { sel.value = "zh-en"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  await tick();
  expect(sent[0]).toEqual({ language: "zh-en" });
  const cover = c.querySelector('[aria-label="封面预览"]');
  expect(cover.textContent).toContain("BANK-A 数据安全差距分析报告");
  expect(cover.textContent).toContain("密级：敏感 · 仅限 BANK-A 项目使用");
  expect(cover.textContent).toContain("中英对照");
  await act(async () => fmt.querySelector('input[aria-label="封面加客户联合署名"]').click());
  await tick();
  expect(sent[1]).toEqual({ co_sign: true });
  expect(cover.textContent).toContain("联合署名");
  expect(fmt.textContent).toContain("我方“数据出境”＝客户“跨境传输”");
  const set = (lab, v) => {
    const i = fmt.querySelector(`input[aria-label="${lab}"]`);
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(i, v);
    i.dispatchEvent(new Event("input", { bubbles: true }));
  };
  const add = () => [...fmt.querySelectorAll("button")].find((b) => b.textContent === "＋ 新增");
  expect(add().disabled).toBe(true);
  await act(async () => { set("我方用语", "不合规"); set("客户叫法", "差距"); });
  await act(async () => add().click());
  await tick();
  expect(sent[2]).toEqual({ term_map: [{ ours: "数据出境", theirs: "跨境传输" }, { ours: "不合规", theirs: "差距" }] });
  expect(fmt.textContent).toContain("我方“不合规”＝客户“差距”");
  expect(fmt.querySelector('input[aria-label="我方用语"]').value).toBe("");
  expect(c.textContent).not.toMatch(BANNED);
});

test("AC-settings-15 issue 1373 对外格式：只读成员看到交付语言文字，不出编辑控件", async () => {
  base({ ...PROJECT, allowed_actions: [] });
  stub.clientTemplate = async () => ({ ...CT, format: { ...CT.format, language: "en" } });
  const c = await SETTINGS("?tab=fmt");
  const fmt = c.querySelector('section[aria-label="对外格式"]');
  expect(fmt.querySelector('select[aria-label="交付语言"]')).toBeNull();
  expect(fmt.querySelector('input[aria-label="我方用语"]')).toBeNull();
  expect(fmt.textContent).toContain("英文");
});

test("issue 1373 交付件总表：交付件、对外文件两表同一组列（交付件 / 视图 / 状态 / 当前版本 / 客户手里 / 下一步）", async () => {
  base();
  stub.outputs = async () => ({ stages: [], closeout: [] });
  stub.clientAcks = async () => ({ applies: true, confirmed: true, acks: [{ confirmed_on: "2027-01-08" }] });
  stub.clientFiles = async () => ({ kinds: [{ kind: "weekly", name: "周报", format: "docx" }, { kind: "acceptance", name: "验收单", format: "docx" }],
    exports: [{ kind: "weekly", version: 2, at: "2027-01-10T08:00:00" }] });
  const c = await MANAGE("/project/BANK-A/docs");
  // issue 2033（60-v10）：“客户手里”改称“外发 / 签回”；交付件总表另加 所在节点 / 起草 / 复核 / 签署
  const COLS = ["交付件", "视图", "状态", "当前版本", "外发 / 签回", "下一步"];
  expect([...c.querySelectorAll('table[aria-label="对外文件"] th')].map((x) => x.textContent)).toEqual(COLS);
  expect([...c.querySelectorAll('table[aria-label="交付件总表"] th')].map((x) => x.textContent)).toEqual([COLS[0], "所在节点", "起草", "复核", "签署", ...COLS.slice(1)]);
  const rows = [...c.querySelectorAll('table[aria-label="对外文件"] tbody tr')].map((r) => [...r.querySelectorAll("td")].map((x) => x.textContent));
  expect(rows[0].slice(3)).toEqual(["v2", "v2 · 2027-01-10", "—"]);
  expect(rows[1].slice(3, 5)).toEqual(["—", "未发"]);
  expect(rows[1][5]).toContain("自动登记");
});

test("issue 1373 汇报材料页的统一工作台入口（issue 1528 起并入工作台外壳的 PPT 页签末尾）：入口链到来源交付件的统一工作台", async () => {
  stub.midtermAudience = async () => ({ items: [] });
  const c = await render(<SlidesPage code="BANK-A" seg="n3-slides" />);
  const tabs = [...c.querySelectorAll('[role="tab"]')];
  expect(tabs.find((b) => b.textContent.startsWith("汇报 PPT")).getAttribute("aria-selected")).toBe("true");
  const wb = c.querySelector('[aria-label="工作台入口"]');
  expect(wb.querySelector("a").getAttribute("href")).toBe("/project/BANK-A/n3-report?tab=wb");
  expect(wb.textContent).toContain("导入客户批注");
  expect(wb.textContent).not.toMatch(/D[1-8](?![0-9])/);
});
