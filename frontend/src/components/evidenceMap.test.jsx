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

test("AC-p59-survey-prep-07：五态细条在矩阵上方，点某段筛出对应行并写进地址，再点取消", async () => {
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

// issue 1687：人改主责 / 印证格、“查看我的改动 · N 格”逐格恢复、一键恢复 Agent 版本（演示 v10 p59MxMine / p59MxReset）
const withEdit = (m) => ({ ...m, summary: { ...m.summary, edited: 1 },
  rows: m.rows.map((r) => (r.control !== "LOG-1" ? r : { ...r, cells: r.cells.map((x, i) => (i ? { ...x, agent_role: "", edited: false }
    : { ...x, role: "lead", agent_role: "", edited: true })) })) });

test("点格子轮换 无 → 主责 → 印证，存后端；人改格虚线标出并提示 Agent 版本", async () => {
  stub.prepMap = async () => MAP;
  stub.prepMapCell = async () => withEdit(MAP);
  const c = await render();
  const first = [...c.querySelectorAll("tbody tr")][0].querySelector("td button");
  await click(first);
  expect(calls.find((x) => x[0] === "prepMapCell")).toEqual(["prepMapCell", "BANK-A", "LOG-1", "信息科技部", "lead"]);
  const td = [...c.querySelectorAll("tbody tr")][0].querySelector("td");
  expect(td.className).toContain("ed");
  expect(td.title).toBe("人改过 · Agent 版本：无");
  const org = [...c.querySelectorAll("tbody tr")][1].querySelector("td button");
  stub.prepMapCell = async () => MAP;
  await click(org);
  expect(calls.filter((x) => x[0] === "prepMapCell").pop()).toEqual(["prepMapCell", "BANK-A", "ORG-1", "信息科技部", "witness"]);
});

test("AC-p59-survey-prep-09：查看我的改动：列控制项、部门、Agent 版本、现在，逐格恢复；一键恢复先确认再整表恢复", async () => {
  stub.prepMap = async () => withEdit(MAP);
  stub.prepMapCellRestore = async () => MAP;
  stub.prepMapReset = async () => MAP;
  const c = await render();
  expect(btn(c, "查看我的改动").textContent).toContain("1");
  await click(btn(c, "查看我的改动"));
  const dlg = c.querySelector('[aria-label="我的改动"]');
  expect(dlg.textContent).toContain("我的改动 · 1 格");
  expect([...dlg.querySelectorAll("tbody td")].slice(0, 4).map((t) => t.textContent)).toEqual(["LOG-1", "信息科技部", "无", "主责"]);
  await click(btn(dlg, "恢复"));
  expect(calls.find((x) => x[0] === "prepMapCellRestore")).toEqual(["prepMapCellRestore", "BANK-A", "LOG-1", "信息科技部"]);
  expect(c.querySelector('[aria-label="我的改动"]').textContent).toContain("没有改过的格");
  stub.prepMap = async () => withEdit(MAP);
  act(() => root.unmount()); el.remove();
  const c2 = await render();
  await click(btn(c2, "一键恢复 Agent 版本"));
  const box = c2.querySelector('[aria-label="一键恢复 Agent 版本"]');
  expect(box.textContent).toContain("你改过的 1 格丢弃");
  expect(calls.some((x) => x[0] === "prepMapReset")).toBe(false);
  await click(btn(box, "整表恢复"));
  expect(calls.some((x) => x[0] === "prepMapReset")).toBe(true);
  expect(c2.querySelector("tbody td.ed")).toBeNull();
});

// issue 1803：附录 F.2 空态“看示例（BANK-A）”，AC-p59-survey-prep-02 后半句
test("AC-p59-survey-prep-02：没有部门 / 没有控制项的空态有“看示例（BANK-A）”，示例只读带水印、不调接口、关闭后计数不变", async () => {
  for (const d of [{ departments: [], rows: [] }, { rows: [] }]) {
    stub.prepMap = async () => ({ ...MAP, ...d, states: STATES({}), summary: { rows: 0, gaps: 0, few_depts: 0, na: 0 } });
    const c = await render();
    const empty = c.querySelector(".empty");
    expect(empty.textContent).toContain("信息源地图定每个控制项找哪些部门");
    const count = () => c.querySelector('[aria-label="取证计划五态"]').textContent + c.querySelector('[role="status"].note').textContent;
    const before = [count(), JSON.stringify(calls)];
    await click(btn(empty, "看示例（BANK-A）"));
    const box = c.querySelector('[aria-label="只读示例"]');
    expect(box.querySelector(".sample-mark").textContent).toBe("示例");
    expect(c.querySelector("dialog").getAttribute("aria-label")).toContain("BANK-A");
    expect(box.querySelector('table[aria-label="示例信息源地图"]').textContent).toContain("OPS.01");
    expect(box.querySelector("button")).toBeNull();   // 只读：示例里没有可改的格子
    await click(c.querySelector('button[aria-label="关闭"]'));
    expect(c.querySelector('[aria-label="只读示例"]')).toBeNull();
    expect([count(), JSON.stringify(calls)]).toEqual(before);
    act(() => root.unmount()); el.remove(); calls.length = 0;
  }
  el = document.body.appendChild(document.createElement("div")); root = createRoot(el);   // 给 afterEach 一个可卸载的根
});
