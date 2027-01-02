// 六期 #2036：缺口与补齐、知识运营（入库批次）与 60-v10 对齐（A-33、A-35）。只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["knowledge_admin"] } }),
}));

const { default: KbGaps } = await import("./KbGaps.jsx");
const { default: KbBatches } = await import("./KbBatches.jsx");
const { KB_OPS_TABS, tabsFor } = await import("../systemTabs.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const texts = (c, sel) => [...c.querySelectorAll(sel)].map((x) => x.textContent.trim());
const btns = (c) => texts(c, "button, a[href]");

const GAP = { id: 1, key: "slot:SOC:x", need: "条目", layer: "实践", what: ["SOC.IR.03.01"], cell: "SOC:IRM", fix: "萃取题", who: "vx_a",
  waited_days: 9, demand: 2, need_by: "2026-12-20", chapters: 1, remaining: 1, sort: 6, origin_label: "每日对账", status_label: "不能写", reason_label: "没有" };
const PEND = { ...GAP, id: 5, fix: "萃取题", endorse_pending: true, status_label: "勉强" };
const BOARD = {
  filter: {}, kpis: { open: 7, human: 2, done_week: 3, avg_days: 4.2 },
  flow: { pool: 7, agent: 4, collecting: 3, other: 1, human: 2, review: 1, done_week: 3 },
  rows: [GAP, { ...GAP, id: 2, fix: "来源确认", layer: "依据" }, { ...GAP, id: 3, fix: "采集" }, { ...GAP, id: 4, fix: "项目沉淀" }],
  pending_rows: [PEND], options: { products: [], industries: [], regions: [] }, trend: { points: [{ date: "2026-12-01", rate: 60 }, { date: "2026-12-08", rate: 66 }] },
};

test("A-33 缺口与补齐：h3、表头、按钮与 v10 一致", async () => {
  Object.assign(stub, { kbGapBoard: () => Promise.resolve(BOARD) });
  const c = await render(<KbGaps />, "/kb/gaps?wait=human");
  const h3 = texts(c, "main h3, h3");
  expect(h3).toContain("流向");
  expect(h3).toContain("可写率累积线");
  const ths = texts(c, '[aria-label="缺口列表"] th');
  for (const t of ["编号", "缺口 · 怎么来的", "影响", "域 · 层", "状态", "来源", "卡在"]) expect(ths).toContain(t);
  const b = btns(c);
  expect(b).toContain("→ 健康总览");
  for (const t of ["补经验", "看进度", "确认", "退回", "归档", "转派", "上一页", "下一页", "认可", "需求定义"]) expect(b).toContain(t);
  expect(b.some((t) => /^与我相关 \d+$/.test(t))).toBe(true);
  expect(b.some((t) => /^全部 \d+$/.test(t))).toBe(true);
  expect(b.some((t) => /^卡在人身上 \d+$/.test(t))).toBe(true);
  expect(b.some((t) => /^待认可 \d+$/.test(t))).toBe(true);
  expect(b.some((t) => /^本体变更 \d+$/.test(t))).toBe(true);
  expect(b.some((t) => /^等投料 \d+$/.test(t))).toBe(true);
  expect(c.querySelector('a[href="/kb/health"]')).toBeTruthy();
});

test("A-35 知识运营页签：入库批次、来源与采集、下发包、投毒处置、运营指标", () => {
  const u = { roles: ["knowledge_admin"] };
  expect(tabsFor(KB_OPS_TABS, u).map((t) => t.label)).toEqual(["入库批次", "来源与采集", "下发包", "投毒处置", "运营指标"]);
});

test("A-35 知识运营：标题、区块、例外清单表头与按钮", async () => {
  Object.assign(stub, {
    kbBatchSources: () => Promise.resolve({ dirs: [], questions: [] }),
    kbBatches: () => Promise.resolve([{ kind: "import", name: "导入", status: "done", source: "page", created_by: "km1", created_at: "2026-12-18T01:00:00Z",
      finished_at: "2026-12-18T01:05:00Z", job_id: 7, path: "2026-12-law", counts: { created: 3, total: 3, entries: 3 }, error: "", rollback: true }]),
    kbIngestExceptions: () => Promise.resolve({ items: [
      { kind: "verify_fail", label: "核验失败", version_id: 11, doc_id: "KB-1", version: 2, batch: "2026-12-law", reason: "依据层引用错位" },
      { kind: "pack_reject", label: "下发包异常", batch: "PK-1", reason: "白名单外网址" },
      { kind: "poison", label: "投毒", version_id: 12, doc_id: "KB-2", version: 1, batch: "2026-12-law", reason: "AI 指令检测命中" },
    ] }),
  });
  const c = await render(<KbBatches />, "/kb/batches");
  expect(texts(c, "h1")).toEqual([]);   // issue 2617：页头“知识运营”在外壳 OpsHead 里只出一次
  const h = texts(c, "h2, h3, h4");
  expect(h).toContain("例外清单");
  expect(h).toContain("入库批次");
  const ths = texts(c, "th");
  for (const t of ["编号", "批次", "条", "原因", "Agent 建议", "条数", "回归评测", "Agent 抽检", "例外"]) expect(ths).toContain(t);
  const b = btns(c);
  for (const t of ["处理", "看包", "评估", "确认", "退回", "归档", "转派", "上一页", "下一页", "处理例外", "回滚"]) expect(b).toContain(t);
  for (const k of ["例外", "下发包异常", "投毒", "未处理", "全部"]) expect(b.some((t) => new RegExp(`^${k} \\d+$`).test(t)), b.join("|")).toBe(true);
});

test("工作项 2040：例外清单按后端 group 分组：整批拒收归下发包异常，显示编号与 Agent 建议", async () => {
  Object.assign(stub, {
    kbBatchSources: () => Promise.resolve({ dirs: [], questions: [] }),
    kbBatches: () => Promise.resolve([]),
    kbIngestExceptions: () => Promise.resolve({ items: [
      { id: "B-PK-9", done: false, group: "pack", agent_advice: "核对下发包与白名单后重新投料", kind: "batch_rejected", label: "整批拒收", batch: "PK-9" },
    ] }),
  });
  const c = await render(<KbBatches />, "/kb/batches");
  const b = btns(c);
  expect(b).toContain("下发包异常 1");
  expect(b).toContain("例外 0");
  expect(c.textContent).toContain("B-PK-9");
  expect(c.textContent).toContain("核对下发包与白名单后重新投料");
});

test("工作项 2040：例外清单批量条：选中版本例外后“确认”调批量接口并重载清单，归档 / 转派仍置灰", async () => {
  const calls = [];
  let items = [{ id: "V7", version_id: 7, done: false, group: "exc", agent_advice: "补来源后发布", kind: "verify_failed", label: "核验失败", doc_id: "D-1", version: 1 }];
  Object.assign(stub, {
    kbBatchSources: () => Promise.resolve({ dirs: [], questions: [] }),
    kbBatches: () => Promise.resolve([]),
    kbIngestExceptions: () => Promise.resolve({ items }),
    kbIngestBatch: (body) => { calls.push(body); items = []; return Promise.resolve({ done: ["V7"], skipped: [] }); },
  });
  const c = await render(<KbBatches />, "/kb/batches");
  const btn = (t) => [...c.querySelectorAll("button")].find((x) => x.textContent === t);
  expect(btn("确认").disabled).toBe(true);
  await act(async () => { c.querySelector('input[aria-label="选择例外 V7"]').click(); });
  expect(btn("确认").disabled).toBe(false);
  expect(btn("归档").disabled).toBe(true);
  expect(btn("转派").disabled).toBe(true);
  await act(async () => { btn("确认").click(); });
  expect(calls).toEqual([{ action: "confirm", ids: ["V7"] }]);
  expect(c.textContent).toContain("已确认 1 条");
  expect(c.textContent).not.toContain("D-1 v1");
});

test("工作项 2040：四态 · 域 × 层：格子提示按层列出可写 / 勉强 / 不能写", async () => {
  const { layerText } = await import("./KbHealthOverview.jsx");
  expect(layerText({ 依据: "writable", 实践: "blocked" })).toBe("按层：依据可写、实践不能写");
  expect(layerText(undefined)).toBe("");
});
