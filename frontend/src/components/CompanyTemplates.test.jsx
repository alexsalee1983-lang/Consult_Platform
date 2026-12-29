// 六期 A168（#985）：公司模板——知识管理员上传须写修订说明、负责人对待审批版本可批准/退回（退回须写理由）、
// 项目经理只读；锁定区拒收的原因原样显示；客户模板只项目经理可传，严格保护不收。接口打桩，只用虚拟客户。
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "pm1" } }) }));
const { default: CompanyTemplates, ClientTemplate, TemplateCandidates } = await import("./CompanyTemplates.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const BANNED = /可写率|商机|⛔|够写|有短板|把握不大|够不够|D[1-8]\b/;
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));
const V = [
  { id: 2, label: "v2026.2", status: "pending", status_name: "待业务负责人审批", note: "版本页加密级栏", uploaded_by: "km1", reject_reason: "" },
  { id: 1, label: "v2026.1", status: "active", status_name: "生效中", note: "首版", uploaded_by: "km1", reject_reason: "" },
];
const LOCKS = ["资质边界页脚", "密级标识", "修订说明位"];

test("业务负责人：待审批版本可批准；退回须写理由", async () => {
  stub.companyTemplates = vi.fn(async () => ({ mode: "approve", storage: true, versions: V, locks: LOCKS }));
  stub.approveCompanyTemplate = vi.fn(async () => ({}));
  const c = await render(<CompanyTemplates />);
  expect(c.textContent).toContain("待业务负责人审批");
  expect(c.textContent).toContain("资质边界页脚、密级标识、修订说明位");
  expect(c.textContent).not.toMatch(BANNED);
  expect(c.textContent).not.toContain("专家认可");
  expect([...c.querySelectorAll("button")].filter((b) => b.textContent === "批准")).toHaveLength(1);   // 只对待审批的
  await act(async () => btn(c, "批准").click());
  expect(stub.approveCompanyTemplate).toHaveBeenCalledWith(2);
  await act(async () => btn(c, "退回").click());
  expect(btn(c, "确认退回").disabled).toBe(true);
  expect(c.querySelector('input[type="file"]')).toBeNull();          // 负责人不上传
});

test("知识管理员：上传须选文件并写修订说明；锁定区拒收原因原样显示", async () => {
  stub.companyTemplates = vi.fn(async () => ({ mode: "maintain", storage: true, versions: [], locks: LOCKS }));
  stub.uploadCompanyTemplate = vi.fn(async () => { throw Object.assign(new Error("x"), { status: 422, detail: { summary: "缺少程序锁定区：资质边界页脚，拒收", missing: ["资质边界页脚"] } }); });
  const c = await render(<CompanyTemplates />);
  expect(c.textContent).toContain("还没有公司模板");
  expect(btn(c, "提交修订（走审批）").disabled).toBe(true);
  expect(btn(c, "批准")).toBeUndefined();
  const input = c.querySelector('input[aria-label="模板文件"]');
  Object.defineProperty(input, "files", { value: [new File(["x"], "母版.docx")] });
  await act(async () => input.dispatchEvent(new Event("change", { bubbles: true })));
  const note = c.querySelector('input[aria-label="修订说明"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(note, "改页眉");
    note.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => btn(c, "提交修订（走审批）").click());
  expect(stub.uploadCompanyTemplate).toHaveBeenCalled();
  expect(c.textContent).toContain("缺少程序锁定区：资质边界页脚，拒收");
});

test("项目经理只读：没有上传、批准、试导出", async () => {
  stub.companyTemplates = vi.fn(async () => ({ mode: "readonly", storage: true, versions: V, locks: LOCKS }));
  const c = await render(<CompanyTemplates />);
  expect(c.textContent).toContain("只读");
  expect(btn(c, "批准")).toBeUndefined();
  expect(btn(c, "试导出")).toBeUndefined();
  expect(c.querySelector('input[type="file"]')).toBeNull();
});

test("AC-settings-15 对外格式：项目经理可上传客户模板；严格保护不收", async () => {
  stub.members = vi.fn(async () => [{ username: "pm1", project_role: "manager" }]);
  stub.clientTemplate = vi.fn(async () => ({ storage: true, template: null, strict: false }));
  let c = await render(<ClientTemplate code="BANK-A" />);
  expect(c.textContent).toContain("随项目资料删除");
  expect(btn(c, "上传客户模板")).toBeTruthy();
  act(() => root.unmount()); el.remove();
  stub.clientTemplate = vi.fn(async () => ({ storage: true, template: null, strict: true }));
  c = await render(<ClientTemplate code="GRID-B" />);
  expect(c.textContent).toContain("严格保护项目资料不出客户现场");
  expect(btn(c, "上传客户模板")).toBeUndefined();
});

