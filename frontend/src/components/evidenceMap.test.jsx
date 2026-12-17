// 六期 E5（issue 1514）：调研准备 › 信息源地图，对照总成 v3.5 5.13.2 与演示 v10 调研准备首页签。接口打桩，只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
const calls = [];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => { calls.push([k, ...a]); return (stub[k] || (() => new Promise(() => {})))(...a); } }),
}));
const { default: EvidenceMap } = await import("./EvidenceMap.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el, loc;
function Loc() { loc = useLocation(); return null; }
const tick = async () => { await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
async function render(path = "/project/BANK-A/n2-prep") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[path]}><EvidenceMap code="BANK-A" base="/project/BANK-A" /><Loc /></MemoryRouter>);
  });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; calls.length = 0; });
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.trim().startsWith(t));
const click = async (b) => { await act(async () => { b.click(); }); await tick(); };

const cell = (dept, role, ways) => ({ dept, role, ways });
const STATES = (n) => [["todo", "待获取"], ["answered", "已答未证"], ["proven", "已证实"], ["conflict", "有冲突"], ["followup", "待追问"]]
  .map(([key, name]) => ({ key, name, n: n[key] || 0 }));
const MAP = {
  departments: ["信息科技部", "审计部", "风险管理部"],
  rows: [
    { control: "LOG-1", domain: "日志", questions: 1, na: false, na_reason: "", state: "todo", check: "gap",
      cells: [cell("信息科技部", "", []), cell("审计部", "", []), cell("风险管理部", "", [])] },
    { control: "ORG-1", domain: "组织", questions: 2, na: false, na_reason: "", state: "proven", check: "",
      cells: [cell("信息科技部", "lead", ["问", "谈"]), cell("审计部", "witness", ["问"]), cell("风险管理部", "", [])] },
    { control: "PRC-1", domain: "流程", questions: 1, na: false, na_reason: "", state: "conflict", check: "few_depts",
      cells: [cell("信息科技部", "lead", ["问"]), cell("审计部", "", []), cell("风险管理部", "", [])] },
  ],
  states: STATES({ todo: 1, proven: 1, conflict: 1 }),
  summary: { rows: 3, gaps: 1, few_depts: 1, na: 0 },
};

test("满宽矩阵：列头只放部门名，列宽均分（colgroup 一首列 + 每部门一列），格子显示主责 / 印证与取证方式", async () => {
  stub.prepMap = async () => MAP;
  const c = await render();
  const heads = [...c.querySelectorAll("thead th")].map((t) => t.textContent);
  expect(heads).toEqual(["控制项", "信息科技部", "审计部", "风险管理部"]);
  expect(c.querySelector("thead").textContent).not.toContain("接口人");
  expect(c.querySelectorAll("colgroup col")).toHaveLength(4);
  expect(c.querySelector("table.mx")).toBeTruthy();
  const org = [...c.querySelectorAll("tbody tr")][1];
  expect([...org.querySelectorAll("td")].map((t) => t.textContent)).toEqual(["主责问谈", "印证问", ""]);
  expect(org.querySelector("td.lead")).toBeTruthy();
});

