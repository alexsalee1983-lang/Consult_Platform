// 六期 A245：路线图 A + C（总成 5.14.3）——表格编辑、批量平移、甘特预览冲突标红与季度吸附、程序排程对照、恢复 Agent 起草版。只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { applyEdit, conflicts, diffEdits, shiftRows } from "../roadmapEdit.js";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: RoadmapTable } = await import("./RoadmapTable.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { if (root) { act(() => root.unmount()); el.remove(); root = null; } for (const k in stub) delete stub[k]; });

const row = (id, phase, start_q, quarters, depends = [], extra = {}) => ({
  id, title: `措施${id}`, phase, start_q, end_q: start_q + quarters - 1, quarters, depends, owner: "信息科技部",
  gaps: ["F-01"], tradeoff: "", priority: "中", conflicts: [], ...extra,
});
const ROWS = [row("M-01", "短期", 1, 1), row("M-02", "中期", 3, 2), row("M-03", "中期", 4, 2, ["M-02"])];
const TABLE = {
  quarters: 12, rows: ROWS, gaps: [{ id: "F-01", title: "无夜间值守" }], cards: [{ id: "9", title: "日志平台", state: "decided" }],
  templates: ["一步到位", "三阶段", "先核心后推广"], default_template: "三阶段", agent_draft: true,
  phases: [{ name: "短期", start_q: 1, end_q: 2 }],
};

function change(sel, v) {
  act(() => {
    const s = el.querySelector(`[aria-label="${sel}"]`);
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(s), "value").set.call(s, String(v));
    s.dispatchEvent(new Event("change", { bubbles: true }));
  });
}
const btn = (t) => [...el.querySelectorAll("button")].find((b) => b.textContent === t);
const click = async (t) => { await act(async () => btn(t).dispatchEvent(new MouseEvent("click", { bubbles: true }))); };

test("草稿规则：改起始季度归段、改阶段移到段首、平移越界不动、依赖冲突、只带改过的字段", () => {
  expect(applyEdit(ROWS[1], "start_q", 1)).toMatchObject({ phase: "短期", start_q: 1, end_q: 2 });
  expect(applyEdit(ROWS[1], "phase", "长期")).toMatchObject({ start_q: 7, end_q: 8 });
  expect(applyEdit(ROWS[1], "phase", "中期").start_q).toBe(3);
  const s = shiftRows(ROWS, ["M-01", "M-02"], -1);
  expect(s.stuck).toEqual(["M-01"]);
  expect(s.rows[1]).toMatchObject({ start_q: 2, phase: "短期" });
  expect(conflicts(ROWS)).toEqual({});
  const c = conflicts([ROWS[0], applyEdit(ROWS[1], "start_q", 5), ROWS[2]]);
  expect(c["M-03"][0]).toContain("M-02");
  expect(conflicts([row("M-09", "长期", 12, 2)])["M-09"][0]).toContain("超出");
  expect(diffEdits(ROWS, [ROWS[0], applyEdit(ROWS[1], "owner", "运营部"), ROWS[2]])).toEqual([{ id: "M-02", owner: "运营部" }]);
});

// AC-p59-plan-pack-12：行内改起始季度、甘特实时刷新、依赖冲突标红且不能保存、保存只带改过的字段（勾选批量后移见下一个用例）
test("表格改起始季度：甘特实时刷新、依赖冲突标红并禁止保存；改回后保存只带改过的字段", async () => {
  stub.roadmapTable = () => Promise.resolve(TABLE);
  const saved = [];
  stub.roadmapSave = (code, body) => { saved.push([code, body]); return Promise.resolve({ ...TABLE, rows: ROWS }); };
  await render(<RoadmapTable code="BANK-A" />);
  for (const h of ["阶段", "起始季度", "前置依赖", "牵头部门", "对应差距", "来源决策卡", "优先级"]) {
    expect(el.querySelector("table[aria-label='路线图表格']").textContent).toContain(h);
  }
  expect(el.querySelector("[data-bar='M-02']").getAttribute("x")).toBe(String(230 + 2 * 60 + 3));
  change("M-02 起始季度", 6);
  expect(el.querySelector("[data-bar='M-02']").getAttribute("x")).toBe(String(230 + 5 * 60 + 3));
  expect(el.querySelector("[data-bar='M-03']").getAttribute("stroke")).toBe("var(--crim)");
  expect(el.textContent).toContain("1 项冲突");
  expect(btn("保存").disabled).toBe(true);
  change("M-02 起始季度", 4);
  change("M-01 牵头部门", "运营部");
  expect(btn("保存").disabled).toBe(false);
  await click("保存");
  expect(saved).toEqual([["BANK-A", { edits: [{ id: "M-01", owner: "运营部" }, { id: "M-02", start_q: 4 }] }]]);
  expect(el.textContent).toContain("已保存 2 行");
});

