// 六期 A138（#990）缺口与补齐页：顶部四数、流向、可写率虚线、卡在人身上清单（解锁说明、去处理）、按格只显示该格、
// 类别筛选（待挂载池 / 本体变更 / 知识审批）、旧入口 ?pool=1 改道、专家默认“与我相关”、顾问与项目经理不看。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["project_lead"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles } }),
}));

const { default: KbGaps, trendGeometry, unlockText } = await import("./KbGaps.jsx");
const { default: KbHealth } = await import("./KbHealth.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path = "/kb/gaps") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["project_lead"]; });

const ROWS = [
  { id: 1, key: "slot:SOC:x", need: "条目", layer: "实践", what: ["SOC.IR.03.01"], cell: "SOC:IRM", fix: "萃取题", who: "vx_a",
    waited_days: 9, demand: 2, need_by: "2026-12-20", chapters: 1, remaining: 1, sort: 6 },
  { id: 2, key: "GB/T 0000", need: "标准", layer: "依据", what: [], cell: "SOC:GOV", fix: "来源确认", who: "知识管理员",
    waited_days: 2, demand: 0, need_by: null, chapters: 2, remaining: 0, sort: 2 },
];
const BOARD = {
  filter: {}, kpis: { open: 7, human: 2, done_week: 3, avg_days: 4.2 },
  flow: { pool: 7, agent: 4, collecting: 3, other: 1, human: 2, review: 1, done_week: 3 },
  rows: ROWS, options: { products: ["IRE", "SOC"], industries: ["银行"], regions: ["中国大陆"] },
  trend: { points: [{ date: "2026-11-27", rate: 52 }, { date: "2026-12-08", rate: 58 }], eta: "2 月中旬～2 月下旬", target: 70 },
};

function Where() {
  const l = useLocation();
  return <div aria-label="当前地址">{decodeURIComponent(l.pathname + l.search)}</div>;
}

test("顶部四数、流向、虚线预计与卡在人身上清单", async () => {
  const board = vi.fn(() => Promise.resolve(BOARD));
  Object.assign(stub, { kbGapBoard: board });
  const c = await render(<KbGaps />);
  const k = c.querySelector('[aria-label="缺口四数"]').textContent;
  expect(k).toContain("7未补缺口");
  expect(k).toContain("2卡在人身上");
  expect(k).toContain("3本周补齐");
  expect(k).toContain("4.2 天平均补齐时长");
  expect(c.querySelector('[aria-label="缺口流向"]').textContent).toContain("Agent 自动补");
  expect(c.querySelector('[data-testid="eta-line"]')).not.toBeNull();
  expect(c.textContent).toContain("预计 2 月中旬～2 月下旬 达标");
  const t = c.querySelector('[aria-label="缺口列表"]').textContent;
  expect(t).toContain("离解锁还差 1 项");
  expect(t).toContain("解锁 1 章 · 2 个项目要用");
  expect(t).toContain("逾期");
  expect(t).toContain("截止 12-20 · 等了 9 天");
  expect(c.textContent).toContain("要人做 2 个");
  expect(c.querySelector(".first-tag").textContent).toBe("先补这条");
  expect([...c.querySelectorAll('[aria-label="缺口列表"] a')].map((x) => x.getAttribute("href")).filter((h) => h.startsWith("/tasks")))
    .toEqual([]);    // 工作项1150 D25：不再跳我的任务，清单内处理（依据层“去补”到来源与采集，#1790 AC-gap-03）
  expect(board).toHaveBeenCalledWith({});                       // 默认全部产品
  // issue 2617（v10.2）：无筛选下拉、无保存视图条，组合没设时不出组合芯片
  expect(c.querySelector('select[aria-label="产品"]')).toBeNull();
  expect(c.querySelector('[aria-label="保存视图"]')).toBeNull();
  expect(c.querySelector(".u-chip.o")).toBeNull();
  expect(c.querySelector('[aria-label="状态条"]').textContent).toContain("未补 7 · 卡在人身上 2");
  expect([...c.querySelectorAll(".cap")].map((x) => x.textContent)).toEqual(expect.arrayContaining(["进展汇总 · 只读", "工作区"]));
  expect(c.textContent).not.toMatch(/近期可写率|商机|⛔|够写|有短板|把握不大|够不够|D[1-8]/);
});

test("健康总览点格进来只显示该格，筛选整页联动", async () => {
  const board = vi.fn(() => Promise.resolve({ ...BOARD, rows: [ROWS[1]] }));
  Object.assign(stub, { kbGapBoard: board });
  const c = await render(<KbGaps />, "/kb/gaps?industry=银行&cell=SOC:GOV");
  expect(board).toHaveBeenCalledWith({ industry: "银行", cell: "SOC:GOV" });
  expect(c.textContent).toContain("SOC × GOV 要人做 1 个");
  expect(c.textContent).toContain("只看 SOC × GOV");
});

test("总成 6.8 A1：准备度卡“去补齐”带 ?gap= 进来只显示那一条；不在人手清单时说明去向", async () => {
  Object.assign(stub, { kbGapBoard: vi.fn(() => Promise.resolve(BOARD)) });
  const c = await render(<KbGaps />, "/kb/gaps?gap=2&scope=all");
  expect(c.textContent).toContain("只看缺口 #2");
  expect(c.textContent).toContain("缺口 #2");
  expect(c.textContent).not.toContain("SOC.IR.03.01");
  act(() => { root.unmount(); }); el.remove();
  const d = await render(<KbGaps />, "/kb/gaps?gap=99&scope=all");
  expect(d.textContent).toContain("缺口 #99 不在清单里：已补齐或不在当前筛选范围。");
});

test("类别：知识审批只留来源确认、手动下载；待挂载池与本体变更取池接口", async () => {
  roles = ["knowledge_admin"];
  const pool = vi.fn(() => Promise.resolve({ pool: { count: 1, oldest: "2026-11-20T00:00:00" },
    entries: [{ version_id: 9, doc_id: "KB-1", product: "SOC", title: "值班交接要求", candidates: ["SOC.OPS.02"] }],
    cards: [{ ref_id: 5, title: "本体变更：SOC.IR.03 下新增检查点（3 条待挂）", reason: "3 条挂不上", mapping: [], titles: [] }] }));
  Object.assign(stub, { kbGapBoard: () => Promise.resolve(BOARD), kbLinkPool: pool });
  let c = await render(<KbGaps />, "/kb/gaps?kind=rev");
  expect(c.textContent).toContain("知识审批 1 个");
  expect(c.querySelector('[aria-label="缺口列表"]').textContent).not.toContain("萃取题");
  act(() => root.unmount()); el.remove();
  c = await render(<KbGaps />, "/kb/gaps?kind=pool");
  expect(c.querySelector('[aria-label="待挂载池"]').textContent).toContain("值班交接要求");
  act(() => root.unmount()); el.remove();
  c = await render(<KbGaps />, "/kb/gaps?kind=onto");
  expect(c.textContent).toContain("本体变更：SOC.IR.03 下新增检查点");
  expect(c.textContent).toContain("等知识专家认可");             // 知识管理员不能认可
});

test("AC-kact-04：工作项 1238：专家认可的本体变更由知识管理员核对，作者本人不能自审", async () => {
  roles = ["knowledge_admin"];
  const check = vi.fn(() => Promise.resolve({ ok: true }));
  const pool = vi.fn(() => Promise.resolve({ pool: { count: 0, oldest: null }, entries: [], cards: [],
    checks: [{ checkpoint: "SOC.IR.03.C1", control: "SOC.IR.03", product: "SOC", author: "expert1", objective: "值班交接有记录" },
      { checkpoint: "SOC.IR.03.C2", control: "SOC.IR.03", product: "SOC", author: "u1", objective: "复盘按期" }] }));
  Object.assign(stub, { kbGapBoard: () => Promise.resolve(BOARD), kbLinkPool: pool, kbCheckOntologyChange: check });
  const c = await render(<KbGaps />, "/kb/gaps?kind=onto");
  const t = c.querySelector('[aria-label="待核对的本体变更"]');
  expect(t.textContent).toContain("SOC.IR.03.C1");
  expect(t.textContent).toContain("值班交接有记录");
  expect(t.textContent).toContain("作者不能自审");
  const pass = [...t.querySelectorAll("button")].filter((b) => b.textContent === "核对通过");
  expect(pass).toHaveLength(1);
  await act(async () => pass[0].click());
  expect(check).toHaveBeenCalledWith("SOC.IR.03.C1", true);
});

test("知识专家默认“与我相关”，可切全部", async () => {
  roles = ["knowledge_expert"];
  const board = vi.fn(() => Promise.resolve(BOARD));
  Object.assign(stub, { kbGapBoard: board });
  const c = await render(<KbGaps />);
  expect(board).toHaveBeenLastCalledWith({ mine: 1 });
  expect(c.textContent).toContain("与我相关 2 个");
  await act(async () => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith("全部 ")).click());
  expect(board).toHaveBeenLastCalledWith({});
});

