// issue 2034（v10 对齐第 4 步）：第 13 / 14 / 19 页 A 类差异——启动材料、启动会（会后）、中期会（会前）补上的
// 区块标题、表头、按钮与图表（docs/v10对齐核对-2026-12-22.md 第 13、14、19 节）。接口打桩，只用虚拟客户 BANK-A。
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
const { default: MeetingTabs, MIDTERM } = await import("./MeetingTabs.jsx");
const { default: MeetingGate } = await import("./MeetingGate.jsx");
const { pageTitle } = await import("../cockpit/navTree.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; for (const k in stub) delete stub[k]; });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(node, url = "/project/BANK-A") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[url]}>{node}</MemoryRouter>); });
  await flush();
  await flush();
  return el;
}
const heads = (c) => [...c.querySelectorAll("h2,h3,h4")].map((h) => h.textContent);
const ths = (c) => [...c.querySelectorAll("th")].map((t) => t.textContent);
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.trim() === t);
const charts = (c) => c.querySelectorAll("svg[role=img]").length;

// ---- 第 13 页 启动材料 ----
const row = (i, cat, where = "on") => ({ category: cat, category_name: { A: "范围", B: "周期" }[cat], key: `k${i}`, label: `事项${i}`,
  suggested: `建议${i}`, source: "合同要点卡", where, default_where: "on" });
const pack = (ready) => ({
  items: [{ key: "ppt", name: "启动会 PPT", format: "pptx", note: "" }],
  confirm: Array.from({ length: 14 }, (_, i) => row(i + 1, i < 8 ? "A" : "B", i % 5 ? "on" : "after")),
  rail: { doubts: [], golden: [], gates: [] }, export: { ready, note: ready ? "" : "内部评审签字后可导出" }, where_locked: true,
});

test("A-13-1～3 启动材料：表头 类 / 建议答案 / 定于 / 会上结果，确认事项分布图，登记签回、下一页、定稿", async () => {
  stub.kickoffPack = async () => pack(true);
  stub.members = async () => [];
  stub.meetings = async () => ({ items: [{ id: 3, kind: "kickoff" }] });
  stub.meeting = async () => ({ id: 3, items: [{ id: 1, key: "k1", result: "confirm", result_name: "确认" }, { id: 2, key: "k2", result: "change", result_name: "改为", value: "分两批" }] });
  const c = await render(<KickoffPack code="BANK-A" />);
  await act(async () => btn(c, "显示全部 14 项").click());
  const sec = c.querySelector("[aria-label='请您确认清单']");
  expect(ths(sec)).toEqual(expect.arrayContaining(["类", "确认事项", "建议答案", "定于", "会上结果", "来源"]));
  expect(sec.textContent).toContain("改为：分两批");
  expect(sec.querySelectorAll("tbody tr").length).toBe(12);
  expect(btn(sec, "上一页").disabled).toBe(true);
  await act(async () => btn(sec, "下一页").click());
  expect(sec.querySelectorAll("tbody tr").length).toBe(2);
  expect(c.querySelector("svg[role=img][aria-label^='确认事项分布']")).toBeTruthy();
  expect(btn(c, "定稿").disabled).toBe(true);
  await act(async () => btn(c, "登记签回").click());
  expect(document.querySelector("[aria-label='登记签回'], [role=dialog]")).toBeTruthy();
});

// ---- 第 14 页 启动会（会后） ----
const item = (id, category, label, extra = {}) => ({ id, category, category_name: { A: "范围", B: "周期" }[category], key: `k${id}`, label,
  suggested: `建议${id}`, source: "合同要点卡", result: "", value: "", draft: false, ...extra });
const kickoff = () => {
  stub.meetings = async () => ({ items: [{ id: 7, kind: "kickoff", status: "confirmed" }] });
  stub.meeting = async () => ({ id: 7, kind: "kickoff", kind_name: "启动会", status: "confirmed",
    items: [item(1, "A", "组织范围", { result: "confirm" }), item(2, "B", "现场窗口", { result: "pending" })] });
  stub.clientMeetings = async () => ({ items: [] });
  stub.meetingReflow = async () => ({ rows: Array.from({ length: 12 }, (_, i) => ({ id: i + 1, text: `条目${i + 1}`, disp: "确认", tags: [], dest: "项目全景" })) });
  stub.meetingPreview = async () => ({ effects: [], unmarked: 0, drafts: 0 });
};

