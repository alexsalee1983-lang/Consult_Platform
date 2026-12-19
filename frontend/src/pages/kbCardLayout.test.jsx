// #1586 总成 6.10、A12：版式认可卡——知识专家卡内差异视图（左生效版右本版，逐处标差异）认可版式，办完回我的任务；别人只读。
// 接口一律打桩，只用虚拟内容。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["knowledge_expert"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "u1", roles } }) }));
const { default: KbCard } = await import("./KbCard.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const Tasks = () => <div>我的任务页 {useLocation().state?.notice}</div>;
async function render(path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[path]}><Routes>
      <Route path="/my-tasks" element={<Tasks />} />
      <Route path="/kb/card/:kind" element={<KbCard />} />
    </Routes></MemoryRouter>);
  });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["knowledge_expert"]; });
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent === text);
const LIST = { versions: [
  { id: 5, label: "v2091.2", kind_name: "公司 Word 母版", status: "pending", stage: "reviewed", needs_expert: true, expert_by: "" },
  { id: 4, label: "v2091.1", kind_name: "公司 Word 母版", status: "active", stage: "active", needs_expert: false, expert_by: "" }] };
const CMP = { version: "v2091.2", base: "v2091.1", rows: [
  { part: "页面设置", changed: true, layout: true, diff: [{ op: "-", text: "左边距 3.17cm" }, { op: "+", text: "左边距 4cm" }] },
  { part: "正文", changed: false, layout: false, diff: [] },
  { part: "程序锁定区（资质边界页脚、密级、修订说明位）", changed: false, locked: true }] };

test("版式认可：差异视图左生效版右本版，只列改动部位，认可后回我的任务", async () => {
  stub.companyTemplates = vi.fn(async () => LIST);
  stub.companyTemplateCompare = vi.fn(async () => CMP);
  stub.expertAckCompanyTemplate = vi.fn(async () => ({}));
  const c = await render("/kb/card/layout?ref=5");
  expect(stub.companyTemplateCompare).toHaveBeenCalledWith("5");
  expect(c.textContent).toContain("v2091.2 版式变更待认可");
  const diff = c.querySelector("[aria-label='差异视图']");
  expect(diff.textContent).toContain("左 生效版 v2091.1 · 右 本版 v2091.2");
  expect(c.querySelector("[aria-label='生效版 v2091.1']").textContent).toContain("左边距 3.17cm");
  expect(c.querySelector("[aria-label='本版 v2091.2']").textContent).toContain("左边距 4cm");
  expect(c.textContent).toContain("页面设置");
  expect(c.textContent).not.toContain("正文");                 // 没改的部位不列
  expect(c.textContent).toContain("锁定区未改");
  await act(async () => btn(c, "认可版式").click());
  expect(stub.expertAckCompanyTemplate).toHaveBeenCalledWith(5);
  expect(c.textContent).toContain("我的任务页 已收 1 张");
});

test("版式认可：已认可或已处理的版本显示已处理；非知识专家只读", async () => {
  stub.companyTemplates = vi.fn(async () => ({ versions: [{ ...LIST.versions[0], expert_by: "e2" }] }));
  stub.companyTemplateCompare = vi.fn(async () => CMP);
  let c = await render("/kb/card/layout?ref=5");
  expect(c.textContent).toContain("这张卡已处理");
  act(() => root.unmount()); el.remove();
  roles = ["project_lead"];
  stub.companyTemplates = vi.fn(async () => LIST);
  c = await render("/kb/card/layout?ref=5");
  expect(btn(c, "认可版式")).toBeUndefined();
  expect(c.textContent).toContain("只读");
});
