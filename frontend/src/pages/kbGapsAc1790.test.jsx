// #1790（总成附录 F.10 示范三）缺口与补齐 AC-gap-02 / 03 / 04：状态与原因同一说法、依据层“去补”到来源与采集那一行、
// 待认可单列不阻塞。只用虚拟缺口与示范来源。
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
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["knowledge_admin"] } }),
}));

const { default: KbGaps } = await import("./KbGaps.jsx");
const { default: KbSources } = await import("./KbSources.jsx");
const { handCards } = await import("../gate0.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[path]}><Routes>
      <Route path="/kb/gaps" element={<KbGaps />} /><Route path="/kb/sources" element={<KbSources />} />
    </Routes></MemoryRouter>);
  });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const STALE = { status: "blocked", status_label: "不能写", reasons: ["stale"], reason_label: "过时", endorse_pending: false };
const BASIS = { id: 2, key: "GB/T 0000", need: "标准", layer: "依据", what: ["GB/T 0000 5.1"], cell: "SOC:GOV", fix: "手动下载",
  who: "知识管理员", waited_days: 2, demand: 0, need_by: null, chapters: 1, remaining: 0, sort: 2, source: "SR-0001",
  in_package: false, ...STALE };
const PEND = { id: 5, key: "slot:SOC:p", need: "条目", layer: "实践", what: ["SOC.IR.03.01"], cell: "SOC:IRM", fix: "萃取题",
  who: "vx_a", waited_days: 1, demand: 0, need_by: null, chapters: 1, remaining: 0, sort: 1,
  status: "weak", status_label: "勉强", reasons: ["untrusted"], reason_label: "不可信", endorse_pending: true };
const BOARD = {
  filter: {}, kpis: { open: 3, human: 1, pending: 1, done_week: 0, avg_days: null },
  flow: { pool: 3, agent: 1, collecting: 1, other: 0, human: 1, pending: 1, review: 0, done_week: 0 },
  rows: [BASIS], pending_rows: [PEND], options: { products: [], industries: [], regions: [] }, trend: { points: [] },
};

test("AC-gap-02 缺口与补齐与项目全景准备度卡的状态与原因一致", async () => {
  Object.assign(stub, { kbGapBoard: () => Promise.resolve(BOARD) });
  const c = await render("/kb/gaps?wait=human");
  const row = [...c.querySelectorAll('[aria-label="缺口列表"] tbody tr')].find((r) => r.textContent.includes("GB/T 0000"));
  const onBoard = row.querySelector('[data-testid="gap-status"]').textContent.replace(/^ · /, "");
  expect(onBoard).toBe("不能写 · 过时");
  const pre = { defined: true, product: "SOC", chapters: [{ chapter: "SOC:Z-1", status: "blocked" }],
    gaps: [{ key: "GB/T 0000", id: 2, chapters: ["SOC:Z-1"], state: "open", pushed: true, route: "extract", ...STALE }] };
  expect(handCards(pre)[0].status).toBe(onBoard);
});

test("AC-kact-10 AC-gap-03 依据层缺口“去补”跳来源与采集该来源那一行", async () => {
  Object.assign(stub, { kbGapBoard: () => Promise.resolve(BOARD) });
  const c = await render("/kb/gaps?wait=human");
  const a = [...c.querySelectorAll('[aria-label="缺口列表"] a')].find((x) => x.textContent.includes("去补"));
  expect(a.getAttribute("href")).toBe("/kb/sources?src=SR-0001&gap=2");
  act(() => root.unmount()); el.remove();
  Object.assign(stub, { kbSources: () => Promise.resolve([
    { code: "SR-0001", name: "示范部法规库（虚拟）", host: "law.example.gov", authority_kind: "法律", authority_level: 1, license: "公开发布", status: "active" },
    { code: "SR-0002", name: "示范标准目录（虚拟）", host: "std.example.gov", authority_kind: "标准", authority_level: 2, license: "公开发布", status: "active" },
  ]), kbReturns: () => Promise.resolve([]), kbAlarms: () => Promise.resolve([]), kbSourceEvents: () => Promise.resolve([]) });
  const s = await render("/kb/sources?src=SR-0001&gap=2");
  const sel = s.querySelector('tr[aria-selected="true"]');
  expect(sel.textContent).toContain("SR-0001");
});

test("AC-gap-04 待认可并入缺口列表、排在等投料之前，不计卡在人身上", async () => {
  Object.assign(stub, { kbGapBoard: () => Promise.resolve(BOARD) });
  const c = await render("/kb/gaps?wait=human");
  const rows = [...c.querySelectorAll('[aria-label="缺口列表"] tbody tr')];
  expect(rows).toHaveLength(2);
  expect(rows[0].textContent).toContain("SOC.IR.03.01");                   // 分组顺序：卡在人身上 → 待认可 → 等投料（手动下载）
  expect(rows[0].textContent).toContain("勉强 · 不可信 · 待认可");
  expect([...rows[0].querySelectorAll("button")].map((b) => b.textContent)).toEqual(["认可"]);
  expect(rows[1].textContent).toContain("GB/T 0000");
  expect(c.querySelector('[aria-label="缺口四数"]').textContent).toContain("1卡在人身上");
  const chip = (t) => [...c.querySelectorAll('[aria-label="类别"] button')].find((b) => b.textContent.replace(/\s*\d+$/, "") === t);
  expect(chip("卡在人身上").textContent).toBe("卡在人身上 0");   // 待认可、等投料都不计卡在人身上
  expect(chip("待认可").textContent).toBe("待认可 1");
  expect(chip("等投料").textContent).toBe("等投料 1");
});
