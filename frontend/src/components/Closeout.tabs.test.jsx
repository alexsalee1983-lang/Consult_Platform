// 六期 #1230：收尾四页签（验收 → 复盘 → 归档 → 处置）对齐 54-v4；issue 1334 按底稿：页头一层标题、验收对照表、
// 复盘 ① 计划 vs 实际 + ③ 回访逐项评分、处置清单表；归档包内容；
// 处置取数失败提示；收尾四步只按真实状态推进（issue 1690 下线 54-v4 演示开关，v10 无此控件）。接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "pm1" } }) }));
const { default: Closeout, CLOSE_TABS, closeTab } = await import("./Closeout.jsx");
const { planActual } = await import("./CloseRetro.jsx");
const { disposalStatus } = await import("./Disposal.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { if (root) { act(() => root.unmount()); el.remove(); root = null; } for (const k in stub) delete stub[k]; });

const QS = [["pro", "专业度"], ["usable", "交付件能直接用"], ["comm", "响应与沟通"], ["burden", "对日常工作的打扰"], ["recommend", "是否愿意推荐"]]
  .map(([key, text]) => ({ key, text }));
const RV = { questions: QS, points: [{ key: "training", text: "希望增加宣贯或培训" }], record: null, can_edit: true };
const LIST = { sign_proofs: [], acceptance_proof_missing: true, unsigned: [], open_cards: [], stale_sections: [],
  open_customizations: [], contract: null, retro: null, ready: false, terminated_on: null, terminate_kind: "", paused_on: null,
  retro_summary: {
    cycle: { actual_days: 70, planned_days: 63, delta_days: 7, end_source: "closed", plan_source: "立项" },
    edit_rate: { rate: 0.28, chapters: 12, deliverables: [] }, change_orders: { total: 2, effective: 1 } }, revisit: RV,
  archive: { deliverables_signed: 7, deliverables_total: 8, sign_proofs: 5, exports: 41 } };
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));
function setup(tab, list = LIST) {
  stub.closeout = vi.fn(async () => list);
  stub.members = vi.fn(async () => [{ username: "pm1", project_role: "manager" }]);
  return render(<Closeout p={{ code: "BANK-A", paused_on: null }} onChange={() => {}} tab={tab} />);
}

test("issue 1230 四个页签按 54-v4 顺序，?tab 不认识的回到验收", () => {
  expect(CLOSE_TABS.map(([, n]) => n)).toEqual(["验收", "复盘", "归档", "处置"]);
  expect(closeTab("retro")).toBe("retro");
  expect(closeTab("xx")).toBe("accept");
});

test("issue 1230 验收页签只显示验收，页签导航四项带链接", async () => {
  const c = await setup("accept");
  const nav = c.querySelector('nav[aria-label="收尾页签"]');
  expect([...nav.querySelectorAll("a")].map((a) => a.getAttribute("href"))).toEqual(
    ["/?tab=accept", "/?tab=retro", "/?tab=archive", "/?tab=dispose"]);
  expect(nav.querySelector('[aria-current="page"]').textContent).toBe("验收");
  expect(c.textContent).toContain("验收对照");
  expect(c.textContent).not.toContain("复盘与沉淀");
  expect(c.textContent).toContain("要点卡里还没有验收标准");
});

