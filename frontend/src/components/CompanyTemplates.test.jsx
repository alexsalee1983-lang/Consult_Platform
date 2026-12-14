// 六期 A168（#985）：公司模板——知识管理员上传须写修订说明、负责人对待审批版本可批准/退回（退回须写理由）、
// 项目经理只读；锁定区拒收的原因原样显示；客户模板只项目经理可传，严格保护不收。接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "pm1" } }) }));
const { default: CompanyTemplates, ClientTemplate } = await import("./CompanyTemplates.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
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
  expect(btn(c, "上传新版本").disabled).toBe(true);
  expect(btn(c, "批准")).toBeUndefined();
  const input = c.querySelector('input[aria-label="模板文件"]');
  Object.defineProperty(input, "files", { value: [new File(["x"], "母版.docx")] });
  await act(async () => input.dispatchEvent(new Event("change", { bubbles: true })));
  const note = c.querySelector('input[aria-label="修订说明"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(note, "改页眉");
    note.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => btn(c, "上传新版本").click());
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

test("对外格式：项目经理可上传客户模板；严格保护不收", async () => {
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

test("对外格式：项目成员看不到上传", async () => {
  stub.members = vi.fn(async () => [{ username: "pm1", project_role: "member" }]);
  stub.clientTemplate = vi.fn(async () => ({ storage: true, template: { uploaded_by: "pm0" }, strict: false }));
  const c = await render(<ClientTemplate code="BANK-A" />);
  expect(c.textContent).toContain("导出使用客户指定模板");
  expect(btn(c, "上传客户模板")).toBeUndefined();
});
