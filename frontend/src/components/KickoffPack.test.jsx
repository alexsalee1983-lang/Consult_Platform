// 六期 A102 续：启动包会前版（示意 36）。四件清单、“请您确认”A～G 预填与来源、右栏只放存疑 / 黄金样例差异 / 质量门，
// 签字后一键导出。接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (async () => ({})) }),
}));
const { default: KickoffPack } = await import("./KickoffPack.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.includes(text));
// issue 1528 第 7 条：换成工作台外壳，页签按 v7 启动材料
const tab = async (c, name) => { await act(async () => { [...c.querySelectorAll("[role='tab']")].find((t) => t.textContent.startsWith(name)).click(); }); };

const pack = (over = {}) => ({
  items: [
    { key: "ppt", name: "启动会 PPT", format: "pptx", note: "按 A53 模板 14 页" },
    { key: "confirm_sheet", name: "范围与计划确认单", format: "docx", note: "A～G 逐项" },
    { key: "materials", name: "资料清单", format: "xlsx", note: "按产品基线" },
    { key: "notice", name: "客户数据授权与告知书", format: "docx", note: "模板待法务" },
  ],
  confirm: [
    { category: "A", category_name: "范围", key: "org_scope", label: "组织范围", suggested: "BANK-A 科技部", source: "合同要点卡" },
    { category: "C", category_name: "接口人", key: "contact", label: "日常接口人", suggested: "", source: "待补" },
    { category: "C", category_name: "接口人", key: "exec_audience", label: "高层汇报对象", suggested: "分管副行长", source: "产品基线", where: "after", why: "需客户内部请示" },
  ],
  rail: {
    doubts: [{ key: "contact", label: "日常接口人", category: "C" }],
    golden: [],
    gates: [
      { key: "card", name: "合同要点卡已核对", ok: true },
      { key: "guard", name: "无机密级内容", ok: false },
    ],
  },
  export: { ready: false, note: "内部评审签字（D1 已签署）后可一键导出全部" },
  ...over,
});

test("四件、A～G 预填与来源、右栏只放存疑与未过质量门；未签不能导出", async () => {
  stub.kickoffPack = async () => pack();
  const c = await render(<KickoffPack code="BANK-A" />);
  for (const t of ["启动会 PPT", "范围与计划确认单", "资料清单", "授权与告知书"]) expect(c.textContent).toContain(t);
  expect(c.textContent).toContain("A 范围");
  expect(c.textContent).toContain("BANK-A 科技部");
  expect(c.textContent).toContain("合同要点卡");
  const rail = c.querySelector("[aria-label='待你处理']");
  expect(rail.textContent).toContain("存疑 1");
  expect(rail.textContent).toContain("日常接口人");
  expect(rail.textContent).toContain("质量门 1/2");
  expect(rail.textContent).toContain("无机密级内容");
  expect(rail.textContent).not.toContain("黄金样例");           // 没有差异就不放
  expect(c.querySelector(".grid-main")).toBeNull();            // issue 2583：同演示 v10.2，待你处理排在清单下方，不另起并排栅格
  expect(c.querySelector("[aria-label='请您确认清单']").classList.contains("pnl")).toBe(false); // issue 2583：演示清单表直接在工作台里，不是面板卡片
  expect(btn(c, "导出编辑").disabled).toBe(true);
  expect(c.textContent).toContain("内部评审签字（D1 已签署）后可一键导出全部");
});

test("签字后一键导出；单件下载；黄金样例差异有就放", async () => {
  stub.kickoffPack = async () => pack({
    export: { ready: true, note: "" },
    rail: { doubts: [], golden: [{ key: "weeks", label: "周期", text: "周期 12 周（样例 10 周）" }], gates: [{ key: "card", name: "合同要点卡已核对", ok: true }] },
  });
  stub.kickoffPackExport = vi.fn(async () => ({}));
  stub.kickoffPackFile = vi.fn(async () => ({}));
  const c = await render(<KickoffPack code="BANK-A" />);
  const rail = c.querySelector("[aria-label='待你处理']");
  expect(rail.textContent).toContain("与黄金样例差异 1");
  expect(rail.textContent).toContain("周期 12 周（样例 10 周）");
  expect(rail.textContent).not.toContain("存疑");
  await act(async () => { btn(c, "导出编辑").click(); });
  expect(stub.kickoffPackExport).toHaveBeenCalledWith("BANK-A");
  await tab(c, "范围与计划确认单");
  await act(async () => { [...c.querySelectorAll("[aria-label='范围与计划确认单'] button")][0].click(); });
  expect(stub.kickoffPackFile).toHaveBeenCalledWith("BANK-A", "confirm_sheet");
});

test("issue 1231 / 1528：工作台页签按 v7（待确认事项 … 预判问答）；预判问答由 Agent 起草（kickoff 阶段），新手默认展开", async () => {
  stub.kickoffPack = async () => pack();
  stub.slidesQa = vi.fn(async () => ({ stage: "kickoff", points: 7, qa: [{ q: "会出测评结论吗？", a: "不会，只做差距分析。" }], demo: false }));
  const c = await render(<KickoffPack code="BANK-A" />);
  const tabs = [...c.querySelectorAll("[role='tab']")].map((t) => t.textContent.split(" ")[0]);
  expect(tabs).toEqual(["待确认事项", "资料清单", "范围与计划确认单", "授权与告知书", "启动会", "预判问答"]);
  expect(c.querySelector("[aria-label='请您确认清单']")).not.toBeNull();
  await tab(c, "预判问答");
  expect(c.querySelector("[aria-label='请您确认清单']")).toBeNull();
  await act(async () => { btn(c, "Agent 起草预判问答").click(); });
  expect(stub.slidesQa).toHaveBeenCalledWith("BANK-A", "kickoff");
  const item = c.querySelector("details.exp");
  expect(item.open).toBe(true);
  expect(item.textContent).toContain("会出测评结论吗？");
});

test("issue 1335 请您确认清单：在哪确认列（v10 表头“定于”）（会上 / 会后 + 理由）与计数", async () => {
  stub.kickoffPack = async () => pack();
  const c = await render(<KickoffPack code="BANK-A" />);
  const sec = c.querySelector("[aria-label='请您确认清单']");
  expect([...sec.querySelectorAll("th")].map((t) => t.textContent)).toEqual(["类", "事项", "建议答案", "定于", "会上结果"]);   // issue 2583：列同演示 v10.2
  expect(sec.textContent).toContain("会上确认 2 · 会后确认 1");
  const row = [...sec.querySelectorAll("tr")].find((r) => r.textContent.includes("高层汇报对象"));
  expect(row.textContent).toContain("会后");
  expect(row.textContent).toContain("需客户内部请示");
});

test("issue 1342 在哪确认会前可改：点“改”落库并按返回刷新；启动会开了以后只读", async () => {
  const sent = [];
  stub.kickoffPack = async () => pack();
  stub.kickoffPackWhere = async (code, key, where) => {
    sent.push([key, where]);
    const p = pack();
    p.confirm = p.confirm.map((r) => (r.key === key ? { ...r, where, default_where: r.where || "on" } : r));
    return p;
  };
  const c = await render(<KickoffPack code="BANK-A" />);
  const sec = c.querySelector("[aria-label='请您确认清单']");
  await act(async () => { sec.querySelector("[aria-label='组织范围改到会后']").click(); });
  expect(sent).toEqual([["org_scope", "after"]]);
  const row = [...sec.querySelectorAll("tr")].find((r) => r.textContent.includes("组织范围"));
  expect(row.textContent).toContain("会后");
  expect(row.textContent).toContain("已改（基线默认会上）");
  expect(sec.textContent).toContain("会上确认 1 · 会后确认 2");
});

test("issue 1342 启动会已开：在哪确认只读，不出“改”按钮", async () => {
  stub.kickoffPack = async () => pack({ where_locked: true });
  const c = await render(<KickoffPack code="BANK-A" />);
  const sec = c.querySelector("[aria-label='请您确认清单']");
  expect(sec.querySelector("[aria-label='组织范围改到会后']")).toBeNull();
  expect(sec.textContent).toContain("启动会已开");
});

test("issue 1373 / 1528：启动会 PPT 页签给统一工作台入口与模板结构", async () => {
  stub.kickoffPack = async () => pack();
  const c = await render(<KickoffPack code="BANK-A" />);
  await tab(c, "启动会 PPT");
  const wb = c.querySelector('[aria-label="工作台入口"]');
  expect(wb.querySelector("a").getAttribute("href")).toBe("/project/BANK-A/n1-mat?d=D1");
  expect(c.querySelector("[aria-label='请您确认清单']")).toBeNull();
});

test("issue 1528：定稿去启动包签字（D1）；首次作业指导默认展开", async () => {
  stub.kickoffPack = async () => pack();
  const c = await render(<KickoffPack code="BANK-A" />);
  expect(c.querySelector("[aria-label^='工作台 · 启动材料']")).not.toBeNull();
  expect(c.querySelector("details.wb-guide").open).toBe(true);
  await act(async () => { btn(c, "定稿").click(); });
  expect(c.querySelector("dialog[aria-label^='定稿']")).not.toBeNull();
});

test("页头：有 level 1 标题“材料”（每页四层的页头层）", async () => {
  stub.kickoffPack = async () => pack();
  const c = await render(<KickoffPack code="BANK-A-1" />);
  expect(c.querySelector("h1")?.textContent).toBe("材料");
});

test("issue 2518（总成附录 C“各工序页导出 Excel”）：资料清单页签导出 Excel，复用 A107 资料清单接口", async () => {
  stub.kickoffPack = async () => pack();
  stub.clientMaterialsXlsx = vi.fn(async () => ({}));
  const c = await render(<KickoffPack code="BANK-A" />);
  await tab(c, "资料清单");
  const b = btn(c.querySelector("[aria-label='资料清单']"), "导出 Excel");
  expect(b).toBeTruthy();
  await act(async () => { b.click(); });
  expect(stub.clientMaterialsXlsx).toHaveBeenCalledWith("BANK-A");
});
