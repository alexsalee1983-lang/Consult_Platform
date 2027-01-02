// 六期 C2（#917）：设置 · 规则与阈值。规则集 r# 版本、单项“自 r# 起”、改动须写理由、负责人审批卡（发起人不能批自己的）。只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["knowledge_admin"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "lead1", roles } }) }));
const { default: SettingsRules, changedValues } = await import("./SettingsRules.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(path = "/settings/rules") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><SettingsRules /></MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = el = null; for (const k in stub) delete stub[k]; roles = ["knowledge_admin"]; });
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent === text);
const type = (node, value) => {
  const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node), "value").set;
  set.call(node, value);
  node.dispatchEvent(new Event("input", { bubbles: true }));
};

const VIEW = {
  version: "r2", file_version: "r1", mode: "propose", can_propose: true, can_approve: false, can_set_default: false,
  writable_default: { product: "SOC", industry: "", region: "" },
  items: [
    { key: "reconcile.discovery.window_days", label: "零命中聚类看近几天", value: 90, default: 90, since: "" },
    { key: "reconcile.basis_banner_rate", label: "依据层可用率横幅线（%）", value: 90, default: 95, since: "r2" },
  ],
  pending: [],
  history: [{ id: 7, status: "applied", ruleset: "r2", rollback_to: null, reason: "银行试算", requested_by: "kadmin",
    decided_by: "lead2", items: [{ key: "reconcile.basis_banner_rate", label: "依据层可用率横幅线（%）", value: 90, old_value: 95 }] }],
};

test("changedValues 只收改过的数值项", () => {
  const { values, errors } = changedValues(VIEW.items, { "reconcile.discovery.window_days": "60", "reconcile.basis_banner_rate": "90" });
  expect(values).toEqual({ "reconcile.discovery.window_days": 60 });
  expect(changedValues(VIEW.items, { "reconcile.discovery.window_days": "abc" }).errors[0]).toContain("须为数值");
  expect(errors).toEqual([]);
});

test("知识管理员：看到规则集版本和“自 r# 起”，不填理由不能提交，没有审批区", async () => {
  stub.settingsRules = vi.fn(async () => VIEW);
  stub.proposeRules = vi.fn(async () => ({ id: 8, status: "pending" }));
  stub.approvals = vi.fn(async () => ({ cards: [] }));
  const c = await render();
  expect(c.textContent).toContain("规则集 r2");
  expect(c.textContent).toContain("自 r2 起");
  expect(c.querySelector('[aria-label="负责人审批"]')).toBeNull();
  expect(stub.approvals).not.toHaveBeenCalled();
  await act(async () => type(c.querySelector('input[aria-label="零命中聚类看近几天"]'), "60"));
  expect(btn(c, "提交审批").disabled).toBe(true);
  await act(async () => type(c.querySelector("#rules-reason"), "零命中改看两个月"));
  expect(btn(c, "提交审批").disabled).toBe(false);
  await act(async () => btn(c, "提交审批").click());
  expect(stub.proposeRules).toHaveBeenCalledWith("零命中改看两个月", { "reconcile.discovery.window_days": 60 });
  expect(c.textContent).toContain("负责人审批卡");
});

