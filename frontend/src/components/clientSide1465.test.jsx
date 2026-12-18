// issue 1465（A193 遗留）：法定须保留标注、客户侧每周上限与会前预读说明接前端；只给项目经理。接口打桩，只用虚拟客户（BANK-A）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { ClientSide } = await import("./PlanMandays.jsx");
const { default: StatutoryHold } = await import("./StatutoryHold.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent === t);
const type = (input, v) => act(() => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, v);
  input.dispatchEvent(new Event("input", { bubbles: true }));
});
const click = async (b) => { await act(async () => b.click()); await tick(); };

// 后端 GET /client-schedule 真实字段（app/project/client_side.view）
const SCHED = { limit: 4, depts: { weeks: ["2027-01-04", "2027-01-11"], this_week: "2027-01-04", rows: [
  { dept: "科技部", over: true, cells: [{ hours: 2, over: false, items: [{ id: 1, label: "资料补交", hours: 2, kind: "material", movable: true }] },
    { hours: 6, over: true, items: [{ id: 2, label: "预读", hours: 3 }, { id: 3, label: "关口签字", hours: 3 }] }] },
  { dept: "合规部", over: false, cells: [{ hours: 0, over: false, items: [] }, { hours: 2, over: false, items: [{ id: 4, label: "预读", hours: 2 }] }] }] },
  suggestions: [{ task_id: 7, dept: "科技部", label: "资料补交", hours: 2, from_week: "2027-01-11", to_week: "2027-01-04",
    text: "科技部 2027-01-11 那周 6 小时，超过约定每周 4 小时：“资料补交”提前到 2027-01-04 那周" }],
  prereads: [{ meeting: "中期汇报", date: "2027-01-14", next: true, rows: [
    { id: 11, dept: "科技部", material: "报告第 3、4 章", minutes: 40, decision: "确认出境数据口径", attendees: "赵工（虚拟）", draft: false },
    { id: null, dept: "合规部", material: "", minutes: 0, decision: "", attendees: "", draft: true }] }] };

