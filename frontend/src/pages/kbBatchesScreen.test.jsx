// 六期 #2176（总成 6.5 初筛，走查 B3）：入库批次页签前的初筛例外小表——有例外 / 无例外 / 丢弃只计数；只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: KbBatches } = await import("./KbBatches.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><KbBatches /></MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const SHA = "a".repeat(64);
const ROW = { batch: "RET-GRID-B-01", at: "2026-12-20T02:00:00Z", status: "ok", items: 12, dropped: 4, candidate: 2, pending: 1,
  instruction: 1, candidate_sha256: [SHA, "b".repeat(64)], pending_sha256: [SHA], instruction_sha256: [SHA] };
const EXC = [{ id: "B-RET-GRID-B-01", kind: "screen_candidate", label: "初筛候选", batch: "RET-GRID-B-01", done: false, group: "exc", agent_advice: "核对许可与相关度，随本批入库审核" },
  { id: "V9", kind: "verify_failed", label: "核验失败", batch: "RET-MFG-C-02", version_id: 9, done: false, group: "exc", agent_advice: "补来源后发布" }];
const base = (screen) => Object.assign(stub, {
  kbBatches: () => Promise.resolve([]), kbBatchSources: () => Promise.resolve({ dirs: [], questions: [] }),
  kbIngestExceptions: () => Promise.resolve({ items: EXC }), kbBatchScreen: () => Promise.resolve(screen) });
const box = (c) => c.querySelector('[aria-label="初筛"]');

test("有例外：小表列出批次与三类数，候选点“看候选”把例外清单筛到该批", async () => {
  base({ items: [ROW], dropped: 9 });
  const c = await render();
  const t = box(c);
  expect(t).toBeTruthy();
  const ths = [...t.querySelectorAll("th")].map((x) => x.textContent);
  for (const h of ["回传批次", "候选", "待核对", "含指令性文字", "丢弃"]) expect(ths).toContain(h);
  const cells = [...t.querySelectorAll("tbody td")].map((x) => x.textContent);
  expect(cells.slice(0, 6)).toEqual(["RET-GRID-B-01", "12", "2", "1", "1", "4"]);
  expect(t.compareDocumentPosition(c.querySelector('[aria-label="批次列表"]')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  const exc = () => [...c.querySelectorAll('[aria-label="例外清单"] tbody tr')].map((r) => r.textContent);
  expect(exc().some((x) => x.includes("RET-MFG-C-02"))).toBe(true);
  await act(async () => [...t.querySelectorAll("button")].find((b) => b.textContent === "看候选").click());
  expect(c.textContent).toContain("只看批次 RET-GRID-B-01");
  expect(exc().every((x) => !x.includes("RET-MFG-C-02"))).toBe(true);
  expect(exc().some((x) => x.includes("初筛候选"))).toBe(true);
});

test("无例外：整块不出现", async () => {
  base({ items: [], dropped: 5 });
  const c = await render();
  expect(box(c)).toBeNull();
  expect([...c.querySelectorAll("h2")].map((h) => h.textContent)).not.toContain("初筛");
});

test("丢弃只计数：不列丢弃条目、不显示哈希；无候选的行没有“看候选”", async () => {
  base({ items: [{ ...ROW, candidate: 0, candidate_sha256: [] }], dropped: 9 });
  const c = await render();
  const t = box(c);
  expect(t.textContent).toContain("近 30 天丢弃 9 条（只计数）");
  expect(t.textContent).not.toContain(SHA);
  expect([...t.querySelectorAll("button")].map((b) => b.textContent)).not.toContain("看候选");
  expect(t.querySelectorAll("tbody tr")).toHaveLength(1);
});
