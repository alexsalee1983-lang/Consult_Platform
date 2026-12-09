// 五期 A75：驾驶舱输入、需求、分析、输出四页共用 CockpitDesk——状态一行 + 待你做 + 记录默认折叠；
// 各页“待你做”件数与左栏该环节待办数、全景总数同一来源。只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["consultant"] } }),
}));
const { InputPage, RequirementsPage, AnalysisPage, OutputPage } = await import("../pages/ProjectPages.jsx");
const { default: ProjectRail } = await import("./ProjectRail.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
async function render(node, path = "/project/BANK-A") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><Routes><Route path="*" element={node} /></Routes></MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const PROJECT = {
  code: "BANK-A", service: "安全运营中心建设", industry: "银行", tier: "standard", phase: 1, phase_name: "调研", open_confirmations: 1,
  deliverables: [{ code: "D1", title: "项目启动", status: "signed" }, { code: "D2", title: "调研包", status: "review" },
    { code: "D3", title: "事实清单", status: "drafting" }],
  confirmations: [],
};
const PANO = {
  current: "c1", my_lanes: ["consultant"],
  columns: [{ id: "c0", name: "启动", status: "done" }, { id: "c1", name: "调研", status: "cur" }, { id: "c2", name: "分析", status: "next" }],
  nodes: [
    { id: "sign:D2", col: "c1", lane: "manager", type: "signoff", status: "cur", title: "签署 D2", target: "/project/BANK-A/deliverables/D2" },
    { id: "card:5", col: "c1", lane: "consultant", type: "card", status: "blk", title: "值班制度说法不一", target: "drawer:card:5" },
    { id: "deliv:D3", col: "c1", lane: "consultant", type: "deliverable", status: "blk", title: "D3 事实清单", target: "/project/BANK-A/deliverables/D3" },
  ],
  edges: [{ from: "card:5", to: "deliv:D3" }],
};
const DESK = {
  groups: [{ key: "conflict", name: "矛盾定案", action: "定案", items: [{ row: "card", key: "c:5", id: 5, kind: "来源冲突", type: "确认卡", title: "值班制度说法不一", options: [], gate: true }] },
    { key: "unsure", name: "拿不准的发现", action: "认可", items: [{ row: "finding", key: "x:F-01", fid: "F-01", domain: "值守", item: "7×24 值守",
      current: "夜间无人", conclusion: "unmet", priority: "高", rule_priority: "高", status: "draft", doubt: false, deliverable: "D4", gate: true }] }],
  other: [], open: 2, gate: 2, sign: [{ code: "D3", status: "drafting", exists: true, blocking: 1 }], history: [{ id: 1, kind: "矛盾定案", title: "旧矛盾", choice_text: "以纪要为准" }],
};
const CUST = { needs_update: { D4: [2] }, items: [
  { id: 3, code: "C-3", text: "统一称“安全运营中心”", source_name: "合同", kind_name: "口径", status: "active", status_name: "生效" },
  { id: 4, code: "C-4", text: "报告加英文摘要", source_name: "顾问对话", kind_name: "形式", status: "pending_pm", status_name: "待项目经理确认" }] };

function stubAll() {
  stub.project = async () => PROJECT;
  stub.panorama = async () => PANO;
  stub.customizations = async () => CUST;
  stub.analysisDesk = async () => DESK;
  stub.cardEvidence = async () => ({ evidence: {} });
  stub.members = async () => [];
  stub.evidences = async () => [{ id: 1, code: "E-1", kind: "document", title: "值班制度.pdf", created_at: "2026-12-01T08:00:00", status: "received" }];
  stub.intake = async () => ({ intake: false });
  stub.surveyPacks = async () => [];
  stub.d2Pack = async () => ({ code: "D2", questions: [] });
  stub.selfevalPacks = async () => [];
  stub.outputs = async () => ({ stages: [], closeout: [] });
}

const PAGES = [["input", "输入", InputPage, 0, "回收记录"], ["requirements", "需求", RequirementsPage, 1, "决定记录"],
  ["analysis", "分析", AnalysisPage, 2, "判断记录"], ["output", "输出", OutputPage, 1, "签署记录"]];

test.each(PAGES)("%s 页用同一个 CockpitDesk：状态一行（关口 + 四类计数）→ 待你做 → 记录默认折叠", async (seg, label, Page, n, rec) => {
  stubAll();
  const c = await render(<Page code="BANK-A" />);
  const desk = c.querySelector(`[data-desk="${seg}"]`);
  expect(desk).toBeTruthy();
  const st = desk.querySelector('[aria-label="状态"]');
  expect(st.textContent).toContain("关口 2 · 调研");
  expect([...st.querySelectorAll("[data-count]")].map((x) => x.textContent.replace(/\s*\d+$/, ""))).toEqual(["待确认", "已确认", "需更新", "已冻结"]);
  expect(desk.querySelector('[aria-label="待你做"] [data-n]').textContent).toBe(String(n));
  const r = desk.querySelector(`details[aria-label="${rec}"]`);
  expect(r.open).toBe(false);
  expect(c.textContent).not.toContain("Agent");
});

test("待你做件数与左栏待办数、全景总数同源", async () => {
  stubAll();
  const c = await render(<><ProjectRail code="BANK-A" /><RequirementsPage code="BANK-A" /></>, "/project/BANK-A/n1-meet");
  const lamps = Object.fromEntries([...c.querySelectorAll('[aria-label="工序"] a[data-light]')].map((a) => [a.getAttribute("href").split("/").pop(), a.dataset.light]));   // 六期 A127：工序树子项有待办亮“等我”
  expect([lamps["n1-meet"], lamps["n2-prep"], lamps["n3-facts"], lamps["n3-report"]]).toEqual(["y", "y", "y", "y"]);   // D2 待签署：按交付件推导亮等我（吸收 PR 929）
  expect(c.querySelector('nav[aria-label="项目导航"] a[href="/project/BANK-A"]').textContent).toBe("驾驶舱4");
  const q = c.querySelector('[data-desk="requirements"] [aria-label="待你做"]');
  expect(q.textContent).toContain("C-4 报告加英文摘要");
  expect(q.querySelector('a[href="/project/BANK-A/n1-meet"]').textContent).toBe("去处理");
  const counts = Object.fromEntries([...c.querySelectorAll("[data-count]")].map((x) => [x.dataset.count, x.textContent.match(/\d+$/)[0]]));
  expect(counts).toEqual({ pend: "1", ok: "1", upd: "1", fz: "0" });
});

test("输出页待你做：待签署来自全景签署节点；确认卡回全景抽屉办", async () => {
  stubAll();
  stub.analysisDesk = () => new Promise(() => {});   // 判断台未取到时，分析退回全景确认卡
  const c = await render(<OutputPage code="BANK-A" />);
  const q = c.querySelector('[data-desk="output"] [aria-label="待你做"]');
  expect(q.querySelector('a[href="/project/BANK-A/deliverables/D2"]').textContent).toBe("去处理");
  const counts = Object.fromEntries([...c.querySelectorAll("[data-count]")].map((x) => [x.dataset.count, x.textContent.match(/\d+$/)[0]]));
  expect(counts).toEqual({ pend: "2", ok: "0", upd: "0", fz: "1" });
});

test("需求页接 A73：待确认变更单与未关闭修订指令进待你做、计数；项目经理确认变更单走 decide 接口；决定记录取 A73 汇总", async () => {
  stubAll();
  stub.changeOrders = async () => ({ items: [{ id: 7, code: "CO-7", request: "加做一次复测", affects: ["D6"], status: "draft", status_name: "待项目经理确认" }] });
  stub.revisionInstructions = async () => ({ open: 1, items: [
    { route: "return", route_name: "签署人退回", ref: "sign:3", deliverable: "D4", section: 2, text: "第 2 章结论太满", open: true }] });
  stub.decisions = async () => ({ items: [{ source: "sign", ref: "sign:1", title: "签署 D1（v1）", result: "范围固定（D1 范围确认单已签）", by_manager: true }] });
  const calls = [];
  stub.decideChangeOrder = async (...a) => { calls.push(a); return {}; };
  const c = await render(<><ProjectRail code="BANK-A" /><RequirementsPage code="BANK-A" /></>, "/project/BANK-A/n1-meet");
  const q = c.querySelector('[data-desk="requirements"] [aria-label="待你做"]');
  expect(q.querySelector("[data-n]").textContent).toBe("3");
  expect(q.textContent).toContain("CO-7 加做一次复测");
  expect(q.querySelector('a[href="/project/BANK-A/deliverables/D4"]')).toBeTruthy();
  expect(Object.fromEntries([...c.querySelectorAll('[aria-label="工序"] a[data-light]')].map((a) => [a.getAttribute("href").split("/").pop(), a.dataset.light]))["n1-meet"]).toBe("y");
  const counts = Object.fromEntries([...c.querySelectorAll("[data-count]")].map((x) => [x.dataset.count, x.textContent.match(/\d+$/)[0]]));
  expect(counts).toEqual({ pend: "2", ok: "1", upd: "2", fz: "0" });
  expect(c.querySelector('section[aria-label="修订指令"]').textContent).toContain("差距分析报告 第 2 章");
  expect(c.querySelector('details[aria-label="决定记录"]').textContent).toContain("范围固定");
  const ok = [...c.querySelectorAll('section[aria-label="变更单"] button')].find((b) => b.textContent === "确认");
  await act(async () => { ok.click(); await new Promise((r) => setTimeout(r, 0)); });
  expect(calls).toEqual([["BANK-A", 7, "confirm"]]);
});

test("A76 输出页同关口待签署合成一张卡：项目经理一次签完；整批拒签时列出各份原因", async () => {
  stubAll();
  const pano = { ...PANO, my_lanes: ["consultant", "manager"], nodes: [...PANO.nodes,
    { id: "sign:D3", col: "c1", lane: "manager", type: "signoff", status: "cur", title: "签署 D3", target: "/project/BANK-A/deliverables/D3" }] };
  stub.panorama = async () => pano;
  const gate = { phase: 1, name: "调研", is_manager: true, ready: true,
    items: [{ deliverable: "D2", reasons: [] }, { deliverable: "D3", reasons: [] }] };
  stub.gateSigns = async () => ({ gates: [gate] });
  const calls = [];
  stub.gateSign = async (...a) => {
    calls.push(a);
    throw Object.assign(new Error("HTTP 409"), { status: 409, detail: { gate: false,
      items: [{ deliverable: "D2", reasons: [] }, { deliverable: "D3", reasons: ["D3 提交后有修改，请重新评审并提交"] }] } });
  };
  const c = await render(<OutputPage code="BANK-A" />);
  const q = c.querySelector('[aria-label="待你做"]');
  const card = q.querySelector("[data-gate='1']");
  expect(card.textContent).toContain("关口 2 · 调研：调研包、调研事实清单 一次签完");   // #1087：不出编号
  expect(q.querySelector('a[href="/project/BANK-A/deliverables/D2"]')).toBeNull();   // 不再逐份列
  expect(q.querySelector("[data-n]").textContent).toBe("2");                        // 件数仍按份算，与左栏同源
  await act(async () => { card.querySelector("button").click(); });
  await act(async () => { [...document.querySelectorAll("dialog.confirm-dlg button")].find((b) => b.textContent === "确认签署").click(); });
  await act(async () => {});
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(calls[0].slice(0, 2)).toEqual(["BANK-A", 1]);
  expect(card.querySelector('[role="alert"]').textContent).toContain("整批未签");
  expect(card.textContent).toContain("调研事实清单");
  expect(card.textContent).toContain("提交后有修改");   // 原因文字由后端给，去编号见 #1087 下一单
  expect(card.querySelector("button").disabled).toBe(true);
});

test("六期 A75：输入页待你做读任务箱本项目条目（自评包催办），Agent 延迟不上页面", async () => {
  stubAll();
  stub.myTasks = async () => ({ tasks: [
    { kind: "selfeval", ref_id: 2, project_code: "BANK-A", title: "客户自评包 SE-1（运维）已超时", link: "/project/BANK-A" },
    { kind: "run_delay", ref_id: 1, project_code: "BANK-A", title: "交付链第 2 步 起草 延迟", link: "/project/BANK-A" },
    { kind: "selfeval", ref_id: 3, project_code: "GRID-B", title: "别的项目自评包", link: "/project/GRID-B" }] });
  const c = await render(<><ProjectRail code="BANK-A" /><InputPage code="BANK-A" /></>, "/project/BANK-A/n2-prep");
  const q = c.querySelector('[data-desk="input"] [aria-label="待你做"]');
  expect(q.querySelector("[data-n]").textContent).toBe("1");
  expect(q.textContent).toContain("客户自评包 SE-1");
  expect(q.textContent).not.toContain("延迟");
  expect(q.querySelector('a[href="/project/BANK-A/n2-prep#stage-prep"]').textContent).toBe("去处理");
  expect(Object.fromEntries([...c.querySelectorAll('[aria-label="工序"] a[data-light]')].map((a) => [a.getAttribute("href").split("/").pop(), a.dataset.light]))["n2-prep"]).toBe("y");
});