test("顾问、项目经理不看缺口与补齐", async () => {
  roles = ["consultant"];
  const board = vi.fn(() => Promise.resolve(BOARD));
  Object.assign(stub, { kbGapBoard: board });
  const c = await render(<KbGaps />);
  expect(board).not.toHaveBeenCalled();
  expect(c.textContent).toContain("缺口与补齐只给业务负责人、知识管理员、知识专家");
});

test("旧待挂载池入口 ?pool=1 改道到缺口与补齐的待挂载池类别", async () => {
  roles = ["knowledge_admin"];
  const c = await render(<Routes><Route path="/kb/health" element={<KbHealth />} /><Route path="/kb/gaps" element={<Where />} /></Routes>,
    "/kb/health?pool=1");
  expect(c.querySelector('[aria-label="当前地址"]').textContent).toBe("/kb/gaps?kind=pool");
});

test("解锁说明与趋势几何", () => {
  expect(unlockText({ remaining: 2, chapters: 3 })).toBe("离解锁还差 2 项");
  expect(unlockText({ remaining: 0, chapters: 3 })).toBe("补完解锁 3 章");
  const g = trendGeometry({ points: [{ rate: 50 }, { rate: 60 }], target: 70 });
  expect(g.dashed).toBe("");                                    // 没有预计区间就不画虚线
  expect(trendGeometry({ points: [{ rate: 50 }, { rate: 60 }], target: 70, eta: "2 月中旬" }).dashed).not.toBe("");
});

