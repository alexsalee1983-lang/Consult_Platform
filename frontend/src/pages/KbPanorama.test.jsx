// 六期 A141 知识全景页：12 域 × 四层 + 行业参考、行业参考列提示、未挂载数按角色、下钻到条目标题、反查；接口打桩，只用虚拟数据
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { FORBIDDEN_WORDS } from "../kbPanorama.js";

let roles = ["consultant"];
const calls = [];
const healthQ = [];
const batchCalls = [];
let panoGate = null;   // #1821：两阶段渲染——测试里拦住全景接口，看待你处理是否先出
const LAYERS = ["依据", "方法", "实践", "样例", "行业参考"];
const dom = (key, name, n) => ({ key, name, controls: 3, checkpoints: 9, in_view: null, new_30d: n,
  cells: { 依据: n * 4, 方法: n, 实践: 0, 样例: 0, 行业参考: 1 } });
const PANO = (withUnmounted) => ({
  view: "ontology", product: null, as_of: null, layers: LAYERS,
  domains: [dom("GOV", "治理与战略", 2), dom("MON", "安全监测与运营", 5)],
  totals: { items: 30, controls: 6, checkpoints: 18, mounted_rate: 87, new_30d: 7,
    levels: { S1: 60, S2: 20, S3: 10, 公司实践: 5, S4: 5 }, ...(withUnmounted ? { unmounted: 4 } : {}) },
  coverage: [{ key: "MLPS", label: "等保 2.0", rate: 92, controls: 5, clauses: 40 }, { key: "ISO", label: "ISO 27001", rate: 78, controls: 4, clauses: 20 }],
  types: [{ label: "依据原文", n: 20 }, { label: "行业参考要点", n: 2 }],
  growth: [{ date: "2026-09-08", n: 10 }, { date: "2026-12-07", n: 30 }],
  reuse: { top: [{ doc_id: "KB-000009", title: "虚拟告警分级模板", citations: 37, last_cited: "2026-12-07" }], zero: 3,
    cited_30d: 1284, reuse_rate: 63, top10_share: 48 },
  options: { products: [{ code: "SOC", name: "SOC 评估" }], industries: ["银行"], regions: { CN: "中国大陆" } },
});
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    kbPanorama: async (q) => { calls.push(q); if (panoGate) await panoGate; return PANO(roles.some((r) => r !== "consultant")); },
    kbPanoramaDomain: async () => ({ key: "MON", name: "安全监测与运营", items: 25, checkpoints: 9, products: ["SOC"],
      controls: [{ id: "SOC.MET.05", name: "告警分级与研判", products: ["SOC", "IRE"], checkpoints: 3, citations: 12,
        clauses: { MLPS: ["8.1.5.4"], ISO: ["A.8.16"], CSF: [] }, cells: { 依据: 3, 方法: 2, 实践: 1, 样例: 0, 行业参考: 0 }, state: "勉强" }] }),
    kbPanoramaControl: async () => ({ id: "SOC.MET.05", name: "告警分级与研判", domain: "MON", total: 1,
      checkpoints: [{ id: "SOC.MET.05.a", objective: "分级标准已书面化" }],
      items: [{ doc_id: "KB-000001", title: "虚拟告警分级锚定", layer: "方法", level: "公司实践", version: 3, review_date: "2027-06-01", citations: 4 }] }),
    kbItem: async (doc) => ({ doc_id: doc, title: "虚拟告警分级锚定", layer: "L3", domain: "OPS", product: "SOC", products: ["SOC"], doc_type: "MTD",
      stage: "通用", control_ids: ["SOC.MET.05"], retired: false, current: { id: 41, version: 3, review_date: "2027-06-01" } }),
    kbVersion: async () => ({ id: 41, title: "虚拟告警分级锚定", summary: "告警按影响分四级。", body: "## 分级 虚拟正文。", ref_document: "虚拟标准" }),
    kbHealthOverview: async (q) => { healthQ.push(q); return { cells: [{ product: "SOC", domains: { MON: { writable: 4, weak: 2, blocked: 1, undefined: 3 } } }] }; },
    kbItemsBatch: async (ids, action, extra) => { batchCalls.push({ ids, action, ...extra }); return { done: ids, skipped: [] }; },
    kbGapAssignees: async () => ({ people: [{ username: "vx_exp", name: "虚拟专家", roles: ["知识专家"] }] }),
    kbItemRelations: async () => ({ doc_id: "KB-000001", relations: [], hidden: 0 }),
    kbGapBoard: async () => ({ rows: [
      { id: 7, need: "条目", layer: "样例", what: ["SOC.MET.05.a"], cell: "SOC:MON", fix: "投料", who: "vx_exp", need_by: "2027-01-20" },
      { id: 8, need: "条目", layer: "实践", what: [], cell: "SOC:GOV", fix: "萃取题", who: "", need_by: null }] }),
    kbPanoramaFind: async () => ({ hits: [{ kind: "clause", control: "SOC.MET.05", name: "告警分级与研判", domain: "MON", label: "GB/T 22239 8.1.5.4" }] }),
  },
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ status: "ok", user: { username: "u1", roles } }) }));
const { default: KbPanorama } = await import("./KbPanorama.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; roles = ["consultant"]; calls.length = 0; });
const render = async (url = "/kb/panorama") => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[url]}><KbPanorama /></MemoryRouter>); });
};
const clickText = async (sel, text) => {
  const b = [...el.querySelectorAll(sel)].find((x) => x.textContent.includes(text));
  await act(async () => { b.click(); });
};