test("AC-settings-15 对外格式：项目成员看不到上传", async () => {
  stub.members = vi.fn(async () => [{ username: "pm1", project_role: "member" }]);
  stub.clientTemplate = vi.fn(async () => ({ storage: true, template: { uploaded_by: "pm0" }, strict: false }));
  const c = await render(<ClientTemplate code="BANK-A" />);
  expect(c.textContent).toContain("导出使用客户指定模板");
  expect(btn(c, "上传客户模板")).toBeUndefined();
});

// ---- 六期 A209（#1496）：版本与审批 ----
const C = [
  { id: 5, label: "v2026.5", stage: "candidate", origin_name: "项目里改过", source_ref: "3 个项目", project_count: 3, note: "访谈提纲题改写", needs_expert: false, expert_by: "", sign_level: false },
  { id: 4, label: "v2026.4", stage: "reviewed", origin_name: "依据变了", source_ref: "条款 8.1.4", project_count: 0, note: "页边距调整", needs_expert: true, expert_by: "", sign_level: false },
  { id: 3, label: "v2026.3", stage: "reviewed", origin_name: "复盘沉淀", source_ref: "", project_count: 0, note: "写法沉淀", needs_expert: false, expert_by: "", sign_level: false },
];
const cand = (mode) => { stub.companyTemplateCandidates = vi.fn(async () => ({ mode, candidates: C })); };
const rowOf = (c, id) => c.querySelector(`tr[data-id="${id}"]`);
const btnIn = (node, text) => [...node.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));

test("版本与审批：候选按后端顺序（涉及项目多的在前）显示来源与项目数，无旧词", async () => {
  cand("approve");
  const c = await render(<TemplateCandidates />);
  const rows = [...c.querySelectorAll("tbody tr")].map((r) => r.dataset.id);
  expect(rows).toEqual(["5", "4", "3"]);
  expect(rowOf(c, 5).textContent).toContain("项目里改过");
  expect(rowOf(c, 5).textContent).toContain("3 个");
  expect(rowOf(c, 4).textContent).toContain("版式变更");
  expect(c.textContent).toContain("审 → 批 → 生效");
  expect(c.textContent).not.toMatch(BANNED);
});

test("AC-kact-18：两级审批按钮按角色显隐：知识管理员只审候选、负责人只批已审、版式变更等专家认可", async () => {
  cand("maintain");
  let c = await render(<TemplateCandidates />);
  expect(btnIn(rowOf(c, 5), "审")).toBeTruthy();
  expect(btnIn(rowOf(c, 4), "审")).toBeUndefined();
  expect(btnIn(c, "批")).toBeUndefined();
  stub.reviewCompanyTemplate = vi.fn(async () => ({}));
  await act(async () => btnIn(rowOf(c, 5), "审").click());
  expect(stub.reviewCompanyTemplate).toHaveBeenCalledWith(5, true);
  act(() => root.unmount()); el.remove();

  cand("approve");
  c = await render(<TemplateCandidates />);
  expect(btnIn(rowOf(c, 5), "批")).toBeUndefined();
  expect(btnIn(rowOf(c, 4), "批").disabled).toBe(true);          // 版式变更没有专家认可
  expect(btnIn(rowOf(c, 3), "批").disabled).toBe(false);
  expect(btnIn(c, "审")).toBeUndefined();
  act(() => root.unmount()); el.remove();

  cand("expert");
  c = await render(<TemplateCandidates />);
  expect(btnIn(rowOf(c, 4), "认可（版式）")).toBeTruthy();
  expect(btnIn(rowOf(c, 3), "认可（版式）")).toBeUndefined();
  act(() => root.unmount()); el.remove();

  cand("readonly");
  c = await render(<TemplateCandidates />);
  expect(c.textContent).toContain("只读");
  for (const t of ["审", "批", "退回", "认可（版式）"]) expect(btnIn(c, t)).toBeUndefined();
});

test("差异视图逐处列出新增与删去", async () => {
  cand("maintain");
  stub.companyTemplateCompare = vi.fn(async () => ({ version: "v2026.5", base: "v2026.2", rows: [
    { part: "封面与正文", changed: true, layout: false, diff: [{ op: "-", text: "旧提纲题" }, { op: "+", text: "新提纲题" }] },
    { part: "页面设置", changed: false, layout: true, diff: [] },
    { part: "程序锁定区（资质边界页脚、密级、修订说明位）", changed: false, locked: true },
  ] }));
  const c = await render(<TemplateCandidates />);
  await act(async () => btnIn(rowOf(c, 5), "看差异").click());
  const box = c.querySelector('[aria-label="版本对比"]');
  expect(box.textContent).toContain("v2026.5 与 v2026.2");
  expect(box.querySelector('[data-op="-"]').textContent).toContain("删去");
  expect(box.querySelector('[data-op="+"]').textContent).toContain("新提纲题");
  expect(box.textContent).toContain("锁定");
});

