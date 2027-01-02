// 六期 #1751 产品页（总成 6.6）：页头四指标、候选只给知识管理员（接口只给该字段）、六个页签每行带层、黄金样例单列、无占位按钮；虚拟数据
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { FORBIDDEN_WORDS } from "../kbPanorama.js";

let admin = false;
let observeRows = [];
const asked = [];
const DATA = () => ({
  code: "SOC", name: "SOC 运营体系设计", view_kind: "能力",
  coverage: { rate: 76, covered: 19, total: 25 },
  baseline: { version: "v0", expert_review: "pending", pack: { version: "v1", date: "2026-12-15" } },
  in_use: 1, in_use_codes: ["BANK-A"], roles_note: "项目立项后成为信息源地图的 Agent 默认版本；项目里人改的格子结项时回写候选。", ...(admin ? { candidates: 3 } : {}),
  tabs: {
    scope: [{ domain: "GOV", control: "SOC.ORG.01", name: "运营组织", checkpoints: 6, required: true, layer: "产品基线" },
      { domain: "", control: "", name: "银行 行业依据 2 项", checkpoints: null, required: true, layer: "行业包 · 银行" },
      { domain: "", control: "", name: "报告框架与汇报大纲", checkpoints: null, required: true, layer: "公司格式骨架" }],
    roles: [{ control: "SOC.ORG.01", name: "职责与编制", lead: "安全负责人", witness: ["管理层"], ways: ["问", "料"], layer: "产品基线", source: "推算" },
      { control: "SOC.PRC.01", name: "告警研判", lead: "值班分析员", witness: ["安全运营"], ways: ["谈", "看", "验"], layer: "产品基线", source: "本体" }],
    questions: [{ checkpoint: "SOC.ORG.01.a", control: "SOC.ORG.01", objective: "职责逐岗写明", questions: 2, status: "题库", options: ["未建立", "临时做法", "有制度并执行"], layer: "产品基线" },
      { checkpoint: "SOC.PRC.07.b", control: "SOC.PRC.07", objective: "误报回顾", questions: 0, status: "空槽", options: [], layer: "产品基线" },
      { checkpoint: "SOC.PRC.02.a", control: "SOC.PRC.02", objective: "处置升级时限", questions: 1, status: "待审候选", candidates: 2, options: [], layer: "产品基线" }],
    observe: observeRows,
    docs: [{ id: "M-01", name: "组织架构与安全岗位职责文件", provider: "安全负责人", required: true, checkpoints: ["SOC.ORG.01"], layer: "产品基线" },
      { id: "M-05", name: "近 3 个月安全工单导出", provider: "安全分析", required: false, checkpoints: [], layer: "产品基线" }],
    outputs: [{ code: "D4", title: "现状评估报告", stage: "分析", source: "格式骨架 + 产品基线章节 5 节 + 行业包监管段", review: "签", layer: "公司格式骨架 + 产品基线 + 行业包" }],
  },
  samples: [{ key: "R1", title: "示例报告 · BANK-A（虚拟）" }],
});
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: { myTasks: async () => ({ tasks: [] }), kbProduct: async (code) => { asked.push(code); return DATA(); }, kbPanorama: async () => ({ options: { products: [{ code: "SOC", name: "SOC 运营体系设计" }, { code: "IRE", name: "IRE 事件响应" }] } }) },
}));
const { default: KbPanorama } = await import("./KbPanorama.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; admin = false; observeRows = []; asked.length = 0; });
const render = async (url = "/kb/panorama?view=product&product=SOC&page=product") => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[url]}><KbPanorama /></MemoryRouter>); });
};
const tab = async (label) => {
  const b = [...el.querySelectorAll("[role=tab]")].find((x) => x.textContent === label);
  await act(async () => { b.click(); });
};

test("AC-kprod-01：顾问：页头三指标、无基线候选；六个页签每行带层；黄金样例单列；无占位按钮", async () => {
  await render();
  expect(asked).toEqual(["SOC"]);
  const kpi = el.querySelector("[aria-label='产品指标']").textContent;
  expect(kpi).toContain("76%");
  expect(kpi).toContain("19 / 25");
  expect(kpi).toContain("v0");
  expect(kpi).toContain("模板包 v1");
  expect(kpi).toContain("在用项目");
  expect(kpi).toContain("BANK-A");   // #2453 只列本人是成员的在用项目代号（后端过滤）
  await tab("分工");   // #2453 v10：控制项 · 默认主责 · 默认印证 · 适合方式 + 页尾说明
  let ths = [...el.querySelectorAll("section[aria-label='页签'] th")].map((x) => x.textContent);
  expect(ths.slice(0, 4)).toEqual(["控制项", "默认主责", "默认印证", "适合方式"]);
  expect(el.textContent).toContain("管理层");
  expect(el.textContent).toContain("问 · 料");
  expect(el.textContent).toContain("安全负责人 · 推算");   // #2445 本体没写主责的标“推算”，本体写了的不标
  expect(el.textContent).toContain("值班分析员");
  expect(el.textContent).not.toContain("值班分析员 · 推算");
  expect(el.textContent).toContain("项目立项后成为信息源地图");
  await tab("范围");
  expect(el.textContent).not.toContain("待审基线候选");
  expect([...el.querySelectorAll("[role=tab]")].map((x) => x.textContent)).toEqual(["范围", "分工", "问卷", "观察", "资料", "交付件结构"]);
  for (const l of ["产品基线", "行业包 · 银行", "公司格式骨架"]) expect(el.textContent).toContain(l);
  await tab("问卷");
  expect(el.textContent).toContain("题库 2 题");
  expect(el.textContent).toContain("空槽");
  expect(el.textContent).toContain("待审候选 · 2 张");   // #2442 v10 第三态
  await tab("观察");
  expect(el.textContent).toContain("还没有现场观察题");
  await tab("交付件结构");
  expect(el.textContent).toContain("公司格式骨架 + 产品基线 + 行业包");
  ths = [...el.querySelectorAll("section[aria-label='页签'] th")].map((x) => x.textContent);   // #2442 章节来源逐行写，替换阶段列
  expect(ths).toContain("章节来源");
  expect(ths).not.toContain("阶段");
  expect(el.textContent).toContain("格式骨架 + 产品基线章节 5 节 + 行业包监管段");
  expect(el.querySelector("[aria-label='黄金样例']").textContent).toContain("示例报告 · BANK-A（虚拟）");
  // 页内按钮只有页签和产品切换项（2036 A-30-4）：没有后端落点的按钮不放（2.11）
  expect([...el.querySelectorAll("button")].every((b) => b.getAttribute("role") === "tab" || b.closest(".u-seg"))).toBe(true);
  expect([...el.querySelectorAll(".u-seg button")].map((b) => b.textContent)).toEqual(["SOC 运营体系设计", "IRE 事件响应"]);
  for (const w of FORBIDDEN_WORDS) expect(el.textContent).not.toContain(w);
});