test("AC-kpano-01 / AC-kpano-08：顾问：12 域 × 四层 + 行业参考矩阵、行业参考列提示、无未挂载数、每格“→ 看缺口”到健康总览、无 v4 禁用词与测评认证结论字样", async () => {
  await render();
  const heads = [...el.querySelectorAll("table[aria-label='知识全景矩阵'] thead th")].map((t) => t.textContent);
  for (const l of LAYERS) expect(heads.some((h) => h.includes(l))).toBe(true);
  expect(el.textContent).toContain("只提示，不作依据");
  expect(el.textContent).toContain("治理与战略");
  expect(el.textContent).not.toContain("未挂");
  expect(el.textContent).not.toMatch(/近期可写率|商机|⛔|够写|有短板|把握不大|够不够/);
  expect([...el.querySelectorAll("table[aria-label='知识全景矩阵'] tbody td a")].filter((x) => x.textContent === "→ 看缺口").length).toBe(10);   // K3：2 域 × 5 列（四层 + 行业参考，O7），每格一个
  expect([...el.querySelectorAll("a")].find((x) => x.textContent.includes("看缺口")).getAttribute("href")).toBe("/kb/health");   // 顾问看不到缺口页
  expect(el.textContent).toContain("等保 2.0");
  expect(el.textContent).toContain("现状");
  expect(el.textContent).toContain("对照某日");
  expect(el.textContent).not.toContain("基线");
  for (const w of FORBIDDEN_WORDS) expect(el.textContent).not.toContain(w);
  expect(calls[0]).toBe("view=ontology");
});

test("AC-kpano-08：负责人：看到未挂载数与“→ 看缺口”跳缺口与补齐（工作项1150 D22）", async () => {
  roles = ["project_lead"];
  await render();
  expect(el.textContent).toContain("未挂 4");
  const pool = [...el.querySelectorAll("a")].find((x) => x.textContent.includes("未挂 4"));
  expect(pool.getAttribute("href")).toBe("/kb/gaps?kind=pool");   // K3：未挂可点，到待挂载池
  const a = [...el.querySelectorAll("a")].find((x) => x.textContent.includes("看缺口"));
  expect(a.getAttribute("href")).toBe("/kb/gaps");
});

test("AC-kpano-06：下钻：点域行就地展开控制项（issue 2073 手风琴），点控制项见检查点与条目标题（不含正文）", async () => {
  await render();
  await clickText("tbody tr", "安全监测与运营");
  expect(el.textContent).toContain("SOC.MET.05");
  expect(el.textContent).toContain("8.1.5.4");
  await clickText("tbody a", "告警分级与研判");
  expect(el.textContent).toContain("分级标准已书面化");
  expect(el.textContent).toContain("KB-000001");
  expect(el.textContent).toContain("虚拟告警分级锚定");
  expect(el.textContent).not.toContain("虚拟正文");
});

