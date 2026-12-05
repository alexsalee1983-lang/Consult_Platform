// 五期 A52 知识中心页面重组：侧栏只留人要用的页面，知识健康按角色给明细，运行与审计按角色列卡片。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["consultant"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles } }),
}));

const { default: KbHealth } = await import("./KbHealth.jsx");
const { systemPagesFor } = await import("./SystemHub.jsx");
const { default: Sidebar } = await import("../components/Sidebar.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["consultant"]; });

const STATS = { published: 3, in_review: 0, drafts: 0, review_due: 0, review_due_30d: 0, zero_hit_searches_30d: 0,
  searches_30d: 0, published_30d: 0, retired: 0, by_source: {}, coverage: {}, matrix: [], gaps: [], stages: ["通用"] };
const META = { industries: ["银行"], stages: ["通用"], doc_types: {}, products: {} };
const texts = (c, sel) => [...c.querySelectorAll(sel)].map((x) => x.textContent);

const READY = { readiness: 0.25, errors: [], grids: null,
  experts: { alerts: [], by_type: [], edit_min_reviews: 20, edit_low_rate: 0.05 },
  evalsets: [{ file: "soc.yaml", product: "SOC", readiness: 0.25, basis_readiness: null, chapters: [
    { id: "SOC-D5-01", title: "组织与人员", ready: 1, readiness: 0.2, slots: [
      { key: "k-ok", state: "ready", wait: "", reason: "" },
      { key: "k-law", state: "missing", wait: "auto", reason: "" },
      { key: "k-cand", state: "candidate", wait: "expert", reason: "" },
      { key: "k-gld", state: "missing", wait: "draft", reason: "" },
      { key: "k-none", state: "missing", wait: "project", reason: "unavailable" }] }] }] };

test("五期 A64 知识健康以就绪度为主视图：缺格标出自动获取中 / 等专家 / 等成稿 / 等项目沉淀", async () => {
  Object.assign(stub, { kbReadiness: () => Promise.resolve(READY), kbMeta: () => Promise.resolve(META) });
  const c = await render(<KbHealth />, "/kb/health");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(c.querySelector('[role=tab][aria-selected="true"]').textContent).toBe("就绪度");
  const cells = texts(c, '[aria-label="缺格"]');
  expect(cells).toEqual(["k-law · 自动获取中", "k-cand · 等专家", "k-gld · 等成稿", "k-none · 等项目沉淀"]);
  const sum = c.querySelector('[aria-label="缺格状态"]').textContent;
  expect(sum).toContain("自动获取中 1");
  expect(sum).toContain("等项目沉淀 1");
});

test("顾问看知识健康：只有就绪度与覆盖两页，不拉待复审，不显示贡献统计", async () => {
  const due = vi.fn(() => Promise.resolve([]));
  Object.assign(stub, { kbStats: () => Promise.resolve(STATS), kbMeta: () => Promise.resolve(META), kbDue: due });
  const c = await render(<KbHealth />, "/kb/health?tab=cover");
  expect(texts(c, "[role=tab]")).toEqual(["就绪度", "覆盖与缺口"]);
  expect(due).not.toHaveBeenCalled();
  expect(c.textContent).not.toContain("贡献统计");
});

test("知识专家看知识健康：多一页使用与反馈", async () => {
  roles = ["knowledge_expert"];
  Object.assign(stub, { kbStats: () => Promise.resolve(STATS), kbMeta: () => Promise.resolve(META), kbDue: () => Promise.resolve([]) });
  const c = await render(<KbHealth />, "/kb/health?tab=cover");
  expect(texts(c, "[role=tab]")).toEqual(["就绪度", "覆盖与缺口", "使用与反馈"]);
  expect(c.textContent).toContain("贡献统计");
});

test("运行与审计按角色列页面", () => {
  const labels = (r) => systemPagesFor({ roles: r }).map((p) => p.label);
  expect(labels(["consultant"])).toEqual([]);
  expect(labels(["consultant", "project_lead"])).toEqual(["质量事件", "指标看板", "报告疑似投毒"]);   // A92 负责人审批投毒处置
  expect(labels(["security_auditor"])).toEqual(["审计日志"]);
  expect(labels(["knowledge_admin"])).toEqual(["入库批次", "报告疑似投毒", "来源与采集"]);   // #696 投毒上报入口
  expect(labels(["knowledge_expert"])).toEqual(["报告疑似投毒", "来源与采集"]);
});

test("A95 侧栏按总成 2.1 角色表：知识中心只留健康总览、投料箱；审批队列、专家工作台不再单列", async () => {
  const links = async (r) => {
    roles = r;
    const c = await render(<Sidebar />);
    const out = [...c.querySelectorAll("nav a")].map((a) => [a.textContent, a.getAttribute("href")]);
    act(() => root.unmount()); el.remove();
    el = document.body.appendChild(document.createElement("div")); root = createRoot(el);
    return out;
  };
  const has = (ls, label, href) => ls.some(([t, h]) => t.includes(label) && h === href);
  const gone = (ls) => !ls.some(([t, h]) => /审批队列|专家工作台|知识地图|就绪度看板|规划与规则|知识检索/.test(t) || h === "/kb/review" || h === "/kb/bench");
  // 顾问：我的任务、我的项目、投料箱；不见健康总览、运行与审计
  let ls = await links(["consultant"]);
  expect(gone(ls)).toBe(true);
  expect(has(ls, "我的任务", "/my-tasks") && has(ls, "我的项目", "/projects") && has(ls, "投料箱", "/kb/intake")).toBe(true);
  expect(has(ls, "健康总览", "/kb/health") || ls.some(([t]) => t.includes("运行与审计"))).toBe(false);
  // 项目负责人：多项目总览、资料删除、健康总览、运行与审计
  ls = await links(["consultant", "project_lead"]);
  expect(gone(ls)).toBe(true);
  expect(has(ls, "项目总览", "/portfolio") && has(ls, "健康总览", "/kb/health")).toBe(true);
  expect(ls.some(([t]) => t.includes("运行与审计"))).toBe(true);
  // 知识专家：只有我的任务、投料箱（无项目交付、无健康总览）
  ls = await links(["knowledge_expert"]);
  expect(gone(ls)).toBe(true);
  expect(has(ls, "投料箱", "/kb/intake")).toBe(true);
  expect(has(ls, "我的项目", "/projects") || has(ls, "健康总览", "/kb/health")).toBe(false);
  // 知识管理员：健康总览、投料箱；无项目交付
  ls = await links(["knowledge_admin"]);
  expect(gone(ls)).toBe(true);
  expect(has(ls, "健康总览", "/kb/health") && has(ls, "投料箱", "/kb/intake")).toBe(true);
  expect(has(ls, "我的项目", "/projects")).toBe(false);
});

const LAYERED = { ...READY, products: [
  { product: "SOC", chapters: 1, red: 1, layers: { public: 0.94, method: 0.76, practice: 0.31 } },
  { product: "NSG", chapters: 2, red: 0, layers: { public: 0.9, method: 0.49, practice: null } }],
  evalsets: [{ ...READY.evalsets[0], chapters: [{ ...READY.evalsets[0].chapters[0], weighted: 0.1, red: true,
    slots: READY.evalsets[0].chapters[0].slots.map((s, i) => ({ ...s, required: i < 2 })) }] }] };

test("五期 A64② 总体 · 能不能接项目：产品 × 外部公共 / 公司方法 / 公司实践，必填空的章标红", async () => {
  Object.assign(stub, { kbReadiness: () => Promise.resolve(LAYERED), kbMeta: () => Promise.resolve(META) });
  const c = await render(<KbHealth />, "/kb/health");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const ov = c.querySelector('[aria-label="总体就绪度"]');
  expect(texts(ov, "thead th")).toEqual(["产品", "外部公共", "公司方法", "公司实践", "必填缺格的章"]);
  const rows = [...ov.querySelectorAll("tbody tr")].map((r) => texts(r, "td"));
  expect(rows[0]).toEqual(["SOC", "94%", "76%", "31%", "1 章"]);
  expect(rows[1]).toEqual(["NSG", "90%", "49%", "暂无", "无"]);
  expect(c.querySelector('[aria-label="必填缺格"]').textContent).toContain("必填空");
  expect(c.textContent).toContain("加权 10%");
  expect(texts(c, '[aria-label="缺格"]')[0]).toBe("k-law · 自动获取中 · 必填");
});

// 六期 A64：就绪度主视图顶部是各产品近期可写率 + 产品 × 统一控制域热力格（GET /api/kb/health-dims）
const DIMS = { rules_version: "r1", recent_days: 90, recall_sample: 5, ontology_version: "v0",
  thresholds: { enough: { green: 85, orange: 65 }, fresh: { green: 95, orange: 85 }, reliable: { green: 75, orange: 55 } },
  domains: [{ key: "GOV", name: "治理与战略" }, { key: "MON", name: "安全监测与运营" }, { key: "SUP", name: "供应链与外包" }],
  writable: [
    { product: "SOC", basis: "recent", recent_projects: 1, chapters: 8, writable: 5, rate: 62 },
    { product: "DSM", basis: "all", recent_projects: 0, chapters: 8, writable: 3, rate: 38 },
  ],
  cells: {
    SOC: {
      GOV: { status: "green", score: 92, worst: "reliable", dims: { enough: 95, fresh: 100, reliable: 92 },
        dim_colors: { enough: "green", fresh: "green", reliable: "green" }, red_level: "", blocked_reasons: [], controls: 2,
        required_missing_count: 0, required_missing: [], void_basis: [] },
      MON: { status: "red", score: 41, worst: "enough", dims: { enough: 41, fresh: 97, reliable: 62 },
        dim_colors: { enough: "red", fresh: "green", reliable: "orange" }, red_level: "blocked",
        blocked_reasons: ["recent_required_missing"], controls: 3, required_missing_count: 2,
        required_missing: ["SOC.MON.01.a", "SOC.MON.02:评分锚定"], void_basis: [] },
      SUP: { status: "na" },
    },
    DSM: { GOV: { status: "na" }, MON: { status: "na" }, SUP: { status: "na" } },
  },
  errors: [] };

test("六期 A64 知识健康：顶部各产品近期可写率，热力格显示最差维分数与不能写角标", async () => {
  Object.assign(stub, { kbHealthDims: () => Promise.resolve(DIMS), kbMeta: () => Promise.resolve(META) });
  const c = await render(<KbHealth />, "/kb/health");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const rates = c.querySelector('[aria-label="近期可写率"]').textContent;
  expect(rates).toContain("SOC");
  expect(rates).toContain("62%");
  expect(rates).toContain("无近期项目，按全量");
  const hm = c.querySelector('[aria-label="知识健康热力图"]');
  expect(texts(hm, "thead th")).toEqual(["", "治理与战略", "安全监测与运营", "供应链与外包"]);
  const cells = texts(hm, "tbody tr:first-child button");
  expect(cells).toEqual(["92", "⛔不能写41"]);
  expect(hm.querySelector('button[aria-label^="SOC × 安全监测与运营"]').getAttribute("title")).toContain("够不够 41 · 新不新 97 · 靠不靠谱 62");
  expect(texts(hm, "tbody tr:first-child td")[2]).toBe("不需要");
  expect(c.querySelector('[aria-label="热力图说明"]').textContent).toContain("规则版本 r1");
});

test("六期 A64 点格子看三维和缺什么；地址带 cell 时直接选中该格", async () => {
  Object.assign(stub, { kbHealthDims: () => Promise.resolve(DIMS), kbMeta: () => Promise.resolve(META) });
  const c = await render(<KbHealth />, "/kb/health?cell=SOC:GOV");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  let d = c.querySelector('[aria-label="格子详情"]');
  expect(d.textContent).toContain("SOC × 治理与战略");
  expect(d.textContent).toContain("三维都达标");
  await act(async () => { c.querySelector('button[aria-label^="SOC × 安全监测与运营"]').click(); });
  d = c.querySelector('[aria-label="格子详情"]');
  expect(d.textContent).toContain("⛔不能写");
  expect(d.textContent).toContain("近期项目要用的必填检查点缺 2 项");
  expect(texts(d, '[aria-label="缺什么"] li')).toEqual(["SOC.MON.01 检查点 a", "SOC.MON.02 判断工具 评分锚定"]);
  expect(texts(d, '[aria-label="三维"] .dim-n')).toEqual(["够不够 41", "新不新 97", "靠不靠谱 62"]);
});

test("六期 A64 没选格子时默认选第一个不能写的格", async () => {
  Object.assign(stub, { kbHealthDims: () => Promise.resolve(DIMS), kbMeta: () => Promise.resolve(META) });
  const c = await render(<KbHealth />, "/kb/health");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(c.querySelector('[aria-label="格子详情"]').textContent).toContain("SOC × 安全监测与运营");
});