// 每行一个动作按钮（补经验 / 认可 / 需求定义 / 去投料 / 看进度 / 看）；按所在行的编号取
const goBtn = (c, id) => [...c.querySelectorAll('[aria-label="缺口列表"] tbody tr')]
  .find((r) => r.querySelector("td.mono")?.textContent === String(id))?.querySelector("button.pri");

test("工作项1150 D25：来源确认在清单内由知识管理员直接确认，处理完重取清单", async () => {
  roles = ["knowledge_admin"];
  const board = vi.fn(() => Promise.resolve(BOARD));
  const decide = vi.fn(() => Promise.resolve({ decided: 1 }));
  Object.assign(stub, { kbGapBoard: board, kbConfirmDecide: decide });
  const c = await render(<KbGaps />);
  await act(async () => goBtn(c, 2).click());
  const row = c.querySelector('[aria-label="处理 2"]');
  expect(row.textContent).toContain("GB/T 0000");
  const ok = [...row.querySelectorAll("button")].find((b) => b.textContent === "确认来源");
  await act(async () => ok.click());
  expect(decide).toHaveBeenCalledWith([2], "approve");
  expect(board).toHaveBeenCalledTimes(2);
  expect(c.querySelector('[aria-label="处理 2"]')).toBeNull();
});

test("工作项1150 D25：萃取题派给本人可在清单内转给下一位、去投料箱回答；负责人看来源确认只见等待说明", async () => {
  roles = ["knowledge_expert"];
  const pass = vi.fn(() => Promise.resolve({ ok: true }));
  Object.assign(stub, { kbGapBoard: vi.fn(() => Promise.resolve({ ...BOARD, rows: [{ ...ROWS[0], who: "u1" }, ROWS[1]] })),
    kbGapPass: pass });
  const c = await render(<KbGaps />);
  await act(async () => goBtn(c, 1).click());
  const row = c.querySelector('[aria-label="处理 1"]');
  expect(row.querySelector("a").getAttribute("href")).toBe("/kb/intake?gap=1");
  await act(async () => [...row.querySelectorAll("button")].find((b) => b.textContent.includes("转给下一位")).click());
  expect(pass).toHaveBeenCalledWith(1);
  act(() => root.unmount()); el.remove();
  roles = ["project_lead"];
  Object.assign(stub, { kbGapBoard: vi.fn(() => Promise.resolve(BOARD)) });
  const c2 = await render(<KbGaps />);
  await act(async () => goBtn(c2, 2).click());
  const r2 = c2.querySelector('[aria-label="处理 2"]');
  expect(r2.textContent).toContain("等知识管理员确认来源");
  expect(r2.querySelector("button")).toBeNull();
});