test("issue 1465 客户侧安排：按后端字段画热力（超上限红框）、建议文字、预读说明", async () => {
  stub.clientSchedule = async () => SCHED;
  const c = await render(<ClientSide code="BANK-A" />);
  const t = c.querySelector('table[aria-label="客户侧热力"]');
  expect([...t.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["部门", "01-04 周", "01-11 周"]);
  const cells = [...t.querySelectorAll(".heat")];
  expect(cells.map((x) => x.textContent)).toEqual(["2 · 资料补交", "6 · 预读、关口签字", "2 · 预读"]);
  expect(cells.map((x) => x.classList.contains("over"))).toEqual([false, true, false]);
  expect(c.textContent).toContain("超过约定每周 4 小时");
  expect(c.querySelector('[aria-label="调整建议"]').textContent).toContain("提前到 2027-01-04");
  const pre = c.querySelector('[aria-label="会前预读说明"]');
  expect(pre.textContent).toContain("中期汇报 01-14");
  expect(pre.textContent).toContain("40 分钟");
  expect(pre.textContent).toContain("—（知悉）");
  expect(pre.textContent).toContain("平台不代发邮件");
});

test("issue 1465 客户侧安排：非项目经理没有任何编辑入口", async () => {
  stub.clientSchedule = async () => SCHED;
  const c = await render(<ClientSide code="BANK-A" />);
  expect(c.querySelector('[aria-label="每周小时上限"]')).toBeNull();
  for (const t of ["按建议调整", "保存上限", "填写", "修改", "删除", "加一个部门"]) expect(btn(c, t)).toBeUndefined();
});

test("issue 1465 客户侧安排：项目经理改每周上限、采纳建议、填 / 删预读说明", async () => {
  const calls = [];
  stub.clientSchedule = async () => SCHED;
  stub.setClientLimit = async (...a) => { calls.push(["limit", ...a]); return SCHED; };
  stub.adoptClientSuggestion = async (...a) => { calls.push(["adopt", ...a]); return SCHED; };
  stub.putClientPreread = async (...a) => { calls.push(["put", ...a]); return SCHED; };
  stub.deleteClientPreread = async (...a) => { calls.push(["del", ...a]); return null; };
  const c = await render(<ClientSide code="BANK-A" edit />);
  await type(c.querySelector('input[aria-label="每周小时上限"]'), "6");
  await click(btn(c, "保存上限"));
  expect(calls.at(-1)).toEqual(["limit", "BANK-A", 6]);
  expect(c.textContent).toContain("已把每周上限改为 6 小时");
  await click(btn(c, "按建议调整"));
  expect(calls.at(-1)).toEqual(["adopt", "BANK-A", 7, "2027-01-04"]);
  await click(btn(c, "填写"));
  const g = c.querySelector('[aria-label="编辑预读说明"]');
  await type(g.querySelector('[aria-label="要读什么"]'), "报告附录 B");
  await type(g.querySelector('[aria-label="约几分钟"]'), "15");
  await click(btn(g, "保存"));
  expect(calls.at(-1)).toEqual(["put", "BANK-A", { meeting: "中期汇报", dept: "合规部", material: "报告附录 B", minutes: 15,
    decision: "", attendees: "" }]);
  expect(c.textContent).toContain("已保存预读说明");
  expect(btn(c, "删除")).toBeTruthy();   // 只有已存的行能删，待填行没有删除
  expect([...c.querySelectorAll("button")].filter((b) => b.textContent === "删除").length).toBe(1);
  await click(btn(c, "删除"));
  expect(calls.at(-1)).toEqual(["del", "BANK-A", 11]);
  await click(btn(c, "加一个部门"));
  const g2 = c.querySelector('[aria-label="编辑预读说明"]');
  expect(btn(g2, "保存").disabled).toBe(true);
  await type(g2.querySelector('[aria-label="部门"]'), "运维部");
  await click(btn(g2, "保存"));
  expect(calls.at(-1)[2]).toMatchObject({ meeting: "中期汇报", dept: "运维部" });
});

test("issue 1465 客户侧安排：后端拒绝时显示原因", async () => {
  stub.clientSchedule = async () => SCHED;
  stub.setClientLimit = async () => { throw new Error("每周上限在 0～40 小时之间"); };
  const c = await render(<ClientSide code="BANK-A" edit />);
  await type(c.querySelector('input[aria-label="每周小时上限"]'), "99");
  await click(btn(c, "保存上限"));
  expect(c.textContent).toContain("每周上限在 0～40 小时之间");
});

const D = { code: "D3", statutory_hold: false, statutory_basis: "" };

test("issue 1465 法定须保留：项目经理写依据后标注，再取消", async () => {
  const calls = [];
  let changed = 0;
  stub.statutoryHold = async (...a) => { calls.push(a); return {}; };
  const c = await render(<StatutoryHold code="BANK-A" dcode="D3" d={D} isManager onChanged={() => { changed += 1; }} />);
  const b = btn(c, "标注为法定须保留");
  expect(b.disabled).toBe(true);   // 没写依据不能标
  await type(c.querySelector('input[aria-label="法规依据"]'), "《会计档案管理办法》第十四条");
  await click(b);
  expect(calls.at(-1)).toEqual(["BANK-A", "D3", true, "《会计档案管理办法》第十四条"]);
  expect(changed).toBe(1);
  expect(c.textContent).toContain("已标注");
  act(() => root.render(<StatutoryHold code="BANK-A" dcode="D3" d={{ ...D, statutory_hold: true, statutory_basis: "《会计档案管理办法》第十四条" }}
    isManager onChanged={() => {}} />));
  expect(c.textContent).toContain("依据：《会计档案管理办法》第十四条");
  await click(btn(c, "取消标注"));
  expect(calls.at(-1)).toEqual(["BANK-A", "D3", false, ""]);
});

test("issue 1465 法定须保留：非项目经理不出入口，已标注时只读提示", async () => {
  const c = await render(<StatutoryHold code="BANK-A" dcode="D3" d={D} isManager={false} />);
  expect(c.textContent).toBe("");
  act(() => root.render(<StatutoryHold code="BANK-A" dcode="D3" d={{ ...D, statutory_hold: true, statutory_basis: "某法规" }} isManager={false} />));
  expect(c.textContent).toContain("已标注为法定须保留");
  expect(c.querySelector("button")).toBeNull();
});

test("issue 1465 法定须保留：后端拦截（机密级检测）时显示原因", async () => {
  stub.statutoryHold = async () => { throw new Error("法规依据里不要写机密内容，只写法律法规名称和条款"); };
  const c = await render(<StatutoryHold code="BANK-A" dcode="D3" d={D} isManager />);
  await type(c.querySelector('input[aria-label="法规依据"]'), "x");
  await click(btn(c, "标注为法定须保留"));
  expect(c.textContent).toContain("不要写机密内容");
});