test("issue 1334 验收页签：页头只一层标题“验收对照”，合同要求出表，按钮“导出验收单”", async () => {
  stub.tickAcceptance = vi.fn(async () => ({}));
  const items = [{ key: "a1", text: "差距分析报告", checked: true }, { key: "a2", text: "制度包不少于 8 份", checked: false }];
  const c = await setup("accept", { ...LIST, acceptance_items: items, acceptance_unchecked: 1 });
  expect([...c.querySelectorAll("h2")].map((h) => h.textContent)).toEqual(["验收对照"]);
  expect(c.querySelectorAll("h3")).toHaveLength(0);
  expect(c.textContent).not.toContain("结项清单");
  const t = c.querySelector('table[aria-label="验收对照表"]');
  expect([...t.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["合同要求", "客户确认"]);
  expect(t.querySelectorAll("tbody tr")).toHaveLength(2);
  expect(btn(c, "导出验收单")).toBeTruthy();
  await act(async () => c.querySelector('input[aria-label="确认：制度包不少于 8 份"]').click());
  expect(stub.tickAcceptance).toHaveBeenCalledWith("BANK-A", "a2", true);
});

test("issue 1334 整页模式（异常处理）仍是“结项清单”分节", async () => {
  const c = await setup(undefined);
  expect(c.querySelector("h2").textContent).toBe("结项清单");
  expect([...c.querySelectorAll("h3")].map((h) => h.textContent)).toEqual(["验收对照", "复盘与沉淀", "归档", "数据处置"]);
});

test("issue 1334 复盘页签：① 计划 vs 实际数字卡 + 回访空态（issue 2012 人日卡与对比线下线），登记回访只传评分与固定要点", async () => {
  stub.revisit = vi.fn(async () => ({}));
  const c = await setup("retro");
  expect([...c.querySelectorAll("h2")].map((h) => h.textContent)).toEqual(["复盘与沉淀"]);
  expect(c.querySelector('[aria-label="计划与实际对比线"]')).toBeNull();      // #2012：人日累积线下线
  expect(c.querySelector('[aria-label="回访雷达"]')).toBeNull();               // 没回访不画雷达
  const pa = c.querySelector('[aria-label="计划 vs 实际"]').textContent;
  expect(pa).not.toContain("人日");
  expect(pa).toContain("70 / 63");
  expect(c.textContent).toContain("还没有回访");
  const sel = c.querySelector('select[aria-label="交付件能直接用"]');
  await act(async () => { sel.value = "4"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  await act(async () => c.querySelector('[aria-label="改进要点"] input[type=checkbox]').click());
  await act(async () => btn(c, "登记回访").click());
  expect(stub.revisit).toHaveBeenCalledWith("BANK-A",
    { scores: { pro: 5, usable: 4, comm: 5, burden: 5 }, recommend: true, points: ["training"] });
});

test("issue 1334 复盘页签：有回访记录逐项列评分；成员不能登记", async () => {
  const rec = { scores: { pro: 5, usable: 4, comm: 4, burden: 4 }, recommend: true, points: ["training"], radar: [100, 80, 80, 80, 100] };
  const c = await setup("retro", { ...LIST, revisit: { ...RV, record: rec, can_edit: false } });
  const li = [...c.querySelectorAll('[aria-label="回访评分"] li')].map((x) => x.textContent);
  expect(li).toEqual(["专业度5", "交付件能直接用4", "响应与沟通4", "对日常工作的打扰4", "是否愿意推荐是"]);
  expect(c.textContent).toContain("希望增加宣贯或培训");
  expect(c.querySelector('[aria-label="登记客户回访"]')).toBeNull();
});

test("issue 1230 归档页签按 54 列出归档包内容与不含项", async () => {
  const c = await setup("archive");
  const t = c.querySelector('[aria-label="归档包内容"]').textContent;
  expect(t).toContain("终版交付件 7 / 8");
  expect(t).toContain("签字页 5 份（确认单、授权书、验收单等");   // issue 910 走查：按 54-v4 归档清单文案
  expect(t).toContain("外发登记 41 条");
  expect(c.textContent).toContain("不含：访谈纪要、客户原始资料、内部记录");
  expect([...c.querySelectorAll("h2")].map((h) => h.textContent)).toEqual(["交付归档包"]);
  expect(c.querySelectorAll("h3")).toHaveLength(0);
});

test("issue 1230 归档页签：没有交付件时空态", async () => {
  const c = await setup("archive", { ...LIST, archive: { deliverables_signed: 0, deliverables_total: 0, sign_proofs: 0, exports: 0 } });
  expect(c.textContent).toContain("还没有可归档的交付件");
});

test("issue 1230 处置页签保留资料删除；收尾顺序取数失败有提示和重试", async () => {
  stub.disposal = vi.fn(async () => { throw new Error("500"); });
  stub.closingDeletion = vi.fn(async () => { throw new Error("500"); });
  const c = await setup("dispose");
  expect(c.textContent).toContain("数据处置");
  expect(c.textContent).toContain("这部分没取到");
  expect(btn(c, "重试")).toBeTruthy();
});

const INV = { items: [
  { key: "documents", name: "客户资料原件与解析结果", count: 146, method: "delete", method_name: "删除（…）" },
  { key: "signed_deliverables", name: "已签字交付件", count: 23, method: "archive", method_name: "按合同归档（…）" },
  { key: "audit", name: "审计日志", count: 90, method: "retain", method_name: "保留（…）" }],
  confirmed: null, retention: { deletion_due_on: "2027-03-26" }, deletion: null, archived: false };

test("issue 1334 处置页签：处置清单表四列，确认清单须勾声明 + 输代号，按钮“生成数据处置确认书”", async () => {
  stub.disposal = vi.fn(async () => INV);
  stub.disposalConfirm = vi.fn(async () => ({}));
  const c = await setup("dispose");
  expect([...c.querySelectorAll("h2")].map((h) => h.textContent)).toEqual(["数据处置"]);
  const t = c.querySelector('table[aria-label="处置清单表"]');
  expect([...t.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["客户资料", "数量", "处置方式", "状态"]);
  expect([...t.querySelectorAll("tbody tr")][0].textContent).toBe("客户资料原件与解析结果146删除03-26 到期");
  expect(btn(c, "生成数据处置确认书")).toBeTruthy();
  await act(async () => btn(c, "确认处置清单").click());
  expect(btn(c, "确认").disabled).toBe(true);
  const code = c.querySelector('input[aria-label="项目代号"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(code, "BANK-A");
    code.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => c.querySelector('input[aria-label="确认声明"]').click());
  await act(async () => btn(c, "确认").click());
  expect(stub.disposalConfirm).toHaveBeenCalledWith("BANK-A", "BANK-A");
});

test("issue 1690 收尾无演示开关：四步只按真实状态推进", async () => {
  stub.startClosingDeletion = vi.fn();
  stub.closingDeletion = vi.fn(async () => ({ ready: false, blocked_reason: "验收未完成", request: null, chain: [],
    steps: [{ name: "验收", done: false }, { name: "复盘", done: false }, { name: "归档", done: false }] }));
  const c = await setup("accept");
  expect(c.textContent).not.toContain("演示：");
  expect(c.textContent).not.toContain("演示不做真实删除");
  expect([...c.querySelectorAll('[aria-label="收尾顺序"] input[type="checkbox"]')]).toEqual([]);
  expect([...c.querySelectorAll("button")].some((x) => /^完成(验收|复盘|归档)$/.test(x.textContent))).toBe(false);
  expect(c.textContent).toContain("验收未完成");
  expect(btn(c, "发起资料删除").disabled).toBe(true);
  expect(stub.startClosingDeletion).not.toHaveBeenCalled();
});

test("issue 2425 复盘补返工轮次、回流时效：有数出数，缺数或非数写暂无，不出 undefined/NaN", () => {
  const base = { change_orders: { total: 1, effective: 1 } };
  const pick = (cards, cap) => cards.find((k) => k.cap === cap);
  // 后端还没给两个字段：照样出卡，写暂无
  let cards = planActual(base);
  expect(pick(cards, "返工轮次").num).toBe("暂无");
  expect(pick(cards, "回流时效").num).toBe("暂无");
  // 有数：返工轮次每份材料平均、回流时效天（会后到提交），一位小数
  cards = planActual({ ...base, rework: { avg_rounds: 1.43, materials: 7 }, backflow: { avg_days: 0.6, count: 3 } });
  expect(pick(cards, "返工轮次")).toEqual({ cap: "返工轮次", num: "1.4", sub: "每份材料平均 · 共 7 份" });
  expect(pick(cards, "回流时效")).toEqual({ cap: "回流时效", num: "0.6 天", sub: "会后到提交 · 共 3 次" });
  // 字段在但为空或非数
  cards = planActual({ ...base, rework: { avg_rounds: null, materials: 0 }, backflow: { avg_days: "x", count: 0 } });
  expect(pick(cards, "返工轮次").num).toBe("暂无");
  expect(pick(cards, "回流时效").num).toBe("暂无");
  expect(JSON.stringify(cards)).not.toMatch(/undefined|NaN/);
});

test("issue 1334 纯函数：计划 vs 实际卡、处置状态", () => {
  expect(planActual(null)).toEqual([]);
  // #2012 人日下线：老接口带 mandays 也不出人日卡
  expect(planActual({ mandays: { base: 96, changes: 6, weeks: 12, actual: [0, 50, 102] } })).toEqual([]);
  expect(disposalStatus(INV.items[2], INV)).toEqual(["保留", "c-n"]);
  expect(disposalStatus(INV.items[1], { ...INV, archived: true })[0]).toBe("已归档");
  expect(disposalStatus(INV.items[0], { ...INV, retention: {} })[0]).toBe("验收后起算");
});

test("issue 1339 复盘页签：② 三问、⑤ 后续机会、④ 沉淀候选同页；整页模式不再渲染旧复盘，改链到收尾 · 复盘", async () => {
  stub.retroAnswers = vi.fn(async () => ({ questions: [{ key: "diff", name: "哪里和预期不一样", text: "", by: "", at: null }],
    prefill_diff: "", started: false, team: [], pending: [], mine: "", can_edit: true, can_supplement: false, closed: false, limit: 500 }));
  stub.opportunities = vi.fn(async () => ({ items: [], can_edit: true, note: "" }));
  const retro = { state: "", reason: "", upload_id: null, previewed: false, can_submit: true };
  let c = await setup("retro", { ...LIST, retro });
  expect(c.querySelector('[aria-label="复盘三问"]')).toBeTruthy();
  expect(c.querySelector('[aria-label="后续机会"]')).toBeTruthy();
  expect(c.querySelector('[aria-label="沉淀候选"]')).toBeTruthy();
  act(() => root.unmount()); el.remove(); root = null;
  c = await setup(undefined, { ...LIST, retro });
  expect(c.querySelector('[aria-label="沉淀候选"]')).toBeNull();
  expect(c.querySelector('a[href="/project/BANK-A/n5-close?tab=retro"]')).toBeTruthy();
});

test("issue 1339 归档页签：项目经理生成归档包，已生成的可下载；没有已签署交付件不出按钮", async () => {
  stub.archiveJobs = vi.fn(async () => ({ items: [
    { job_id: 9, status: "done", by: "pm1", at: "2026-12-12T08:30:00", error: "" },
    { job_id: 8, status: "failed", by: "pm1", at: "2026-12-11T08:30:00", error: "对象存储未启用" }] }));
  stub.makeArchive = vi.fn(async () => ({ job_id: 10 }));
  stub.archiveDownload = vi.fn(async () => ({}));
  let c = await setup("archive");
  const rec = c.querySelector('[aria-label="最近生成"]').textContent;
  expect(rec).toContain("已生成");
  expect(rec).toContain("失败");
  await act(async () => btn(c, "生成归档包").click());
  expect(stub.makeArchive).toHaveBeenCalledWith("BANK-A");
  await act(async () => btn(c, "下载").click());
  expect(stub.archiveDownload).toHaveBeenCalledWith("BANK-A", 9);
  act(() => root.unmount()); el.remove(); root = null;
  c = await setup("archive", { ...LIST, archive: { ...LIST.archive, deliverables_signed: 0 } });
  expect(btn(c, "生成归档包")).toBeUndefined();
});

test("issue 2426 处置页签：右侧只读“处置规则”说明块（v10 p59-wrapup ④，总成 5.10）", async () => {
  stub.disposal = vi.fn(async () => { throw new Error("500"); });
  const c = await setup("dispose");
  const r = c.querySelector('[aria-label="处置规则"]');
  expect(r).toBeTruthy();
  expect(r.textContent).toContain("处置规则");
  for (const s of ["四步顺序固定", "处置必须最后", "归档确认日 + 保存期限", "6 个月",
    "全景", "修订表", "三本账", "会议条目", "成员事件", "导入件", "只记哈希与类别"]) expect(r.textContent).toContain(s);
  expect(r.querySelector("button, input")).toBeNull();
});