test("AC-v102-03 AC-kpano-06：工作项 1432 N-06：域、控制项、条目都是真链接；条目一跳进详情，可问顾问", async () => {
  await render();
  const dom = [...el.querySelectorAll("table[aria-label='知识全景矩阵'] tbody a")].find((a) => a.textContent === "安全监测与运营");
  expect(dom.getAttribute("href")).toBe("/kb/panorama?domain=MON");
  await act(async () => { dom.click(); });
  const ctl = [...el.querySelectorAll("tbody a")].find((a) => a.textContent === "告警分级与研判");
  expect(ctl.getAttribute("href")).toBe("/kb/panorama?domain=MON&control=SOC.MET.05");
  await act(async () => { ctl.click(); });
  const item = [...el.querySelectorAll("tbody a")].find((a) => a.textContent === "KB-000001");
  expect(item.getAttribute("href")).toBe("/kb/panorama?domain=MON&control=SOC.MET.05&item=KB-000001");
  await act(async () => { item.click(); });
  const box = el.querySelector("[aria-label='条目详情']");
  expect(box.textContent).toContain("虚拟正文");
  expect(box.textContent).toContain("告警按影响分四级");
  expect(el.querySelector("[aria-label='下钻路径']").textContent).toContain("条目");
  const got = [];
  const f = (e) => got.push(e.detail.ask);
  window.addEventListener("advisor:open", f);
  await clickText("button", "问顾问这一条");
  window.removeEventListener("advisor:open", f);
  expect(got).toEqual(["KB-000001 虚拟告警分级锚定："]);
});

test("工作项 1432 从全局搜索直达条目详情（?item=）", async () => {
  await render("/kb/panorama?item=KB-000001");
  expect(el.querySelector("[aria-label='条目详情']").textContent).toContain("KB-000001");
});

