// 六期 A166：资料删除两步确认流（54-v4 自检 P03 前三步未完成禁用、P04 DC-编号出现在资料删除页、P05 处置分工）。
// 接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { MemoryRouter } from "react-router";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: ClosingDeletion } = await import("./ClosingDeletion.jsx");
const { default: Deletions } = await import("../pages/Deletions.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));
function type(node, value) {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(node, value);
  node.dispatchEvent(new Event("input", { bubbles: true }));
}
const CHAIN = [{ step: "发起", by: "项目经理", what: "输项目代号并勾确认声明" }, { step: "整理清单", by: "平台", what: "列清单" },
  { step: "核对引用", by: "平台", what: "核对引用" }, { step: "终确认", by: "业务负责人", what: "再输代号" }];
const state = (ready, request = null) => ({
  steps: [{ name: "验收", done: true }, { name: "复盘", done: true }, { name: "归档", done: ready }],
  ready, blocked_reason: ready ? "" : "验收、复盘、归档完成后才能发起（还差：归档）", chain: CHAIN, request,
});
const BANNED = /可写率|商机|⛔|够写|有短板|把握不大|够不够|D[1-8]\b/;

test("P03 前三步未完成：发起按钮禁用并说明；P05 处置分工链", async () => {
  stub.closingDeletion = vi.fn(async () => state(false));
  const c = await render(<ClosingDeletion code="BANK-A" isManager />);
  expect(btn(c, "发起资料删除").disabled).toBe(true);
  expect(c.textContent).toContain("还差：归档");
  expect(c.textContent).toContain("业务负责人");
  expect([...c.querySelectorAll('[aria-label="处置分工"] li')].map((li) => li.querySelector("b").textContent))
    .toEqual(["发起", "整理清单", "核对引用", "终确认"]);
  expect(c.textContent).not.toMatch(BANNED);
});

test("P02/P04 就绪后发起：须输代号并勾声明", async () => {
  stub.closingDeletion = vi.fn(async () => state(true));
  stub.startClosingDeletion = vi.fn(async () => ({}));
  const c = await render(<ClosingDeletion code="BANK-A" isManager />);
  await act(async () => btn(c, "发起资料删除").click());
  const go = () => [...c.querySelectorAll("button")].find((b) => b.textContent === "发起");
  expect(go().disabled).toBe(true);
  await act(async () => type(c.querySelector('[aria-label="项目代号"]'), "BANK-A"));
  expect(go().disabled).toBe(true);
  await act(async () => c.querySelector('[aria-label="确认声明"]').click());
  expect(go().disabled).toBe(false);
  stub.closingDeletion = vi.fn(async () => state(true, { id: 5, kind: "closing", status: "pending", certificate_no: "" }));
  await act(async () => go().click());
  expect(stub.startClosingDeletion).toHaveBeenCalledWith("BANK-A", "BANK-A", true);
  expect(c.textContent).toContain("等业务负责人终确认");
  expect(btn(c, "发起资料删除")).toBeUndefined();
});

test("非项目经理看不到发起按钮", async () => {
  stub.closingDeletion = vi.fn(async () => state(true));
  const c = await render(<ClosingDeletion code="BANK-A" isManager={false} />);
  expect(btn(c, "发起资料删除")).toBeUndefined();
  expect(c.textContent).toContain("项目经理发起，业务负责人终确认");
});

const ROW = { id: 5, project_code: "BANK-A", tier: "standard", kind: "closing", status: "pending", requested_by: "pm1",
  due_by: "2027-01-08", overdue: false, flowback_allowed: true, certificate_no: "" };

test("资料删除页：待终确认行须再输代号 + 声明才能终确认，确认后出现 DC-编号", async () => {
  stub.deletions = vi.fn(async () => [ROW]);
  stub.deletion = vi.fn(async () => ({ ...ROW, pending_counts: { documents: 3 }, flowback_suggested: [] }));
  stub.confirmDeletion = vi.fn(async () => ({}));
  const c = await render(<MemoryRouter><Deletions /></MemoryRouter>);
  expect(c.textContent).toContain("待终确认");
  expect(c.textContent).toContain("结项处置");
  await act(async () => btn(c, "查看").click());
  const ok = () => btn(c.querySelector('[aria-label="删除申请 5"]'), "终确认删除");   // issue 2032：英雄区另有“终确认删除…”
  await act(async () => {
    const sel = c.querySelector("select");
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set.call(sel, "none");
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(ok().disabled).toBe(true);
  await act(async () => type(c.querySelector('[aria-label="项目代号"]'), "BANK-A"));
  await act(async () => c.querySelector('[aria-label="确认声明"]').click());
  expect(ok().disabled).toBe(false);
  stub.deletions = vi.fn(async () => [{ ...ROW, status: "confirmed", certificate_no: "DC-0108-05" }]);
  stub.deletion = vi.fn(async () => ({ ...ROW, status: "confirmed", confirmed_by: "lead1", certificate_no: "DC-0108-05" }));
  await act(async () => ok().click());
  expect(stub.confirmDeletion).toHaveBeenCalledWith(5, "none", [], "BANK-A", true);
  expect(c.textContent).toContain("DC-0108-05");
  expect(c.textContent).toContain("待客户签收");
});

test("审计员只读：没有终确认与撤销按钮", async () => {
  stub.deletions = vi.fn(async () => [ROW]);
  stub.deletion = vi.fn(async () => ({ ...ROW, pending_counts: { documents: 3 }, flowback_suggested: [] }));
  const c = await render(<MemoryRouter><Deletions readOnly /></MemoryRouter>);
  expect(c.textContent).toContain("审计员只读");
  await act(async () => btn(c, "查看").click());
  expect(btn(c, "终确认删除")).toBeUndefined();
  expect(btn(c, "撤销申请")).toBeUndefined();
  expect(c.textContent).toContain("待业务负责人终确认");
});

test("A169 收尾四节点按后端顺序显示，处置节点带保留期倒计时", async () => {
  const nodes = [{ id: "accept", name: "验收", done: true, state: "ok" }, { id: "retro", name: "复盘", done: false, state: "cur" },
    { id: "archive", name: "归档", done: false, state: "todo" },
    { id: "dispose", name: "处置", done: false, state: "todo", due_on: "2027-07-15", days_left: 180 }];
  stub.closingDeletion = vi.fn(async () => ({ ...state(false), nodes }));
  const c = await render(<ClosingDeletion code="BANK-A" isManager />);
  const chips = [...c.querySelectorAll('[aria-label="收尾顺序"] .u-chip')].map((x) => x.textContent);
  expect(chips).toEqual(["验收 ✓", "复盘", "归档", "处置"]);
  expect(c.querySelector('[aria-label="保留期倒计时"]').textContent).toBe("保留期还剩 180 天（2027-07-15 到期）");
  expect(c.textContent).not.toMatch(BANNED);
});

test("issue 2610 交付件未全部定稿：发起置灰，逐项列缺项并带链接到该交付件（不显示内部编号）", async () => {
  stub.closingDeletion = vi.fn(async () => ({
    ...state(true), ready: false, blocked_reason: "验收、复盘、归档完成后才能发起（还差：交付件定稿 2 件）",
    missing_deliverables: [{ code: "D4", title: "差距分析报告" }, { code: "D6", title: "" }],
  }));
  const c = await render(<MemoryRouter><ClosingDeletion code="BANK-A" isManager /></MemoryRouter>);
  expect(btn(c, "发起资料删除").disabled).toBe(true);
  expect(btn(c, "发起资料删除").title).toContain("交付件全部定稿");
  const links = [...c.querySelectorAll('[aria-label="未定稿交付件"] a')];
  expect(links.map((a) => a.getAttribute("href"))).toEqual(["/project/BANK-A/docs?d=D4", "/project/BANK-A/docs?d=D6"]);
  expect(links.map((a) => a.textContent)).toEqual(["→ 差距分析报告", "→ 制度包"]);
  expect(c.textContent).toContain("还差：交付件定稿 2 件");
  expect(c.textContent).not.toMatch(BANNED);
});