test("勾选行整体后移一季；没勾选提示先勾选", async () => {
  stub.roadmapTable = () => Promise.resolve(TABLE);
  await render(<RoadmapTable code="BANK-A" />);
  await click("勾选行后移一季");
  expect(el.textContent).toContain("先勾选要平移的行");
  act(() => el.querySelector("[aria-label='勾选 M-02']").click());
  act(() => el.querySelector("[aria-label='勾选 M-03']").click());
  await click("勾选行后移一季");
  expect(el.querySelector("[aria-label='M-02 起始季度']").value).toBe("4");
  expect(el.querySelector("[aria-label='M-03 起始季度']").value).toBe("5");
  expect(el.textContent).toContain("后移一季 2 行");
});

// AC-p59-plan-pack-13：拖动甘特条按季度吸附，等于改表格起始季度
test("甘特拖动按季度吸附，等于改起始季度", async () => {
  stub.roadmapTable = () => Promise.resolve(TABLE);
  await render(<RoadmapTable code="BANK-A" />);
  const svg = el.querySelector("svg[aria-label='路线图甘特预览']");
  svg.getBoundingClientRect = () => ({ left: 0, width: 230 + 12 * 60 });
  const bar = el.querySelector("[data-bar='M-01']");
  act(() => bar.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, clientX: 240 })));
  act(() => svg.dispatchEvent(new MouseEvent("mousemove", { bubbles: true, clientX: 240 + 70 })));
  act(() => svg.dispatchEvent(new MouseEvent("mouseup", { bubbles: true })));
  expect(el.querySelector("[aria-label='M-01 起始季度']").value).toBe("2");
});

// AC-p59-plan-pack-14：选节奏模板、排程出原 / 新对照与例外，接受才写回，可恢复 Agent 起草版（可复现、约束见 test_roadmap_table_a245.py）
test("程序排程：默认节奏取决策卡，先出原 / 新对照与例外，接受才写回；恢复 Agent 起草版", async () => {
  stub.roadmapTable = () => Promise.resolve(TABLE);
  const calls = [];
  const after = [row("M-01", "短期", 1, 1), row("M-02", "短期", 1, 2), row("M-03", "中期", 3, 2, ["M-02"])];
  stub.roadmapSchedule = (code, body) => {
    calls.push(body);
    return Promise.resolve(body.accept ? { ...TABLE, rows: after, schedule: { changed: ["M-02", "M-03"] } }
      : { changed: ["M-02", "M-03"], before: ROWS, after, explanation: "按“一步到位”节奏排程：共 3 项，改期 2 项",
        exceptions: [{ id: "M-03", kind: "capacity", text: "M-03 措施M-03：人力上限内排不下" }] });
  };
  stub.roadmapRestore = () => Promise.resolve(TABLE);
  await render(<RoadmapTable code="BANK-A" />);
  await click("Agent 排程");
  const tpl = el.querySelector("[aria-label='程序排程'] select");
  expect(tpl.value).toBe("三阶段");
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set.call(tpl, "一步到位");
    tpl.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await act(async () => [...el.querySelectorAll("[aria-label='程序排程'] button")].find((b) => b.textContent === "排程").click());
  expect(calls[0]).toMatchObject({ template: "一步到位", accept: false });
  const cmp = el.querySelector("table[aria-label='排程结果对照']").textContent;
  expect(cmp).toContain("Q3～Q4");
  expect(cmp).toContain("Q1～Q2");
  expect(el.textContent).toContain("例外：M-03");
  await click("接受排程");
  expect(calls[1]).toMatchObject({ template: "一步到位", accept: true });
  expect(el.textContent).toContain("改期 2 项");
  expect(el.querySelector("[aria-label='M-02 起始季度']").value).toBe("1");
  await click("恢复 Agent 起草版");
  expect(el.textContent).toContain("已恢复 Agent 起草版");
});

// AC-p59-plan-pack-02：路线图没有 Agent 起草版，空态写下一步，不出假数据
test("没有 Agent 起草版：空状态，不出假数据", async () => {
  stub.roadmapTable = () => Promise.resolve({ ...TABLE, rows: [], agent_draft: false });
  await render(<RoadmapTable code="BANK-A" />);
  expect(el.textContent).toContain("路线图还没有 Agent 起草版");
  expect(el.querySelector("table")).toBe(null);
});