test("AC-kpano-07：对照某日：切换后请求带 as_of；反查按条款号找到控制项", async () => {
  await render();
  await clickText(".u-seg button", "对照某日");
  const input = el.querySelector("input[type=date]");
  await act(async () => {
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    set.call(input, "2026-11-01");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(calls.at(-1)).toContain("as_of=2026-11-01");
  const q = el.querySelector("input[type=search]");
  await act(async () => {
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    set.call(q, "8.1.5.4");
    q.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { q.form.requestSubmit(); });
  expect(el.textContent).toContain("GB/T 22239 8.1.5.4");
});

test("K3：右栏“引用 · 复用”表——条目、引用次数、最后引用日，另计零引用", async () => {
  await render();
  const r = el.querySelector("[aria-label='引用 · 复用']");
  expect([...r.querySelectorAll("tbody td")].map((x) => x.textContent)).toEqual(["虚拟告警分级模板", "37", "12-07"]);
  expect(r.textContent).toContain("零引用 3 条");
});

test("AC-kpano-07：A187：视图、产品、行业、对照日期从地址还原（刷新/复制链接同一状态），切页签与下钻保留筛选", async () => {
  await render("/kb/panorama?view=product&product=SOC&industry=银行&mode=asof&as_of=2026-12-01");
  expect(calls.at(-1)).toBe("view=product&product=SOC&industry=%E9%93%B6%E8%A1%8C&as_of=2026-12-01");
  expect(el.querySelector("input[aria-label='对照日期']").value).toBe("2026-12-01");
  expect(el.querySelector("select[aria-label='行业']").value).toBe("银行");
  await clickText(".u-seg[aria-label='视图'] button", "统一本体");   // #2562：视图改“统一本体 | 按产品”分段
  expect(calls.at(-1)).toBe("view=ontology&industry=%E9%93%B6%E8%A1%8C&as_of=2026-12-01");
  await clickText(".u-seg button", "现状");
  expect(calls.at(-1)).toBe("view=ontology&industry=%E9%93%B6%E8%A1%8C");
});

test("AC-kpano-12：issue 2617 域详情控制项状态环按本域控制项计数（负责人 01-02 按演示 v10.2），各层条数取本域控制项合计", async () => {
  const before = healthQ.length;
  await render("/kb/panorama?domain=MON&industry=银行");
  const ring = el.querySelector("[aria-label='本域控制项状态']");
  expect(ring.querySelector("svg text").textContent).toBe("0/1");
  expect(ring.textContent).toContain("勉强 1");
  expect(healthQ.length).toBe(before);   // 不再取健康总览章节合计
  const bars = el.querySelector("[aria-label='本域各层条数']");
  expect(bars.textContent).toContain("依据");
  expect(bars.textContent).toContain("3 条");
  expect(bars.textContent).toContain("实践");
});

// 六期 #1704（演示 v10 KC.list 批量条 batch()）：知识管理员在条目列表勾选后批量确认 / 退回 / 归档 / 转派；退回必填理由
test("AC-kpano-11：工作项 1704：知识管理员条目列表批量条——确认、退回（必填理由）、归档、转派；顾问看不到勾选框", async () => {
  await render("/kb/panorama?domain=MON&control=SOC.MET.05");
  expect(el.querySelector("input[aria-label='选择条目 KB-000001']")).toBeNull();
  act(() => root.unmount()); el.remove();
  roles = ["knowledge_admin"];
  batchCalls.length = 0;
  await render("/kb/panorama?domain=MON&control=SOC.MET.05");
  await act(async () => { el.querySelector("input[aria-label='选择条目 KB-000001']").click(); });
  const bar = el.querySelector("[aria-label='批量操作']");
  expect(bar.textContent).toContain("已选 1 项");
  for (const b of ["确认", "退回", "归档", "转派"]) expect([...bar.querySelectorAll("button")].some((x) => x.textContent === b)).toBe(true);
  await clickText("[aria-label='批量操作'] button", "确认");
  expect(batchCalls.at(-1)).toEqual({ ids: ["KB-000001"], action: "confirm" });
  expect(el.querySelector("[aria-label='批量操作'] [role='status']").textContent).toContain("批量确认：成功 1 · 失败 0");
  await act(async () => { el.querySelector("input[aria-label='选择条目 KB-000001']").click(); });
  await clickText("[aria-label='批量操作'] button", "退回");
  const go = [...el.querySelectorAll("[aria-label='批量退回'] button")].find((x) => x.textContent === "退回");
  expect(go.disabled).toBe(true);                                   // 没写理由不能退回
  const inp = el.querySelector("[aria-label='批量退回'] input[aria-label='一句理由']");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(inp, "依据条款对不上");
    inp.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { go.click(); });
  expect(batchCalls.at(-1)).toEqual({ ids: ["KB-000001"], action: "return", reason: "依据条款对不上" });
  await act(async () => { el.querySelector("input[aria-label='选择条目 KB-000001']").click(); });
  await clickText("[aria-label='批量操作'] button", "转派");
  await act(async () => {});
  await act(async () => { [...el.querySelectorAll("[aria-label='批量转派'] button")].find((x) => x.textContent === "转派").click(); });
  expect(batchCalls.at(-1)).toEqual({ ids: ["KB-000001"], action: "reassign", to: "vx_exp", reason: "" });
  await act(async () => { el.querySelector("input[aria-label='选择条目 KB-000001']").click(); });
  await clickText("[aria-label='批量操作'] button", "归档");
  expect(batchCalls.at(-1)).toEqual({ ids: ["KB-000001"], action: "archive" });
});

test("AC-kpano-02：issue 1821 两阶段：全景数据未到时标题与“待你处理”先出、图表处写加载中，数据到后矩阵出现（总成 6.0 第 7 条）", async () => {
  let open;
  panoGate = new Promise((r) => { open = r; });
  try {
    await render();
    expect(el.querySelector("h1, h2")?.textContent || el.textContent).toContain("知识全景");
    expect(el.querySelector("section[aria-label='待你处理']")).not.toBeNull();
    expect(el.querySelector("table[aria-label='知识全景矩阵']")).toBeNull();
    await act(async () => { open(); await panoGate; });
    expect(el.querySelector("table[aria-label='知识全景矩阵']")).not.toBeNull();
    expect(el.querySelector("section[aria-label='待你处理']")).not.toBeNull();
  } finally { panoGate = null; }
});

test("issue 2004（60-v10 kpano）：热力图下写结论句（最厚 / 偏薄层、样例层为 0 的域），右栏有“行业参考”面板", async () => {
  await render();
  const c = el.querySelector("[data-testid='pano-conclusion']").textContent;
  expect(c).toContain("依据层最厚（28 条）");
  expect(c).toContain("偏薄");
  expect(c).toContain("治理与战略、安全监测与运营样例层为 0");
  const ref = el.querySelector("section[aria-label='行业参考']");
  expect(ref.textContent).toContain("2 条");
  expect(ref.textContent).toContain("只作写法参照，不计可写");
});

test("issue 2004（60-v10 kdom）：域详情出关键数、各层结论句与本域缺口表（与缺口与补齐同源）；顾问不出缺口", async () => {
  roles = ["project_lead"];
  await render("/kb/panorama?domain=MON");
  const k = el.querySelector("[aria-label='本域关键数']").textContent;
  expect(k).toContain("25");
  expect(k).toContain("共 1 · 勉强 1 · 不能写 0");
  expect(k).toContain("未补缺口");
  expect(el.querySelector(".u-chip.c-c").textContent).toBe("1 控制项 · 9 检查点");   // #2617 页头签
  expect(el.querySelector("nav[aria-label='下钻路径']")).toBeNull();            // 域详情改页头“← 回知识全景”
  expect([...el.querySelectorAll("a")].some((a) => a.textContent === "← 回知识全景")).toBe(true);
  expect(el.querySelector("[aria-label='视图']")).toBeNull();                   // 不出视图 / 对照 / 行业 / 地区一排
  expect(el.querySelector("select[aria-label='行业']")).toBeNull();
  expect(el.querySelector("input[aria-label='反查']")).not.toBeNull();          // B-31-1 反查保留
  expect(el.querySelector("[aria-label='引用 · 复用']")).toBeNull();            // 域详情不出右栏
  expect([...el.querySelectorAll(".cap")].map((x) => x.textContent)).toEqual(expect.arrayContaining(["进展汇总 · 只读", "工作区"]));
  expect(el.querySelector("[data-testid='dom-conclusion']").textContent).toContain("依据层最厚（3 条）");
  const g = el.querySelector("section[aria-label='本域缺口']");
  expect(g.textContent).toContain("SOC.MET.05.a");
  expect(g.textContent).not.toContain("萃取题");   // 别的域的缺口不进来
  expect(g.querySelector("a").getAttribute("href")).toBe("/kb/gaps?cell=SOC%3AMON");
  act(() => root.unmount()); el.remove(); root = undefined;
  roles = ["consultant"];
  await render("/kb/panorama?domain=MON");
  expect(el.querySelector("[aria-label='本域关键数']").textContent).not.toContain("未补缺口");
  expect(el.querySelector("section[aria-label='本域缺口']")).toBeNull();
});

test("issue 2073（issue 2010 拍板）：热力图一次只展开一个领域（手风琴），展开处有“进入该域”；再点收起", async () => {
  await render();
  const open = () => [...el.querySelectorAll("[aria-label$='展开']")].map((x) => x.getAttribute("aria-label"));
  expect(open()).toEqual([]);
  await clickText("tbody tr", "治理与战略");
  expect(open()).toEqual(["治理与战略 展开"]);
  await clickText("tbody tr", "安全监测与运营");
  expect(open()).toEqual(["安全监测与运营 展开"]);
  const rows = [...el.querySelectorAll("table[aria-label='知识全景矩阵'] tbody tr[aria-expanded]")];
  expect(rows.map((r) => r.getAttribute("aria-expanded"))).toEqual(["false", "true"]);
  const x = el.querySelector("[aria-label='安全监测与运营 展开']");
  expect([...x.querySelectorAll("a")].find((a) => a.textContent.includes("进入该域")).getAttribute("href")).toBe("/kb/panorama?domain=MON");
  await clickText("tbody tr", "安全监测与运营");
  expect(open()).toEqual([]);
  expect(el.querySelector("table[aria-label='知识全景矩阵']")).not.toBeNull();   // 展开不离开全景
});

test("issue 2073（issue 2010 拍板，严格按 v10）：右栏不再有“按类型构成”“90 天增长”；条目详情的条目关系保留（总成 6.1 / AC-kpano-09）", async () => {
  await render();
  expect(el.querySelector("[aria-label='按类型构成']")).toBeNull();
  expect(el.querySelector("[aria-label='90 天增长']")).toBeNull();
  expect(el.textContent).not.toMatch(/按类型构成|90 天增长|条目累计/);
  expect(el.querySelector("[aria-label='标准映射覆盖']")).not.toBeNull();
  await render("/kb/panorama?domain=MON&control=SOC.MET.05&item=KB-000001");
  expect(el.querySelector("[aria-label='条目关系']")).not.toBeNull();
});

test("issue 2005：引用与复用三数（有效引用 / 复用率 / 集中度），域详情控制项状态列取后端 state", async () => {
  await render();
  const kv = el.querySelector("[aria-label='引用三数']").textContent;
  expect(kv).toContain("有效引用1,284 次 / 30 天");
  expect(kv).toContain("复用率63%");
  expect(kv).toContain("前 10% 条目占 48% 引用");
  act(() => root.unmount()); el.remove();
  await render("/kb/panorama?domain=MON");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const row = [...el.querySelectorAll("tr")].find((t) => t.textContent.includes("SOC.MET.05"));
  expect(row.querySelector(".u-chip").textContent).toBe("勉强");
  expect(el.textContent).not.toContain("待后端补字段");
});

test("issue 2370（总成 6.0 第 1 条）：领域页“待你处理”追加本域缺口，最多列 5 条、多了写还有 N 张、点开带 ?gap=；无缺口不出区块；顾问看不到", async () => {
  const { api } = await import("../api.js");
  const orig = api.kbGapBoard;
  const pend = () => el.querySelector("section.kb-pending [data-testid='pending-dgaps']");
  try {
    roles = ["project_lead"];
    api.kbGapBoard = async () => ({ rows: [
      ...Array.from({ length: 7 }, (_, i) => ({ id: 20 + i, need: "条目", layer: "样例", what: [], cell: "SOC:MON", fix: "投料" })),
      { id: 8, need: "条目", layer: "实践", what: [], cell: "SOC:GOV", fix: "萃取题" }] });
    await render("/kb/panorama?domain=MON");
    const b = pend();
    expect(b.textContent).toContain("本域缺口 7");
    const links = [...b.querySelectorAll("li a")];
    expect(links).toHaveLength(5);
    expect(links[0].getAttribute("href")).toBe("/kb/gaps?gap=20&scope=all");
    expect(b.textContent).toContain("还有 2 张");
    expect(b.textContent).not.toContain("G-008");   // 别的域不进来
    act(() => root.unmount()); el.remove(); root = undefined;
    api.kbGapBoard = async () => ({ rows: [{ id: 8, need: "条目", layer: "实践", what: [], cell: "SOC:GOV" }] });
    await render("/kb/panorama?domain=MON");
    expect(pend()).toBeNull();
    act(() => root.unmount()); el.remove(); root = undefined;
    api.kbGapBoard = orig;
    roles = ["consultant"];
    await render("/kb/panorama?domain=MON");
    expect(pend()).toBeNull();
    act(() => root.unmount()); el.remove(); root = undefined;
    roles = ["project_lead"];
    await render("/kb/panorama");   // 全景首页不出本域缺口
    expect(pend()).toBeNull();
  } finally { api.kbGapBoard = orig; }
});