test("公司模板页（60-v10）：模板库清单、新版候选四种触发、去版本与审批；组件无硬编码颜色", async () => {
  const src = readFileSync(join(process.cwd(), "src/components/CompanyTemplates.jsx"), "utf-8");
  // 去掉注释再查（注释里的 #985 等是工作项号，不是颜色）
  expect(src.replace(/\/\*[\s\S]*?\*\/|\/\/.*/g, "")).not.toMatch(/#[0-9a-fA-F]{3,8}\b|rgba?\(/);
  stub.companyTemplates = vi.fn(async () => ({ mode: "approve", storage: true, versions: V, locks: LOCKS }));
  cand("approve");
  const c = await render(<CompanyTemplates />);
  expect(c.textContent).toContain("待业务负责人审批");
  expect(c.querySelector('[role="tablist"]')).toBeNull();   // 不再套内层页签
  const h3 = [...c.querySelectorAll("h3")].map((h) => h.textContent);
  expect(h3).toEqual(expect.arrayContaining(["模板库清单 v1 · 41 项", "新版候选 · 4 种触发"]));
  expect(c.querySelector('a[href="/settings/rules?tab=ver"]').textContent).toBe("→ 去 版本与审批");
  expect(c.textContent).toContain("3 条候选待审，其中 1 条含版式变更");
  expect(stub.companyTemplateCandidates).toHaveBeenCalled();
});

// 六期 A214（#1501）：模板库五类文本模板按类分组；“在用项目”计数；变量表只读展示
const KINDS = [
  { kind: "notice", name: "授权与告知书", outward: true, clause_change: true, note: "条款全文锁定", active: 7,
    variables: [{ name: "客户名", source: "项目全景 · 客户代号", required: true }, { name: "保存期限", source: "平台保留期（月）", required: true }],
    locked: ["legal", "clause1"], sections: [{ key: "title", text: "{{客户名}} 告知书", locked: false }, { key: "legal", text: "【待法务】正式模板待法务定稿", locked: true }, { key: "clause1", text: "1. 平台只接收", locked: true }] },
  { kind: "minutes_internal", name: "会议纪要（内部版）", outward: false, clause_change: false, note: "", active: null,
    variables: [{ name: "会议名", source: "会议", required: true }], locked: ["level"], sections: [{ key: "level", text: "密级：内部", locked: true }] },
];

test("按类分组：Word 母版与文本模板各一组，在用项目计数，变量表只读", async () => {
  const versions = [
    { ...V[1], kind: "word", used_by: 3 },
    { id: 7, label: "v2026.1", kind: "notice", status: "active", status_name: "生效中", note: "首版", uploaded_by: "km1", reject_reason: "", used_by: 2, clause_change: false },
  ];
  stub.companyTemplates = vi.fn(async () => ({ mode: "readonly", storage: true, versions, locks: LOCKS }));
  stub.companyTemplateKinds = vi.fn(async () => ({ mode: "readonly", kinds: KINDS }));
  const c = await render(<CompanyTemplates />);
  const groups = [...c.querySelectorAll('[role="group"]')].map((g) => g.getAttribute("aria-label"));
  expect(groups).toEqual(["公司 Word 母版", "授权与告知书", "会议纪要（内部版）"]);
  const notice = c.querySelector('[role="group"][aria-label="授权与告知书"]');
  expect(notice.querySelector('[data-testid="used-by"]').textContent).toBe("2 个");
  expect(c.querySelector('[role="group"][aria-label="公司 Word 母版"] [data-testid="used-by"]').textContent).toBe("3 个");
  expect(notice.textContent).toContain("条款改动须业务负责人批准");
  expect(notice.querySelector('table[aria-label="授权与告知书变量表"]').textContent).toContain("{{保存期限}}");
  expect(notice.textContent).toContain("锁定区 2 段");
  expect(notice.querySelector("input, textarea")).toBeNull();                      // 变量表只读
  expect(btn(notice, "试导出")).toBeUndefined();                                  // 文本模板没有 Word 试导出
  const internal = c.querySelector('[role="group"][aria-label="会议纪要（内部版）"]');
  expect(internal.textContent).toContain("不外发");
  expect(internal.textContent).toContain("还没有会议纪要（内部版）模板");
  expect(c.textContent).not.toMatch(BANNED);
});
