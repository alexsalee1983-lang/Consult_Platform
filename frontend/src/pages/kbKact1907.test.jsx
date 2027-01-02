// #1907（总成 v3.5 6.10 动作表）AC-kact-06 / 11 / 15 前端验收：我的任务卡点进 #kopsk 对应行、缺口与补齐搜索分页写进地址、
// 下发包行开详情。只用虚拟包号、示范网址与虚拟缺口。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "kadm", roles: ["knowledge_admin"] } }),
}));

const { default: MyTasks } = await import("./MyTasks.jsx");
const { default: KbSources } = await import("./KbSources.jsx");
const { default: KbGaps, gapPage, gapSearch, GAP_PAGE } = await import("./KbGaps.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
function Where() { const l = useLocation(); return <output aria-label="地址">{l.pathname + l.search}</output>; }
async function render(path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[path]}><Where /><Routes>
      <Route path="/my-tasks" element={<MyTasks />} />
      <Route path="/kb/sources" element={<KbSources />} />
      <Route path="/kb/gaps" element={<KbGaps />} />
    </Routes></MemoryRouter>);
  });
  await tick();
  return el;
}
afterEach(() => { if (root) { act(() => root.unmount()); el.remove(); root = null; } for (const k in stub) delete stub[k]; });
const where = () => el.querySelector('[aria-label="地址"]').textContent;

const PACKS = [
  { code: "PK-0003", batch: "2026-W51", gaps: 2, urls: 2, status: "dispatched", status_label: "已下发", return_batch: "", problems: 0, created_at: "2026-12-20T02:00:00Z" },
  { code: "PK-0002", batch: "2026-W51", gaps: 1, urls: 1, status: "rejected", status_label: "整包拒收", return_batch: "ab12cd34", problems: 1, created_at: "2026-12-19T02:00:00Z" },
];
const DETAIL = { code: "PK-0002", batch: "2026-W51", gap_ids: [7], urls: ["https://kact.example.gov/x/a.html"], status: "rejected",
  status_label: "整包拒收", return_batch: "ab12cd34", problems: 1, created_at: "2026-12-19T02:00:00Z", returned_at: "2026-12-20T02:00:00Z", redispatched: "",
  check: { ok: false, reason: "整包拒收：白名单外网址 1 处", categories: [{ key: "offlist", label: "白名单外网址", count: 1 }] } };
const ALARMS = [{ id: 5, label: "入库数为 0", count: 2, batches: ["abc123"] }, { id: 6, label: "正文率低", count: 1, batches: ["def456"] }];
function sources() {
  Object.assign(stub, { kbSources: () => Promise.resolve([]), kbReturns: () => Promise.resolve([]),
    kbAlarms: () => Promise.resolve(ALARMS), kbPacks: () => Promise.resolve(PACKS), kbPack: vi.fn(() => Promise.resolve(DETAIL)) });
}
const card = (kind, title, link, action) => ({ kind, ref_id: 2, title, link, project_code: "", impact: 1, uncertainty: 0, score: 1,
  blocked: "", folded: false, returnable: false, fields: [], situation: "", supplement: "", action, impact_text: "", minutes: 5,
  layer: "week", group: "exception", domain: "knowledge", priority: 4, know_type: "", card: [] });

test("AC-kact-06 我的任务“下发包整包拒收”卡点进来到 #kopsk 来源与采集该下发包那一行", async () => {
  sources();
  stub.myTasks = () => Promise.resolve({ tasks: [card("kb_pack", "下发包 PK-0002 整包拒收 · 1 处问题", "/kb/sources?pack=PK-0002", "看包")],
    kinds: { kb_pack: { name: "下发包整包拒收", count: 1 } }, quota: 10, pending: 1, minutes: 5, auto_done: 0, member_projects: 0, week: null });
  const c = await render("/my-tasks");
  expect(c.textContent).toContain("下发包 PK-0002 整包拒收");
  const go = c.querySelector('a.tk[title="看包"]');
  await act(async () => { go.click(); });
  await tick();
  expect(where()).toBe("/kb/sources?pack=PK-0002");
  expect(c.querySelector('[aria-label="下发包"] tr[aria-current="true"]').cells[0].textContent).toBe("PK-0002");
});

test("AC-kact-06 我的任务“入库报警”卡带 ?alarm= 到入库报警那一行", async () => {
  sources();
  const c = await render("/kb/sources?alarm=6");
  const cur = c.querySelector('[aria-label="入库报警"] li[aria-current="true"]');
  expect(cur.textContent).toContain("正文率低");
  expect(c.querySelectorAll('[aria-label="入库报警"] li[aria-current="true"]').length).toBe(1);
});

test("AC-kact-15 知识运营下发包行点开 → 下发包详情（网址、核对结果），只读", async () => {
  sources();
  const c = await render("/kb/sources#packs")   // issue 2617：下发包是单独页签;
  expect(c.querySelector('dialog[aria-label="下发包 · PK-0002"]')).toBeNull();
  const row = [...c.querySelectorAll('[aria-label="下发包"] tbody tr')].find((r) => r.cells[0].textContent === "PK-0002");
  await act(async () => { row.click(); });
  await tick();
  expect(stub.kbPack).toHaveBeenCalledWith("PK-0002");
  const dlg = c.querySelector('dialog[aria-label="下发包 · PK-0002"]');
  expect(dlg.querySelector('[aria-label="包内网址"]').textContent).toContain("https://kact.example.gov/x/a.html");
  expect(dlg.textContent).toContain("整包拒收 · 1 处问题");
  expect(dlg.textContent).toContain("ab12cd34");
  expect(dlg.querySelector('[aria-label="核对命中"]').textContent).toBe("整包拒收：白名单外网址 1 处");   // issue 1983：只给类别与计数
  expect(dlg.textContent).toContain("重新导出下发包");
  expect([...dlg.querySelectorAll("button")].map((b) => b.textContent)).toEqual(["✕"]);   // 只读，没有写操作
  await act(async () => { dlg.querySelector('[aria-label="关闭"]').click(); });
  expect(c.querySelector("dialog")).toBeNull();
});