test("工作项1150 D24：归档候选类别（任务卡入口 ?kind=archive）知识管理员勾选按批归档；负责人看不到该类别", async () => {
  roles = ["knowledge_admin"];
  const items = [{ doc_id: "KB-SOC-0001", title: "旧做法甲", layer: "实践", citations: 0, last_cited: null },
    { doc_id: "KB-SOC-0002", title: "旧做法乙", layer: "实践", citations: 3, last_cited: "2026-01-02T00:00:00" }];
  const cands = vi.fn(() => Promise.resolve({ days: 180, items }));
  const arch = vi.fn(() => Promise.resolve({ archived: ["KB-SOC-0001"], skipped: [] }));
  Object.assign(stub, { kbGapBoard: vi.fn(() => Promise.resolve(BOARD)), kbArchiveCandidates: cands, kbArchive: arch });
  const c = await render(<KbGaps />, "/kb/gaps?kind=archive");
  const t = c.querySelector('[aria-label="归档候选"]');
  expect(t.textContent).toContain("从未被引用");
  expect(t.textContent).toContain("2026-01-02");
  await act(async () => t.querySelector('input[aria-label="选 KB-SOC-0001"]').click());
  await act(async () => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith("确认归档所选")).click());
  expect(arch).toHaveBeenCalledWith(["KB-SOC-0001"]);
  expect(c.textContent).toContain("已归档 1 条");
  expect(cands).toHaveBeenCalledTimes(2);
  act(() => root.unmount()); el.remove();
  roles = ["project_lead"];
  const c2 = await render(<KbGaps />);
  expect([...c2.querySelectorAll('[role="tab"]')].map((b) => b.textContent)).not.toContain("归档候选");
});

test("A200（issue 1444）：知识管理员勾选“来源确认”批量确认，一次调用只带来源确认的编号；手动下载不可勾；可存视图", async () => {
  roles = ["knowledge_admin"];
  const decide = vi.fn(() => Promise.resolve({}));
  const rows = [...ROWS, { ...ROWS[1], id: 3, key: "GB/T 0001" }, { ...ROWS[1], id: 4, fix: "手动下载" }];
  Object.assign(stub, { kbGapBoard: vi.fn(() => Promise.resolve({ ...BOARD, rows })), kbConfirmDecide: decide });
  const c = await render(<KbGaps />, "/kb/gaps?wait=human");
  expect(c.querySelector('[aria-label="选择缺口 4"]')).toBeNull();   // 手动下载不可勾
  await act(async () => { c.querySelector('[aria-label="全选可批量处理的"]').click(); });
  expect(c.querySelector('[aria-label="批量操作"]').textContent).toContain("已选 3 项");   // 萃取题 1 + 来源确认 2
  const btn = [...c.querySelectorAll("button")].find((b) => b.textContent === "批量确认来源");
  await act(async () => { btn.click(); });
  expect(decide).toHaveBeenCalledWith([2, 3], "approve");
});

