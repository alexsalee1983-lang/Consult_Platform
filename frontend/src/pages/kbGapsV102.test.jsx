// 六期 #2566（总成 v3.7 6.3、附录 H.1；演示 v10.2 gap）：缺口与补齐——默认筛选按角色、“要人做”“Agent 在补（只看）”、
// 排序 人做 → 待认可 → 等投料 → Agent（同组按 章数 × 项目数、再按到期）、“影响”列、置顶“先补这条”、每行一个动作按钮、?hl= 高亮、趋势“预计”。只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
const who = { roles: ["project_lead"] };
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: who.roles } }),
}));

const { default: KbGaps, gapOrder, gapWait } = await import("./KbGaps.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><KbGaps /></MemoryRouter>); });
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = null; for (const k in stub) delete stub[k]; who.roles = ["project_lead"]; });
const CHIP = '[aria-label="类别"] button[aria-pressed]', CHIP_ON = '[aria-label="类别"] button[aria-pressed="true"]';
const texts = (c, sel) => [...c.querySelectorAll(sel)].map((x) => x.textContent.trim());
const ids = (c) => texts(c, '[aria-label="缺口列表"] tbody td.mono');

const G = { key: "slot:SOC:x", layer: "实践", what: ["SOC.IR.03.01"], cell: "SOC:IRM", who: "vx_a", waited_days: 2,
  demand: 1, need_by: "2099-12-20", chapters: 1, remaining: 0, sort: 1, origin_label: "每日对账", status_label: "不能写" };
const BOARD = {
  filter: {}, kpis: { open: 9, human: 4, pending: 1, done_week: 3, avg_days: 4.2 },
  flow: { pool: 9, agent: 2, collecting: 1, other: 1, human: 4, review: 0, done_week: 3 },
  rows: [
    { ...G, id: 11, fix: "手动下载", wait_key: "feed", chapters: 4, projects: 2 },
    { ...G, id: 12, fix: "萃取题", wait_key: "person", chapters: 1, projects: 1, need_by: "2020-01-01" },
    { ...G, id: 13, fix: "萃取题", wait_key: "person", chapters: 2, projects: 3, who: "u1" },
    { ...G, id: 14, fix: "采集", wait_key: "agent", chapters: 3, projects: 1 },
  ],
  pending_rows: [{ ...G, id: 15, fix: "萃取题", endorse_pending: true, status_label: "勉强", chapters: 9, projects: 9 }],
  agent_rows: [{ ...G, id: 16, fix: "Agent 起草", wait_key: "agent", how: "已找到候选 2 条" }],
  options: { products: [], industries: [], regions: [] },
  trend: { points: [{ date: "2026-12-01", rate: 60 }, { date: "2026-12-08", rate: 66 }], target: 70, eta: "2027-01-20" },
};

test("AC-v102-09 AC-v102-16 排序键：人做 → 待认可 → 等投料 → Agent，同组按 章数 × 项目数、再按到期", () => {
  const rows = [...BOARD.rows, ...BOARD.pending_rows, ...BOARD.agent_rows];
  expect(rows.map(gapWait)).toEqual(["feed", "person", "person", "agent", "approve", "agent"]);
  expect([...rows].sort(gapOrder).map((r) => r.id)).toEqual([13, 12, 15, 11, 14, 16]);
  // 缺 projects 时退回 demand（后端未补字段前）
  expect([{ id: 1, chapters: 2, demand: 1 }, { id: 2, chapters: 1, demand: 3 }].sort(gapOrder).map((r) => r.id)).toEqual([2, 1]);
});