const gap = (i) => ({ id: i, key: `slot:SOC:${i}`, need: "条目", layer: "实践", what: [i === 23 ? "SOC.IR.99" : `SOC.GV.${i}`], cell: i === 23 ? "SOC:IRM" : "SOC:GOV",
  fix: "萃取题", who: "vx_a", waited_days: 1, demand: 1, need_by: "", chapters: 0, remaining: 1, sort: 30 - i });
const BOARD = { filter: {}, kpis: { open: 55, human: 55, done_week: 0, avg_days: 1 },
  flow: { pool: 0, agent: 0, collecting: 0, other: 0, human: 55, review: 0, done_week: 0 },
  rows: Array.from({ length: 55 }, (_, i) => gap(i + 1)), options: { products: ["SOC"], industries: [], regions: [] } };
const listed = () => [...el.querySelectorAll('table[aria-label="缺口列表"] tbody tr')].map((r) => r.cells[2].textContent.trim());   // 第 0 列为批量勾选；首行带“先补这条”前缀，trim 掉空格

test("AC-kact-11 纯函数：搜索按格子、缺什么、补法、谁；分页越界夹到首末页", () => {
  expect(gapSearch(BOARD.rows, "irm").map((r) => r.id)).toEqual([23]);
  expect(gapSearch(BOARD.rows, "  ").length).toBe(55);
  expect(gapPage(BOARD.rows, "9")).toMatchObject({ page: 2, pages: 2 });
  expect(gapPage(BOARD.rows, "x").rows.length).toBe(GAP_PAGE);
});

test("AC-kact-11 缺口与补齐搜索、分页写进地址，带地址打开即还原（不写库）", async () => {
  stub.kbGapBoard = vi.fn(() => Promise.resolve(BOARD));
  const c = await render("/kb/gaps?wait=human");
  expect(listed().length).toBe(GAP_PAGE);
  expect(c.querySelector('[aria-label="分页"]').textContent).toContain("第 1 / 2 页 · 共 55 个");
  await act(async () => { [...c.querySelectorAll('[aria-label="分页"] button')].find((b) => b.textContent === "下一页").click(); });
  expect(where()).toBe("/kb/gaps?wait=human&p=2");
  expect(listed().length).toBe(5);
  const box = c.querySelector('[aria-label="搜索缺口"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(box, "IR.99");
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(where()).toBe("/kb/gaps?wait=human&q=IR.99");                          // 搜索回到第 1 页
  expect(listed()).toEqual(["SOC.IR.99"]);
  expect(c.querySelector('[aria-label="分页"]').textContent).toContain("第 1 / 1 页");
  expect(stub.kbGapBoard).toHaveBeenCalledTimes(1);                 // 搜索、翻页在已取的清单上做，不重取
  act(() => root.unmount()); el.remove(); root = null;
  await render("/kb/gaps?wait=human&q=GV&p=2");                                 // 带地址打开即还原
  expect(el.querySelector('[aria-label="搜索缺口"]').value).toBe("GV");
  expect(el.querySelector('[aria-label="分页"]').textContent).toContain("第 2 / 2 页 · 共 54 个");
  expect(listed().length).toBe(4);
});

test("issue 1977 下发包五态：采集中、已回传有各自的标色，采集中详情写还在采几个缺口（只读）", async () => {
  sources();
  stub.kbPacks = () => Promise.resolve([
    { ...PACKS[0], code: "PK-0003", status: "collecting", status_label: "采集中", problems: 0 },
    { ...PACKS[0], code: "PK-0004", status: "returned", status_label: "已回传", problems: 0, return_batch: "" }]);
  stub.kbPack = vi.fn(() => Promise.resolve({ ...DETAIL, code: "PK-0003", status: "collecting", status_label: "采集中",
    problems: 0, pending: 1, redispatched: "" }));
  const c = await render("/kb/sources#packs");
  const chips = [...c.querySelectorAll('[aria-label="下发包"] tbody .u-chip')];
  expect(chips.map((s) => s.textContent)).toEqual(["采集中", "已回传"]);
  expect(chips[0].className).toContain("c-c");
  expect(chips[1].className).toContain("c-n");
  const row = [...c.querySelectorAll('[aria-label="下发包"] tbody tr')].find((r) => r.cells[0].textContent === "PK-0003");
  await act(async () => { row.click(); });
  await tick();
  const dlg = c.querySelector('dialog[aria-label="下发包 · PK-0003"]');
  expect(dlg.textContent).toContain("还在采 1 个缺口");
  expect(dlg.textContent).not.toContain("重新导出下发包");
  expect([...dlg.querySelectorAll("button")].map((b) => b.textContent)).toEqual(["✕"]);
});
