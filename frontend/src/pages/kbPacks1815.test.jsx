// 六期 #1815（总成 6.5、附录 F.10 AC-gap-03）：来源与采集页下发包表按包号逐行列出；依据层缺口“去补”带包号直达该下发包那一行。
// 只用虚拟缺口、示范来源与虚拟包号。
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

const { default: KbSources } = await import("./KbSources.jsx");
const { sourcesLink } = await import("./KbGaps.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[path]}><Routes>
      <Route path="/kb/sources" element={<KbSources />} />
    </Routes></MemoryRouter>);
  });
  return el;
}
afterEach(() => { if (root) { act(() => root.unmount()); el.remove(); root = null; } for (const k in stub) delete stub[k]; });

const PACKS = [
  { code: "PK-0003", batch: "2026-W51", gaps: 2, urls: 2, status: "dispatched", status_label: "已下发", return_batch: "", problems: 0, created_at: "2026-12-20T02:00:00Z" },
  { code: "PK-0002", batch: "2026-W51", gaps: 3, urls: 3, status: "rejected", status_label: "整包拒收", return_batch: "ab12cd34", problems: 1, created_at: "2026-12-19T02:00:00Z" },
  { code: "PK-0001", batch: "2026-W50", gaps: 4, urls: 4, status: "passed", status_label: "核对通过", return_batch: "ef56ab78", problems: 0, created_at: "2026-12-12T02:00:00Z" },
];

test("去补链接带包号；没有包号不带", () => {
  expect(sourcesLink({ id: 2, source: "SR-0001", package: "PK-0002" })).toBe("/kb/sources?src=SR-0001&pack=PK-0002&gap=2");
  expect(sourcesLink({ id: 2, source: "SR-0001", package: "" })).toBe("/kb/sources?src=SR-0001&gap=2");
});

test("下发包表按包号逐行，?pack= 直达该下发包那一行", async () => {
  Object.assign(stub, { kbSources: () => Promise.resolve([]), kbReturns: () => Promise.resolve([]),
    kbAlarms: () => Promise.resolve([]), kbPacks: () => Promise.resolve(PACKS) });
  const c = await render("/kb/sources?src=SR-0001&pack=PK-0002&gap=2");
  const t = c.querySelector('[aria-label="下发包"]');
  const rows = [...t.querySelectorAll("tbody tr")];
  expect(rows.map((r) => r.cells[0].textContent)).toEqual(["PK-0003", "PK-0002", "PK-0001"]);
  expect([...t.querySelectorAll("thead th")].map((x) => x.textContent)).toEqual(["下发包", "日期", "网址", "状态", "说明"]);   // issue 2617 按演示
  expect(rows[1].textContent).toContain("整包拒收");
  expect(rows[1].textContent).toContain("1 处问题");
  expect(rows[1].textContent).toContain("ab12cd34");
  expect(rows[2].textContent).toContain("核对通过");
  const cur = t.querySelector('tr[aria-current="true"]');
  expect(cur.cells[0].textContent).toBe("PK-0002");
});

test("还没有下发包时给空状态", async () => {
  Object.assign(stub, { kbSources: () => Promise.resolve([]), kbReturns: () => Promise.resolve([]),
    kbAlarms: () => Promise.resolve([]), kbPacks: () => Promise.resolve([]) });
  const c = await render("/kb/sources#packs");
  expect(c.querySelector('[aria-label="下发包"]').textContent).toContain("还没有下发包");
});

test("issue 2617：下发包是单独页签——/kb/sources 不出下发包表，#packs 只出下发包表", async () => {
  Object.assign(stub, { kbSources: () => Promise.resolve([]), kbReturns: () => Promise.resolve([]), kbAlarms: () => Promise.resolve([]),
    kbPacks: () => Promise.resolve(PACKS), kbReturnsWeekly: () => Promise.resolve([]), kbSourceSummary: () => Promise.resolve([]),
    kbBatchScreen: () => Promise.resolve({ items: [] }) });
  let c = await render("/kb/sources");
  expect(c.querySelector('[aria-label="下发包"]')).toBeNull();
  expect(c.querySelector('[aria-label="初筛"]')).toBeTruthy();
  act(() => root.unmount()); el.remove(); root = null;
  c = await render("/kb/sources#packs");
  expect(c.querySelector('[aria-label="下发包"]')).toBeTruthy();
  expect(c.querySelector('[aria-label="初筛"]')).toBeNull();
  expect(c.querySelector('[aria-label="采集量近 8 周"]')).toBeNull();
});
