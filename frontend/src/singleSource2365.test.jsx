// issue 2365（总成 2.12 第 3 条“一个事实一个源”，负责人 12-16 同意）：五类事实（编号、待办数、会议时间、成员事件、交付件清单）
// 按 singleSource.json 逐行断言——只读引用页不出现对该事实的编辑控件、不调来源页的修改接口；要改的入口一律是跳源页链接且带回跳；
// 同一事实在来源页与引用页同一口径（同一份 mock 渲染比对）。只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import TABLE from "./singleSource.json";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};
vi.mock("./api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => (stub[k] || (() => new Promise(() => {})))(...a) }),
}));
const { default: PageTodo, pageTodos } = await import("./components/PageTodo.jsx");
const { DocsTable } = await import("./components/DocsBoard.jsx");
const { projectTally } = await import("./tasks/view.js");
const { mineBySeg } = await import("./cockpit/nodeState.js");
const { liveDelivs } = await import("./delivery.js");
const { outputCounts } = await import("./cockpit/view.js");
const { fromState } = await import("./fromBack.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function mount(node, at = "/project/BANK-A") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[at]}>{node}</MemoryRouter>); });
  await flush();
  return el;
}
function unmount() { if (root) act(() => root.unmount()); el?.remove(); root = null; }
afterEach(() => { unmount(); for (const k in stub) delete stub[k]; });

const SRC = join(process.cwd(), "src");
const read = (f) => readFileSync(join(SRC, f), "utf8");
// 去掉注释，免得说明文字里的词被当成控件
const code = (s) => s.replace(/\{\/\*[\s\S]*?\*\/\}/g, "").replace(/^\s*\/\/.*$/gm, "").replace(/\s\/\/ .*$/gm, "");