const click = async (c, text) => {
  const b = [...c.querySelectorAll("button")].find((x) => x.textContent === text);
  expect(b, text).toBeTruthy();
  await act(async () => { b.click(); });
};
const type = async (node, v) => {
  const proto = node.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  await act(async () => {
    Object.getOwnPropertyDescriptor(proto, "value").set.call(node, v);
    node.dispatchEvent(new Event("input", { bubbles: true }));
  });
};

test("issue 1689 批量转派：萃取题勾选后选人转派，一次调用带编号和转给谁", async () => {
  roles = ["knowledge_admin"];
  const batch = vi.fn(() => Promise.resolve({ done: [1], skipped: [] }));
  Object.assign(stub, { kbGapBoard: vi.fn(() => Promise.resolve(BOARD)), kbGapBatch: batch,
    kbGapAssignees: vi.fn(() => Promise.resolve({ people: [{ username: "zj1", name: "陈岩", roles: ["知识专家"] }] })) });
  const c = await render(<KbGaps />, "/kb/gaps?wait=human");
  await act(async () => { c.querySelector('[aria-label="选择缺口 1"]').click(); });
  expect(c.querySelector('[aria-label="批量操作"]').textContent).not.toContain("批量确认来源");   // 没选来源确认
  await click(c, "批量转派（1）");
  expect(c.querySelector('[aria-label="转给"]').textContent).toContain("陈岩 · 知识专家");
  await click(c, "转派");
  expect(batch).toHaveBeenCalledWith([1], "reassign", { to: "zj1", reason: "" });
});

test("issue 1689 批量退回：要写一句理由才能退回", async () => {
  roles = ["knowledge_admin"];
  const batch = vi.fn(() => Promise.resolve({ done: [1], skipped: [] }));
  Object.assign(stub, { kbGapBoard: vi.fn(() => Promise.resolve(BOARD)), kbGapBatch: batch });
  const c = await render(<KbGaps />, "/kb/gaps?wait=human");
  await act(async () => { c.querySelector('[aria-label="选择缺口 1"]').click(); });
  await click(c, "批量退回（1）");
  const ok = [...c.querySelectorAll("button")].find((x) => x.textContent === "退回");
  expect(ok.disabled).toBe(true);
  await type(c.querySelector('[aria-label="一句理由"]'), "问法不对，先补需求定义");
  await click(c, "退回");
  expect(batch).toHaveBeenCalledWith([1], "return", { reason: "问法不对，先补需求定义" });
});