test("AC-v102-14 业务负责人默认“要人做”：不列 Agent 在补的，排第一的标“先补这条”，影响列与逾期", async () => {
  stub.kbGapBoard = () => Promise.resolve(BOARD);
  const c = await render("/kb/gaps");
  const on = c.querySelector(CHIP_ON);
  expect(on.textContent).toMatch(/^要人做 4$/);
  expect(ids(c)).toEqual(["13", "12", "15", "11"]);
  const first = c.querySelector('[aria-label="缺口列表"] tbody tr');
  expect(first.textContent).toContain("先补这条");
  expect(c.querySelectorAll(".first-tag").length).toBe(1);
  const ths = texts(c, '[aria-label="缺口列表"] th');
  expect(ths).toEqual(expect.arrayContaining(["编号", "缺口 · 怎么来的", "影响", "域 · 层", "状态", "来源", "卡在"]));
  for (const t of ["补法", "为谁急", "补完解锁"]) expect(ths).not.toContain(t);
  expect(first.textContent).toContain("解锁 2 章 · 3 个项目要用");
  const r12 = [...c.querySelectorAll('[aria-label="缺口列表"] tbody tr')][1];
  expect(r12.querySelector(".tx-r").textContent).toBe("逾期");
  // 每行一个动作按钮
  for (const tr of c.querySelectorAll('[aria-label="缺口列表"] tbody tr')) expect(tr.querySelectorAll("button").length).toBe(1);
  expect(texts(c, "button")).not.toContain("去处理");
});

test("AC-v102-15 芯片一排：与我相关 / 要人做 / 全部 / Agent 在补（只看）/ 卡在人身上 / 待认可 / 本体变更 / 等投料，切换写进地址", async () => {
  stub.kbGapBoard = () => Promise.resolve(BOARD);
  const c = await render("/kb/gaps");
  const chips = texts(c, CHIP).map((t) => t.replace(/ \d+$/, ""));
  expect(chips).toEqual(["与我相关", "要人做", "全部", "Agent 在补（只看）", "卡在人身上", "待认可", "本体变更", "等投料"]);
  const chip = (l) => [...c.querySelectorAll(CHIP)].find((b) => b.textContent.startsWith(l));
  expect(chip("Agent 在补（只看）").textContent).toBe("Agent 在补（只看） 2");
  await act(async () => chip("Agent 在补（只看）").click());
  expect(ids(c)).toEqual(["14", "16"]);
  // 只读：不可勾选，唯一按钮是“看进度”
  expect(c.querySelector('[aria-label="缺口列表"] input[type="checkbox"]')).toBeNull();
  expect(texts(c, '[aria-label="缺口列表"] tbody button')).toEqual(["看进度", "看进度"]);
  await act(async () => chip("全部").click());
  expect(ids(c)).toEqual(["13", "12", "15", "11", "14", "16"]);
  await act(async () => chip("卡在人身上").click());
  expect(ids(c)).toEqual(["13", "12"]);
  await act(async () => chip("等投料").click());
  expect(ids(c)).toEqual(["11"]);
});

test("AC-v102-13 知识专家、知识管理员默认“与我相关”", async () => {
  stub.kbGapBoard = () => Promise.resolve(BOARD);
  who.roles = ["knowledge_admin"];
  const c = await render("/kb/gaps");
  expect(c.querySelector(CHIP_ON).textContent).toMatch(/^与我相关/);
  expect(ids(c)).toEqual(["13"]);
});

test("?hl= 从健康总览“先补这几格”跳来：在完整列表里高亮那一行", async () => {
  stub.kbGapBoard = () => Promise.resolve(BOARD);
  who.roles = ["knowledge_admin"];
  const c = await render("/kb/gaps?hl=11");
  expect(c.querySelector(CHIP_ON).textContent).toMatch(/^要人做/);
  expect(ids(c)).toEqual(["13", "12", "15", "11"]);
  const hl = c.querySelector('[aria-label="缺口列表"] tbody tr.on');
  expect(hl.querySelector("td.mono").textContent).toBe("11");
});

test("可写率累积线：虚线标“预计”", async () => {
  stub.kbGapBoard = () => Promise.resolve(BOARD);
  const c = await render("/kb/gaps");
  expect(c.querySelector('[data-testid="eta-line"]')).toBeTruthy();
  expect(texts(c, '[aria-label="可写率趋势"] svg text')).toContain("预计");
});

// issue 2584：快照不够时累积线留 data-ch 槽位（版面门禁比版面不比数据）
test("可写率累积线数据不足：仍留 line 槽位并说明", async () => {
  Object.assign(stub, { kbGapBoard: () => Promise.resolve({ ...BOARD, trend: { points: [], target: 70 } }) });
  const c = await render("/kb/gaps");
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const slot = c.querySelector("[aria-label='可写率趋势'] [data-ch='line']");
  expect(slot?.textContent).toContain("暂无趋势");
});