test("业务负责人：审批卡含规则和运行层，发起人不能批自己的", async () => {
  roles = ["project_lead"];
  stub.settingsRules = vi.fn(async () => ({ ...VIEW, mode: "approve", can_propose: false, can_approve: true, can_set_default: true }));
  stub.approvals = vi.fn(async () => ({ cards: [
    { id: 9, kind: "rules", title: "规则与阈值改动", reason: "调", requested_by: "kadmin", created_at: "2026-12-07T00:00:00Z",
      eval_gate: "", items: [{ key: "reconcile.discovery.window_days", label: "零命中聚类看近几天", value: 60, old_value: 90 }] },
    { id: 10, kind: "runtime", title: "运行层敏感项改动", reason: "切模型", requested_by: "admin1", created_at: "2026-12-07T00:00:00Z",
      eval_gate: "passed", items: [{ key: "llm_model_reasoning", label: "llm_model_reasoning", value: "model-x", old_value: "m" }] },
    { id: 11, kind: "rules", title: "规则与阈值改动", reason: "自己提", requested_by: "lead1", created_at: "2026-12-07T00:00:00Z",
      eval_gate: "", items: [] },
  ] }));
  stub.decideApproval = vi.fn(async () => ({ id: 9, status: "applied" }));
  const c = await render("/settings/rules?approval=10");
  const box = c.querySelector('[aria-label="负责人审批"]');
  expect(box.textContent).toContain("负责人审批（3）");
  expect(box.textContent).toContain("运行层");
  expect(box.textContent).toContain("回归评测通过");
  expect(box.querySelector('[aria-current="true"]').textContent).toContain("运行层敏感项改动");
  expect(box.textContent).not.toMatch(/#\d/);   // 六期 #1199 #16：审批卡不带内部编号
  const approves = [...box.querySelectorAll("button")].filter((b) => b.textContent.startsWith("批准"));
  expect(approves.map((b) => b.disabled)).toEqual([false, false, true]);
  const seen = vi.fn();
  window.addEventListener("cockpit:todos", seen);
  await act(async () => approves[0].click());
  window.removeEventListener("cockpit:todos", seen);
  expect(stub.decideApproval).toHaveBeenCalledWith(9, true);
  expect(seen).toHaveBeenCalled();   // #1092：办完通知待办刷新，深链进来的 TaskBack 自动回我的任务
});

test("顾问没有权限（后端 403）", async () => {
  roles = ["consultant"];
  stub.settingsRules = vi.fn(async () => { const e = new Error("无权限"); e.status = 403; throw e; });
  const c = await render();
  expect(c.textContent).toContain("只有项目经理（只读）、知识管理员、业务负责人");
});

test("54-v4：五个页签，默认知识规则；项目经理只读，没有输入框和提交", async () => {
  roles = ["consultant"];
  stub.settingsRules = vi.fn(async () => ({ ...VIEW, mode: "readonly", can_propose: false }));
  stub.catalogProducts = vi.fn(async () => []);
  const c = await render();
  const tabs = [...c.querySelectorAll('[role="tab"]')].map((b) => b.textContent);
  expect(tabs).toEqual(["产品与模块配置", "交付规则", "知识规则", "公司模板", "版本与审批"]);
  expect(c.querySelector('[role="tab"][aria-selected="true"]').textContent).toBe("知识规则");
  expect(c.textContent).toContain("只读");
  expect(c.querySelector('input[aria-label="零命中聚类看近几天"]')).toBeNull();
  expect(btn(c, "提交审批")).toBeUndefined();
  expect(c.textContent).toContain("SOC × 近期涉及的行业 × 近期涉及的地域");
  expect(btn(c, "设定默认组合")).toBeUndefined();
  await act(async () => btn(c, "公司模板").click());
  expect(c.textContent).toContain("知识管理员维护，业务负责人审批");
  expect(c.textContent).not.toMatch(/可写率|商机|⛔|够写|有短板|把握不大|够不够|D1～D8/);
});

test("X21：负责人设定可写率默认组合，须写理由", async () => {
  roles = ["project_lead"];
  stub.settingsRules = vi.fn(async () => ({ ...VIEW, mode: "approve", can_propose: false, can_approve: true, can_set_default: true }));
  stub.catalogProducts = vi.fn(async () => [{ code: "SOC", name: "安全运营中心", modules: [], deliverables: [] },
    { code: "IRE", name: "应急响应", modules: [], deliverables: [] }]);
  stub.setWritableDefault = vi.fn(async () => ({ id: 3, status: "applied" }));
  const c = await render("/settings/rules?tab=kb");
  expect(btn(c, "设定默认组合").disabled).toBe(true);
  const sel = c.querySelector('select[aria-label="默认产品"]');
  await act(async () => { sel.value = "IRE"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  await act(async () => type(c.querySelector('input[aria-label="默认组合理由"]'), "本季度主推应急"));
  await act(async () => btn(c, "设定默认组合").click());
  expect(stub.setWritableDefault).toHaveBeenCalledWith("本季度主推应急", { product: "IRE", industry: "", region: "" });
});

test("A19：产品与模块配置有“就绪”列，显示 x/y，点开看缺项", async () => {
  stub.settingsRules = vi.fn(async () => VIEW);
  stub.catalogProducts = vi.fn(async () => [
    { code: "SOC", name: "安全运营中心", version: "abc", ready: true, modules: [], deliverables: [],
      readiness: { passed: 10, total: 11, required_ok: true,
        missing: [{ name: "可写率目标", level: "建议", missing: ["KB_WRITABLE_TARGETS"] }] } },
    { code: "XYZ", name: "虚拟产品", version: "def", ready: false, modules: [], deliverables: [],
      readiness: { passed: 9, total: 11, required_ok: false,
        missing: [{ name: "调研题库", level: "必需", missing: ["knowledge/question_bank/xyz.yaml"] }] } },
  ]);
  const c = await render("/settings/rules?tab=prod");
  const heads = [...c.querySelectorAll('section[aria-label="产品与模块配置"] th')].map((t) => t.textContent);
  expect(heads).toContain("就绪");
  expect(btn(c, "10/11")).toBeTruthy();
  expect(c.textContent).not.toContain("knowledge/question_bank/xyz.yaml");
  await act(async () => btn(c, "9/11").click());
  expect(c.textContent).toContain("调研题库");
  expect(c.textContent).not.toContain("knowledge/question_bank/xyz.yaml");
  expect(c.textContent).not.toContain(".yaml");
  expect(c.textContent).toContain("必需");
  await act(async () => btn(c, "9/11").click());
  expect(c.textContent).not.toContain("knowledge/question_bank/xyz.yaml");
});

test("D35 交付规则：知识管理员提议缩短默认保留期，生成审批卡；知识规则页签不列保留期；审批卡标敏感", async () => {
  const ret = { key: "retention.default_months", label: "默认保留期（验收后月数）", value: 6, default: 6, since: "", group: "delivery" };
  stub.settingsRules = vi.fn(async () => ({ ...VIEW, items: [...VIEW.items, ret] }));
  stub.proposeRules = vi.fn(async () => ({ id: 9, status: "pending" }));
  let c = await render("/settings/rules?tab=kb");
  expect(c.querySelector('input[aria-label="默认保留期（验收后月数）"]')).toBeNull();
  act(() => root.unmount()); el.remove();
  c = await render("/settings/rules?tab=dlv");
  expect(c.textContent).toContain("验收后 6 个月");
  const months = c.querySelector('input[aria-label="默认保留期改为（月）"]');
  await act(async () => type(months, "25"));
  expect(btn(c, "提交审批").disabled).toBe(true);
  await act(async () => type(months, "3"));
  expect(btn(c, "提交审批").disabled).toBe(true);
  await act(async () => type(c.querySelector('input[aria-label="保留期改动理由"]'), "客户制度要求"));
  await act(async () => btn(c, "提交审批").click());
  expect(stub.proposeRules).toHaveBeenCalledWith("客户制度要求", { "retention.default_months": 3 });
  expect(c.textContent).toContain("敏感项");
  act(() => root.unmount()); el.remove();
  roles = ["project_lead"];
  stub.settingsRules = vi.fn(async () => ({ ...VIEW, mode: "approve", can_propose: false, can_approve: true, items: [...VIEW.items, ret] }));
  stub.approvals = vi.fn(async () => ({ cards: [{ id: 9, kind: "rules", title: "规则与阈值改动（含敏感项）", reason: "客户制度要求",
    requested_by: "kadmin", created_at: "2026-12-10T00:00:00", eval_gate: "",
    items: [{ key: ret.key, label: ret.label, value: 3, old_value: 6, sensitive: true }] }] }));
  c = await render("/settings/rules?tab=ver");
  expect(c.querySelector('[aria-label="负责人审批"]').textContent).toContain("敏感");
});

test("工作项1150 D20：公司模板页签内嵌真实功能（版本列表、上传），不再是“即将上线”占位", async () => {
  stub.settingsRules = vi.fn(async () => ({ ...VIEW, mode: "propose", can_propose: true }));
  stub.catalogProducts = vi.fn(async () => []);
  stub.companyTemplates = vi.fn(async () => ({ mode: "maintain", storage: true, locks: ["资质边界页脚"], versions: [
    { id: 2, label: "v2026.2", status: "pending", status_name: "待业务负责人审批", note: "版本页加密级栏",
      uploaded_by: "km1", uploaded_at: "2026-12-09T01:00:00" }], active: null }));
  const c = await render("/settings/rules?tab=tpl");
  expect(stub.companyTemplates).toHaveBeenCalled();
  expect(c.textContent).not.toContain("即将");
  expect(c.textContent).toContain("v2026.2");
  expect(c.textContent).toContain("待业务负责人审批");
});

test("单1199 #7 加载中显示 Loading，取数失败显示 LoadFail 带重试，不是空白", async () => {
  const c = await render();
  expect(c.textContent).toContain("加载中");
  act(() => root.unmount()); el.remove();
  stub.settingsRules = () => Promise.reject(new Error("boom"));
  const c2 = await render();
  expect(c2.querySelector('[role="alert"]').textContent).toContain("这部分没取到");
  expect(btn(c2.querySelector('[role="alert"]'), "重试")).toBeTruthy();
});

test("单1199 #7 产品表取数失败不当成空表：LoadFail 带重试", async () => {
  stub.settingsRules = () => Promise.resolve(VIEW);
  stub.catalogProducts = () => Promise.reject(new Error("boom"));
  const c = await render("/settings/rules?tab=prod");
  expect(c.querySelector('[role="alert"]').textContent).toContain("产品与模块配置");
  expect(c.querySelector("table")).toBeNull();
});

test("六期 1199 第16项：不露文件路径与命令行：知识规则页没有 yaml 路径，产品页没有 product-check", async () => {
  stub.settingsRules = vi.fn(async () => VIEW);
  stub.catalogProducts = vi.fn(async () => []);
  stub.approvals = vi.fn(async () => ({ cards: [] }));
  let c = await render("/settings/rules?tab=kb");
  expect(c.textContent).not.toMatch(/\.yaml|knowledge\/controls/);
  act(() => root.unmount()); el.remove();
  c = await render("/settings/rules?tab=prod");
  expect(c.textContent).not.toContain("product-check");
});

test("issue 1525 A226 交付规则：任务超时、回收催办、场次上限等列在交付规则页签，知识管理员提议走审批卡，项目经理只读", async () => {
  const dl = [
    { key: "delivery.task_timeout.remind_workdays", label: "任务超时 · 提醒（工作日）", value: 3, default: 3, since: "", group: "delivery" },
    { key: "delivery.onsite_daily_max", label: "每日现场场次上限（场）", value: 4, default: 4, since: "", group: "delivery" },
  ];
  stub.settingsRules = vi.fn(async () => ({ ...VIEW, items: [...VIEW.items, ...dl] }));
  stub.proposeRules = vi.fn(async () => ({ id: 11, status: "pending" }));
  let c = await render("/settings/rules?tab=kb");
  expect(c.querySelector('input[aria-label="每日现场场次上限（场）"]')).toBeNull();     // 知识规则页签不列交付项
  act(() => root.unmount()); el.remove();
  c = await render("/settings/rules?tab=dlv");
  expect(c.textContent).toContain("默认签署链");
  expect(c.textContent).toContain("公司级角色模板");
  expect(c.textContent).toContain("任务超时 · 提醒（工作日）");
  const cap = c.querySelector('input[aria-label="每日现场场次上限（场）"]');
  await act(async () => type(cap, "3"));
  const submit = btn(c, "提交交付规则审批");
  expect(submit.disabled).toBe(true);                                                 // 没填理由
  await act(async () => type(c.querySelector('input[aria-label="交付规则改动理由"]'), "客户排期只给半天"));
  await act(async () => btn(c, "提交交付规则审批").click());
  expect(stub.proposeRules).toHaveBeenCalledWith("客户排期只给半天", { "delivery.onsite_daily_max": 3 });
  act(() => root.unmount()); el.remove();
  stub.settingsRules = vi.fn(async () => ({ ...VIEW, mode: "readonly", can_propose: false, items: [...VIEW.items, ...dl] }));
  c = await render("/settings/rules?tab=dlv");
  expect(c.textContent).toContain("任务超时 · 提醒（工作日）");
  expect(c.querySelector('input[aria-label="每日现场场次上限（场）"]')).toBeNull();
});

test("六期 A224（1523） 交付规则：审阅分级默认表按交付件类型列签 / 审 / 看 / 免，改动写理由走审批卡，降级标敏感", async () => {
  const opts = [{ value: "sign", label: "签" }, { value: "review", label: "审" }, { value: "glance", label: "看" }, { value: "exempt", label: "免" }];
  const tiers = [
    { key: "review_tier.D4", label: "审阅分级 · 现状评估报告", value: "sign", default: null, since: "", group: "delivery", options: opts },
    { key: "review_tier.D2", label: "审阅分级 · 调研包", value: null, default: null, since: "", group: "delivery", options: opts },
  ];
  const ret = { key: "retention.default_months", label: "默认保留期（验收后月数）", value: 6, default: 6, since: "", group: "delivery" };
  stub.settingsRules = vi.fn(async () => ({ ...VIEW, items: [...VIEW.items, ...tiers, ret] }));
  stub.proposeRules = vi.fn(async () => ({ id: 10, status: "pending" }));
  const c = await render("/settings/rules?tab=dlv");
  expect(c.textContent).toContain("验收后 6 个月");
  const tbl = c.querySelector('[aria-label="审阅分级默认表"]');
  expect(tbl.textContent).toContain("现状评估报告");
  expect(tbl.textContent).toContain("按产品配置");
  expect(tbl.textContent).not.toContain("D4");
  const sel = c.querySelector('select[aria-label="现状评估报告审阅分级"]');
  await act(async () => { sel.value = "review"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(btn(c, "提交分级审批").disabled).toBe(true);
  expect(c.textContent).toContain("降级为敏感项");
  await act(async () => type(c.querySelector('input[aria-label="审阅分级改动理由"]'), "模板稳定"));
  await act(async () => btn(c, "提交分级审批").click());
  expect(stub.proposeRules).toHaveBeenCalledWith("模板稳定", { "review_tier.D4": "review" });
});

// 六期 A234（#1534）：产品与模块配置显示全景字段清单（产品 × 9 维度）与产品基线；知识管理员提议走审批卡，其他角色只读
const DIMS = [["client", "客户概况"], ["drivers", "驱动"], ["scope", "范围"], ["delivery", "交付与验收"], ["schedule", "周期里程碑"],
  ["stakeholders", "干系人"], ["constraints", "约束"], ["expectations", "期望与口径"], ["risks", "风险假设"]];
const fl = (extra = 0) => DIMS.map(([key, name], i) => ({ key, name, count: i === 0 ? 3 + extra : 2,
  fields: Array.from({ length: i === 0 ? 3 + extra : 2 }, (_, j) => `${name}字段${j + 1}`), readonly: false }));
const PRODS = [
  { code: "DSM", name: "数据安全管理体系建设", version: "v9", ready: true, modules: [], deliverables: [], facts: fl(1), facts_total: 20,
    baselines: [{ kind: "问卷", items: 30, version: "v9", flow: "知识管理员审 → 业务负责人批" },
      { kind: "资料清单", items: 7, required: 4, version: "v9", flow: "知识管理员审 → 业务负责人批" },
      { kind: "观察清单", items: null, version: "v9", flow: "知识管理员审 → 业务负责人批" }] },
  { code: "SOC", name: "安全运营中心", version: "v3", ready: true, modules: [], deliverables: [], facts: fl(), facts_total: 19, baselines: [] },
];

test("A234：全景字段清单矩阵（产品 × 9 维度）与后端字段清单一致，产品基线列版本；项目经理只读", async () => {
  roles = ["consultant"];
  stub.settingsRules = vi.fn(async () => ({ ...VIEW, mode: "readonly", can_propose: false }));
  stub.catalogProducts = vi.fn(async () => PRODS);
  const c = await render("/settings/rules?tab=prod");
  const sec = c.querySelector('section[aria-label="全景字段清单"]');
  expect([...sec.querySelectorAll("thead th")].map((t) => t.textContent)).toEqual(["产品", ...DIMS.map(([, n]) => n), "合计"]);
  const rows = [...sec.querySelectorAll("tbody tr")].map((r) => [...r.querySelectorAll("td")].map((t) => t.textContent));
  expect(rows[0]).toEqual(["DSM 数据安全管理体系建设", "4", "2", "2", "2", "2", "2", "2", "2", "2", "20"]);
  expect(rows[1][1]).toBe("3");
  expect(sec.querySelector("td[title]").getAttribute("title")).toContain("客户概况字段4");
  expect(sec.textContent).toContain("只读");
  expect(sec.querySelector("textarea")).toBeNull();
  const base = c.querySelector('section[aria-label="产品基线"]');
  const brows = [...base.querySelectorAll("tbody tr")].map((r) => [...r.querySelectorAll("td")].map((t) => t.textContent));
  expect(brows.map((r) => r[0])).toEqual(["问卷", "资料清单", "观察清单"]);
  expect(brows[1]).not.toContain("7 项（必需 4）");   // issue 2621：v10.2 基线表去掉“条目”列，条目数放版本格 title
  expect([...base.querySelectorAll("tbody tr")][1].cells[2].getAttribute("title")).toBe("7 项（必需 4）");
  expect(brows[0]).toContain("v9");
  expect(base.textContent).toContain("版本与审批");
});

test("A234：知识管理员提议改字段清单，须写理由，提交后出负责人审批卡", async () => {
  stub.settingsRules = vi.fn(async () => VIEW);
  stub.catalogProducts = vi.fn(async () => PRODS);
  stub.proposeFieldList = vi.fn(async () => ({ id: 3, status: "pending", created: true }));
  const c = await render("/settings/rules?tab=prod");
  const sec = c.querySelector('section[aria-label="全景字段清单"]');
  expect(btn(sec, "提交字段清单提议").disabled).toBe(true);
  await act(async () => {
    const s = sec.querySelector('select[aria-label="提议维度"]');
    s.value = "constraints";
    s.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await act(async () => type(sec.querySelector('textarea[aria-label="字段清单提议理由"]'), "约束维度加上线窗口"));
  await act(async () => btn(sec, "提交字段清单提议").click());
  expect(stub.proposeFieldList).toHaveBeenCalledWith("DSM", "constraints", "约束维度加上线窗口");
  expect(sec.textContent).toContain("审批卡");
});

test("版本与审批页签带待审数（v10 rules-*）", async () => {
  stub.settingsRules = vi.fn(async () => ({ ...VIEW, pending: [{ id: 3, items: [], reason: "x" }, { id: 4, items: [], reason: "y" }] }));
  stub.approvals = vi.fn(async () => ({ cards: [] }));
  const c = await render();
  expect([...c.querySelectorAll('[role="tab"]')].map((t) => t.textContent)).toContain("版本与审批 2");
});