test("issue 1689 需求定义：知识管理员在萃取题行写写法要求、选评分标准后定义；来源确认行没有", async () => {
  roles = ["knowledge_admin"];
  const define = vi.fn(() => Promise.resolve({ id: 1, route: "draft", fix: "Agent 起草" }));
  Object.assign(stub, { kbGapBoard: vi.fn(() => Promise.resolve(BOARD)), kbGapDefine: define });
  const c = await render(<KbGaps />, "/kb/gaps?wait=human");
  await act(async () => { goBtn(c, 2).click(); });              // 来源确认行
  expect(c.querySelector('[aria-label="需求定义 2"]')).toBeNull();
  await act(async () => { goBtn(c, 1).click(); });
  const box = c.querySelector('[aria-label="需求定义 1"]');
  expect(box.textContent).toContain("SOC × IRM");
  await type(box.querySelector("textarea"), "给出改造前准备的 5 个步骤");
  await act(async () => {
    const s = box.querySelector("select");
    s.value = "inherit";
    s.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await click(box, "定义");
  expect(define).toHaveBeenCalledWith(1, "给出改造前准备的 5 个步骤", "inherit");
});

test("A200：业务负责人看不到批量勾选列", async () => {
  Object.assign(stub, { kbGapBoard: vi.fn(() => Promise.resolve(BOARD)) });
  const c = await render(<KbGaps />);
  expect(c.querySelector('[aria-label="全选可批量处理的"]')).toBeNull();
  expect(c.querySelector('[aria-label="缺口列表"] thead th').textContent).toContain("编号");
});

// ---- issue 1788：总成附录 F.10 示范三（AC-gap-*）；AC-gap-01 的卡片渲染在 kbPending.test.jsx ----
test("AC-gap-05：选 30 条缺口批量转派——不出二次确认（≤50），结果“成功 N · 失败 N”按实际处理数", async () => {
  roles = ["knowledge_admin"];
  const many = Array.from({ length: 30 }, (_, i) => ({ ...ROWS[0], id: 100 + i }));
  const batch = vi.fn((ids) => Promise.resolve({ done: ids.slice(0, 28), skipped: ids.slice(28) }));
  Object.assign(stub, { kbGapBoard: vi.fn(() => Promise.resolve({ ...BOARD, rows: many })), kbGapBatch: batch,
    kbGapAssignees: vi.fn(() => Promise.resolve({ people: [{ username: "zj1", name: "陈岩", roles: ["知识专家"] }] })) });
  const c = await render(<KbGaps />, "/kb/gaps?wait=human");
  await act(async () => { c.querySelector('[aria-label="全选可批量处理的"]').click(); });
  await click(c, "批量转派（30）");
  await click(c, "转派");
  expect(document.querySelector('[role="dialog"]')).toBeNull();          // ≤50 不弹二次确认
  expect(batch).toHaveBeenCalledTimes(1);
  expect(batch.mock.calls[0][0]).toHaveLength(30);
  expect(c.querySelector('[aria-label="批量操作"]').textContent).toContain("批量转派：成功 28 · 失败 2");
});

test("AC-gap-06：顾问访问缺口与补齐 → 无权限页，带回首页链接，不取数", async () => {
  roles = ["consultant"];
  const board = vi.fn(() => Promise.resolve(BOARD));
  Object.assign(stub, { kbGapBoard: board });
  const c = await render(<KbGaps />);
  expect(board).not.toHaveBeenCalled();
  const box = c.querySelector('[aria-label="无权限"]');
  expect(box).toBeTruthy();
  expect([...box.querySelectorAll("a")].some((a) => a.textContent === "回首页")).toBe(true);
});

test("2224 号：无参数按业务负责人定的默认组合筛，下拉标“默认”，可明确选全部（地址写空值）", async () => {
  const board = vi.fn(() => Promise.resolve({ ...BOARD, default: { product: "SOC", industry: "银行", region: "" } }));
  Object.assign(stub, { kbGapBoard: board });
  const c = await render(<><KbGaps /><Where /></>);
  expect(board).toHaveBeenCalledWith({});
  // issue 2617：筛选下拉并进芯片那一排——默认组合作芯片显示（地域没设不写），“清除”= 明确选全部（地址写空值）
  expect(c.querySelector('select[aria-label="产品"]')).toBeNull();
  expect(c.querySelector(".u-chip.o").textContent).toBe("组合 SOC × 银行");
  const clear = c.querySelector(".u-chip.o").nextElementSibling;
  await act(async () => { clear.click(); });
  expect(c.querySelector('[aria-label="当前地址"]').textContent).toBe("/kb/gaps?product=&industry=");
  expect(board).toHaveBeenLastCalledWith({ product: "", industry: "" });
  expect(c.querySelector(".u-chip.o")).toBeNull();
});