// 按 aria-label 取一块：tag 默认 section，从它前面最近的开标签取到第一个闭标签
function region(src, label, tag = "section") {
  const at = src.indexOf(`aria-label="${label}"`);
  expect(at, `找不到 aria-label="${label}"`).toBeGreaterThan(-1);
  const open = src.lastIndexOf(`<${tag}`, at);
  const close = src.indexOf(`</${tag}>`, at);
  expect(open).toBeGreaterThan(-1);
  expect(close).toBeGreaterThan(at);
  return src.slice(open, close + tag.length + 3);
}
const EDIT = [/<input\b/, /<textarea\b/, /<select\b/, /contentEditable/, />\s*(保存|删除|编辑|修改)\s*</];
const DATE_INPUT = /type="(date|datetime-local|time)"/;
const MINT = /[`"'](R|CR)-\$\{|[`"'](R|CR)-["'`]\s*\+/;

test("断言数据表：2.12 表五行齐全，来源页组件存在且修改接口只在来源页", () => {
  expect(TABLE.rows.map((r) => r.fact)).toEqual(["编号", "待办数", "会议时间", "成员事件", "交付件清单"]);
  for (const r of TABLE.rows) {
    expect(r.refs.length, r.fact).toBeGreaterThan(0);
    for (const f of r.source.files) expect(existsSync(join(SRC, f)), `${r.fact} 来源 ${f}`).toBe(true);
    const all = r.source.files.map(read).join("\n");
    for (const w of r.source.writes) expect(all, `${r.fact} 来源页应有 api.${w}`).toMatch(new RegExp(`api\\.${w}\\(`));
  }
});

test("只读引用页：不出现编辑控件、不调来源页修改接口、不自造编号；要改一律跳源页且带回跳", () => {
  let pages = 0;
  for (const r of TABLE.rows) {
    for (const ref of r.refs) {
      const where = `${r.fact} › ${ref.page}（${ref.file}）`;
      expect(existsSync(join(SRC, ref.file)), where).toBe(true);
      pages += 1;
      const whole = code(read(ref.file));
      const s = ref.region ? region(whole, ref.region, ref.tag) : whole;
      for (const w of r.source.writes) expect(s, `${where} 不得调 api.${w}`).not.toMatch(new RegExp(`api\\.${w}\\(`));
      if (r.fact === "会议时间") expect(s, `${where} 不得有日期时间输入`).not.toMatch(DATE_INPUT);
      if (r.fact === "编号") expect(s, `${where} 不得自造编号`).not.toMatch(MINT);
      for (const fn of ref.count || []) expect(whole, `${where} 计数应同源 ${fn}`).toContain(fn);
      if (ref.strict) for (const re of EDIT) expect(s, `${where} 只读块出现编辑控件 ${re}`).not.toMatch(re);
      // 只读块里的普通 Link 一律带回跳（RelLink 自动带；整页引用的任务卡“去处理”经 sessionStorage 回跳，见 FromBack）
      if (ref.region) for (const m of s.matchAll(/<Link\b[^>]*>/g)) expect(m[0], `${where} 跳转没带回跳`).toMatch(/state=\{/);
      if (ref.link || ref.tag === "Link") {
        const route = r.source.route;
        const hit = [...s.matchAll(/<(RelLink|Link)\b[^>]*>/g)].some(([t]) => t.includes(route));
        expect(hit, `${where} 应有跳源页（${route}）的链接`).toBe(true);
      }
    }
  }
  expect(pages).toBeGreaterThanOrEqual(15);
});

test("回跳：驾驶舱只读块跳源页带 from=驾驶舱，源页办完回得来", () => {
  for (const to of ["/project/BANK-A/plan", "/my-tasks", "/project/BANK-A/docs", "/project/BANK-A/settings?tab=team"]) {
    expect(fromState(to, "/project/BANK-A")).toEqual({ from: "/project/BANK-A" });
  }
});

const T = (id, link, extra = {}) => ({ kind: "sign", ref_id: id, project_code: "BANK-A", title: `任务 ${id}`, link, group: "sign", ...extra });
const TASKS = [
  T(1, "/project/BANK-A/n1-mat"), T(2, "/project/BANK-A/n1-mat", { overdue: true }), T(3, "/project/BANK-A/docs"),
  T(4, "/project/BANK-A/n2-run?tab=collect", { group: "approve" }), T(5, "/project/BANK-A/n1-mat", { blocked: true }),
  { ...T(6, "/project/GRID-B/n1-mat"), project_code: "GRID-B" },
];

test("待办数同源：左栏角标 = 驾驶舱本项目待办 = 待你处理（N）= 任务表按项目计数；节点角标 = 该页待你处理数", async () => {
  const n = projectTally(TASKS, "BANK-A").n;
  expect(n).toBe(4);
  expect(pageTodos(TASKS, "BANK-A").length).toBe(n);
  const segs = mineBySeg(TASKS, "BANK-A");
  for (const [seg, k] of Object.entries(segs)) expect(pageTodos(TASKS, "BANK-A", seg).length, seg).toBe(k);
  expect(Object.values(segs).reduce((a, b) => a + b, 0)).toBe(n);
  stub.myTasks = () => Promise.resolve({ tasks: TASKS });
  let c = await mount(<PageTodo code="BANK-A" />);
  expect(c.querySelector(`[aria-label="待你处理（${n}）"]`)).not.toBe(null);
  unmount();
  c = await mount(<PageTodo code="BANK-A" seg="n1-mat" />, "/project/BANK-A/n1-mat");
  expect(c.querySelector(`[aria-label="待你处理（${segs["n1-mat"]}）"]`)).not.toBe(null);
});

test("交付件清单同源：交付件表行 = 驾驶舱交付件状态数 = 输出计数口径，整份去掉的不进任何一处", async () => {
  const p = { code: "BANK-A", depth: "standard", allowed_actions: [], deliverables: [
    { code: "D1", title: "启动包", status: "signed" },
    { code: "D2", title: "调研包", status: "drafting" },
    { code: "D6", title: "制度文件包", status: "not_started", dropped: true },
  ] };
  const live = liveDelivs(p);
  expect(live.map((d) => d.code)).toEqual(["D1", "D2"]);
  const oc = outputCounts(p);
  expect(oc.fz + oc.pend).toBeLessThanOrEqual(live.length);
  const c = await mount(<DocsTable p={p} out={null} msg="" onExportStage={() => {}} onChanged={() => {}} />, "/project/BANK-A/docs");
  const txt = c.textContent;
  expect(txt).toContain("启动包");
  expect(txt).toContain("调研包");
  expect(txt).not.toContain("制度文件包");
  // 驾驶舱、交付管理英雄区、驾驶舱输出计数、交付件表同用 liveDelivs，不各写各的过滤
  for (const f of ["pages/Overview.jsx", "pages/Delivery.jsx", "components/DocsBoard.jsx", "cockpit/view.js"]) {
    const s = code(read(f));
    expect(s, f).toContain("liveDelivs(p)");
    expect(s, f).not.toMatch(/deliverables \|\| \[\]\)\.filter\(\(d\) => !d\.dropped\)/);
  }
});