test("五态细条在矩阵上方，点某段筛出对应行并写进地址，再点取消", async () => {
  stub.prepMap = async () => MAP;
  const c = await render();
  const bar = c.querySelector('[aria-label="取证计划五态"]');
  expect(bar.compareDocumentPosition(c.querySelector("table")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(bar.textContent).toContain("有冲突 1");
  await click(btn(c, "有冲突"));
  expect(loc.search).toBe("?st=conflict");
  expect([...c.querySelectorAll("tbody tr")].map((r) => r.querySelector("th .mono").textContent)).toEqual(["PRC-1"]);
  await click(btn(c, "有冲突"));
  expect(loc.search).toBe("");
  expect(c.querySelectorAll("tbody tr")).toHaveLength(3);
});

test("缺口提示：没有部门取证、不足两个部门标在行头，实时检查汇总", async () => {
  stub.prepMap = async () => MAP;
  const c = await render();
  const rh = [...c.querySelectorAll("tbody th")];
  expect(rh[0].textContent).toContain("没有部门取证");
  expect(rh[0].className).toContain("bad");
  expect(rh[2].textContent).toContain("不足两个部门");
  expect(c.querySelector('[role="status"]').textContent).toContain("1 项没有部门取证");
});

test("标不适用必须写理由，提交后行显示理由并可恢复；增删控制项、加部门只给跳转", async () => {
  stub.prepMap = async () => MAP;
  const na = { ...MAP, rows: MAP.rows.map((r) => (r.control === "LOG-1" ? { ...r, na: true, na_reason: "客户本期无该场景", check: "" } : r)),
    summary: { ...MAP.summary, gaps: 0, na: 1 } };
  stub.prepMapNa = async () => na;
  stub.prepMapNaUndo = async () => MAP;
  const c = await render();
  await click(btn(c, "标不适用"));
  const submit = [...c.querySelectorAll('button[type="submit"]')][0];
  expect(submit.disabled).toBe(true);
  const ta = c.querySelector("textarea");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "客户本期无该场景");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click(submit);
  expect(calls.find((x) => x[0] === "prepMapNa")).toEqual(["prepMapNa", "BANK-A", "LOG-1", "客户本期无该场景"]);
  expect(c.textContent).toContain("不适用：客户本期无该场景");
  await click(btn(c, "恢复适用"));
  expect(calls.find((x) => x[0] === "prepMapNaUndo")).toEqual(["prepMapNaUndo", "BANK-A", "LOG-1"]);
  expect(c.textContent).not.toContain("不适用：");
  const links = [...c.querySelectorAll("a")].map((a) => a.getAttribute("href"));
  expect(links).toContain("/project/BANK-A/p0-facts");
  expect(links).toContain("/project/BANK-A/change");
});

test("没有部门、没有控制项时给空态，接口失败给重试", async () => {
  stub.prepMap = async () => ({ ...MAP, departments: [], rows: [] });
  let c = await render();
  expect(c.textContent).toContain("还没有部门");
  act(() => root.unmount()); el.remove();
  stub.prepMap = async () => { throw new Error("x"); };
  c = await render();
  expect(btn(c, "重试")).toBeTruthy();
});

// 六期 A250（总成 2.7 做法 2、5）：标不适用 / 恢复适用乐观更新，失败回滚并提示；超过 100 行的矩阵只渲染可见行
test("标不适用：本地先变（提交未返回时已显示理由），失败回滚并提示“没保存上 · 原因”", async () => {
  stub.prepMap = async () => MAP;
  stub.prepMapNa = () => new Promise(() => {});
  const c = await render();
  await click(btn(c, "标不适用"));
  const ta = c.querySelector("textarea");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "客户本期无该场景");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { ta.form.requestSubmit(); });
  expect(c.textContent).toContain("不适用：客户本期无该场景");
  act(() => root.unmount()); el.remove();
  stub.prepMapNa = async () => { throw Object.assign(new Error("别人刚改过"), { status: 409 }); };
  const c2 = await render();
  await click(btn(c2, "标不适用"));
  const ta2 = c2.querySelector("textarea");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta2, "客户本期无该场景");
    ta2.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { ta2.form.requestSubmit(); });
  await tick();
  expect(c2.textContent).not.toContain("不适用：客户本期无该场景");
  expect(c2.querySelector("[role=alert]").textContent).toBe("没保存上 · 别人刚改过");
});

test("长矩阵虚拟化：300 个控制项只渲染可见窗口，上下用占位行撑高", async () => {
  const rows = Array.from({ length: 300 }, (_, i) => ({ ...MAP.rows[1], control: `C-${i}` }));
  stub.prepMap = async () => ({ ...MAP, rows, summary: { ...MAP.summary, rows: 300 } });
  const c = await render();
  const real = c.querySelectorAll("tbody tr:not([aria-hidden])");
  expect(real.length).toBeGreaterThan(0);
  expect(real.length).toBeLessThan(60);
  expect(c.querySelector("tbody tr[aria-hidden]")).toBeTruthy();
});