test("A-14-1～4 启动会会后：回流预览 / 纪要 区块、回流表头、确认事项环、导入 / 导出离线记录 / 重开 / 分页 / 提交回流 / 客户版 / 内部版", async () => {
  kickoff();
  const c = await render(<MeetingTabs code="BANK-A" kind="kickoff" title="启动会" />, "/project/BANK-A/n1-meet?stage=post");
  expect(heads(c)).toEqual(expect.arrayContaining(["回流预览", "纪要"]));
  expect(ths(c.querySelector("[aria-label='回流预览']"))).toEqual(expect.arrayContaining(["序", "会上记的", "记为", "去向（可改）"]));
  expect(charts(c)).toBeGreaterThan(0);
  for (const t of ["导入", "导出离线记录", "重开", "上一页", "下一页", "提交回流", "客户版", "内部版"]) expect(btn(c, t), t).toBeTruthy();
  await act(async () => btn(c, "下一页").click());
  expect(c.querySelector("[aria-label='回流预览'] tbody").textContent).toContain("条目11");
  await act(async () => btn(c, "导出离线记录").click());
  const dlg = c.querySelector("[aria-label='离线录入']");
  expect(ths(dlg)).toEqual(["形态", "怎么用", "怎么回来"]);
  expect(btn(dlg, "导出离线确认表").disabled).toBe(false);
  await act(async () => btn(dlg, "关闭").click());
  await act(async () => btn(c, "客户版").click());
  expect(c.querySelector("[aria-label='纪要骨架']")).toBeTruthy();
  await act(async () => btn(c, "内部版").click());
  expect(c.querySelector("[aria-label='会上记录']")).toBeTruthy();
});

test("A-14-1、A-14-4 会后关口：区块标题、“通过关口 ①”、未放行时“去处理 →”链到启动材料", async () => {
  stub.gates = async () => ({ gates: [{ id: "1", name: "关口 ①", title: "确认单与授权书签回", after: "启动会后", released: null,
    checks: [{ key: "scope", label: "范围与计划确认单签回", met: true, detail: "" }], allowed_actions: ["release"], blocked_reason: "" }] });
  const c = await render(<MeetingGate code="BANK-A" gid="1" />);
  expect(heads(c)).toContain("会后关口");
  expect(btn(c, "通过关口 ①").disabled).toBe(false);
  const go = [...c.querySelectorAll("a")].find((a) => a.textContent.includes("去处理"));
  expect(go.getAttribute("href")).toBe("/project/BANK-A/n1-mat");
});

// ---- 第 19 页 中期会（会前） ----
test("A-19-1～5 中期会：页头标题、议程 / 参会与分工 区块、我方 | 分工 表、议程结构图、导入 / 导出离线记录 / 定分工 / 复制通知文本 / 导出离线记录表 / 导出会议 PPT", async () => {
  expect(pageTitle("n3-meet", "standard")).toBe("中期会");
  const ppt = [];
  stub.midtermReturn = async () => ({ meeting: null });
  stub.meetingPrep = async () => ({ roles: { lead: "", scribe: "", timer: "" }, members: [{ username: "pm1", name: "林舟" }], agenda: [] });
  stub.midtermPpt = async (code) => { ppt.push(code); };
  const c = await render(<MeetingTabs code="BANK-A" src={MIDTERM} title="中期汇报会" />, "/project/BANK-A/n3-meet");
  expect(heads(c)).toEqual(expect.arrayContaining(["议程", "参会与分工"]));
  expect(ths(c.querySelector("[aria-label='参会与分工']"))).toEqual(["我方", "分工"]);
  expect(c.querySelector("svg[role=img][aria-label^='议程结构']")).toBeTruthy();
  for (const t of ["导入", "导出离线记录", "确定分工", "复制通知文本", "导出离线记录表", "导出会议 PPT", "开始会议"]) expect(btn(c, t), t).toBeTruthy();
  await act(async () => btn(c, "导出会议 PPT").click());
  expect(ppt).toEqual(["BANK-A"]);
  await act(async () => btn(c, "导出离线记录表").click());
  expect(c.querySelector("[aria-label='离线录入']")).toBeTruthy();
});