test("AC-kprod-07：知识管理员：待审基线候选 N 链到 版本与审批", async () => {
  admin = true;
  await render();
  expect(el.textContent).toContain("待审基线候选 3");
  const a = [...el.querySelectorAll("a")].find((x) => x.textContent === "→ 去版本与审批");
  expect(a.getAttribute("href")).toBe("/settings/rules?tab=ver");
});

test("2617 v10.2 kprod 版面：不设视角行；页头“产品基线”；状态条；进展汇总 三层继承 | 黄金样例（c-2-1）；工作区 页签通栏", async () => {
  await render();
  expect(el.querySelector("[aria-label='产品视角']")).toBeNull();   // 负责人 01-02：kprod 不设“视角”行
  expect(el.textContent).not.toContain("视角：");
  expect(el.textContent).toContain("知识中心 · 产品基线");
  expect(el.querySelector("[aria-label='状态条']").textContent).toContain("SOC 基线 v0 · 待专家复核（后补清单，不挡使用）");
  const pair = el.querySelector(".ch-pair.c-2-1");
  expect([...pair.children].map((x) => x.getAttribute("aria-label"))).toEqual(["三层继承", "黄金样例"]);
  const tabs = el.querySelector("section[aria-label='页签']");
  expect(pair.contains(tabs)).toBe(false);
  const caps = [...el.querySelectorAll(".cap")].map((x) => x.textContent);
  expect(caps.indexOf("进展汇总 · 只读")).toBeGreaterThanOrEqual(0);
  expect(caps.indexOf("工作区")).toBeGreaterThan(caps.indexOf("进展汇总 · 只读"));
  // 页签在工作区小标题之后、指标在进展汇总之后
  const work = [...el.querySelectorAll(".cap")].find((x) => x.textContent === "工作区");
  expect(work.compareDocumentPosition(tabs) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(work.compareDocumentPosition(pair) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
});

test("2441 观察、资料页签列对齐 v10：观察项与两行提示（缺则提示待补）、资料对应检查点（缺则待配置）", async () => {
  observeRows = [
    { qid: "SOC-OPS-011", control: "SOC.OPS.01", item: "值班现场", tips: ["看排班表与在岗人数", "常见坑：夜班一人兼多岗"], tips_missing: false, layer: "产品基线" },
    { qid: "SOC-OPS-012", control: "SOC.OPS.02", item: "工单抽样", tips: [], tips_missing: true, layer: "产品基线" }];
  await render();
  await tab("观察");
  const heads = () => [...el.querySelector("section[aria-label='页签'] thead").querySelectorAll("th")].map((x) => x.textContent);
  expect(heads()).toEqual(["编号", "观察项", "两行提示", "层"]);
  expect(el.textContent).toContain("值班现场");
  expect(el.textContent).toContain("常见坑：夜班一人兼多岗");
  expect(el.textContent).toContain("提示待补");
  await tab("资料");
  expect(heads()).toEqual(["资料", "对应检查点", "层"]);
  expect(el.textContent).toContain("SOC.ORG.01");
  expect(el.textContent).toContain("待配置");
  expect(el.textContent).not.toContain("提供方");
});

test("2430 v10 kprod 问卷页签：槽位 · 检查点 · 闭合选项（按级编号）· 状态；空槽无选项写“—”", async () => {
  await render();
  await tab("问卷");
  const t = el.querySelector("table[aria-label='问卷']");
  expect([...t.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["槽位", "检查点", "闭合选项（1～5 级 · 由评分标准生成）", "状态", "层"]);
  const rows = [...t.querySelectorAll("tbody tr")].map((r) => [...r.querySelectorAll("td")].map((c) => c.textContent));
  expect(rows[0][2]).toBe("1 未建立 / 2 临时做法 / 3 有制度并执行");
  expect(rows[1][2]).toBe("—");
});
