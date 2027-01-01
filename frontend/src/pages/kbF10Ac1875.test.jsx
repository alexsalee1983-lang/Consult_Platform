// issue 1875（总成附录 F.10 续第六批）：6.10 知识中心动作表的前端验收用例。其余行的测试名见总成 6.10 验收表。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["knowledge_admin"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles } }),
}));

const { default: KbGaps } = await import("./KbGaps.jsx");
const { fillLink } = await import("../gate0.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path = "/kb/gaps") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = null; for (const k in stub) delete stub[k]; roles = ["knowledge_admin"]; });

const ROWS = [
  { id: 1, key: "slot:SOC:x", need: "条目", layer: "实践", what: ["SOC.IR.03.01"], cell: "SOC:IRM", fix: "萃取题", who: "vx_a",
    waited_days: 9, demand: 2, need_by: "2026-12-20", chapters: 1, remaining: 1, sort: 6 },
];
const BOARD = {
  filter: {}, kpis: { open: 1, human: 1, done_week: 0, avg_days: 1 },
  flow: { pool: 1, agent: 0, collecting: 0, other: 0, human: 1, review: 0, done_week: 0 },
  rows: ROWS, options: { products: ["SOC"], industries: ["银行"], regions: ["中国大陆"] },
};

test("AC-kact-01 项目全景“去补齐”：项目成员 → 投料箱预填挂载位置；知识专家、知识管理员 → 缺口与补齐该缺口行", () => {
  const card = { gapId: 7, name: "第 3 章 监测" };
  expect(fillLink(card, { roles: ["consultant"] })).toBe("/kb/intake?gap=7");
  expect(fillLink(card, { roles: ["knowledge_expert"] })).toBe("/kb/gaps?gap=7&scope=all");
  expect(fillLink(card, { roles: ["knowledge_admin"] })).toBe("/kb/gaps?gap=7&scope=all");
  expect(fillLink({ name: "第 3 章 监测" }, { roles: ["consultant"] })).toBe(`/kb/intake?topic=${encodeURIComponent("第 3 章 监测")}`);
});

test("AC-kact-12 缺口与补齐批量条：未选时不出批量条，选中 ≥1 才出（确认 / 退回 / 转派）", async () => {
  Object.assign(stub, { kbGapBoard: vi.fn(() => Promise.resolve(BOARD)) });
  const c = await render(<KbGaps />, "/kb/gaps?wait=human");   // 知识管理员默认“与我相关”，这行派给别人：看“要人做”
  expect(c.querySelector('[aria-label="批量操作"]')).toBeNull();
  await act(async () => { c.querySelector('[aria-label="全选可批量处理的"]').click(); });
  const bar = c.querySelector('[aria-label="批量操作"]');
  expect(bar).not.toBeNull();
  expect(bar.textContent).toContain("批量转派（1）");
  expect(bar.textContent).toContain("批量退回");
});

function Where() { const l = useLocation(); return <output aria-label="地址">{l.pathname + l.search}</output>; }

test("AC-kact-11 缺口与补齐“与我相关 / 全部”写进地址，带地址打开即还原（不写库）", async () => {
  roles = ["knowledge_expert"];
  const board = vi.fn(() => Promise.resolve(BOARD));
  Object.assign(stub, { kbGapBoard: board });
  const c = await render(<><KbGaps /><Where /></>, "/kb/gaps?product=SOC");
  const btn = (t) => [...c.querySelectorAll("button")].find((b) => b.textContent.replace(/\s*\d+$/, "") === t);
  expect(btn("与我相关").getAttribute("aria-pressed")).toBe("true");
  expect(board).toHaveBeenLastCalledWith({ product: "SOC", mine: 1 });
  await act(async () => { btn("全部").click(); });
  expect(c.querySelector('[aria-label="地址"]').textContent).toBe("/kb/gaps?product=SOC&wait=all");
  expect(board).toHaveBeenLastCalledWith({ product: "SOC" });
  expect(btn("全部").getAttribute("aria-pressed")).toBe("true");
});
