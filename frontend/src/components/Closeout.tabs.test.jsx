// 六期 #1230：收尾四页签（验收 → 复盘 → 归档 → 处置）对齐 54-v4；复盘人日累积线 + 回访雷达；归档包内容；
// 处置取数失败提示；“演示：已就绪”开关（54-v4 自检 P02：验收→复盘→归档→处置可走通）。接口打桩，只用虚拟客户。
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
const { mandayLines, mandayConclusion, revisitConclusion } = await import("./CloseRetro.jsx");
const { demoView } = await import("./ClosingDeletion.jsx");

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
  retro_summary: { mandays: { base: 96, changes: 6, weeks: 12, actual: null } }, revisit: RV,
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

test("issue 1230 复盘页签：人日累积线 + 回访空态，登记回访只传评分与固定要点", async () => {
  stub.revisit = vi.fn(async () => ({}));
  const c = await setup("retro");
  expect(c.querySelector('svg[aria-label="人日累积线"]')).not.toBeNull();
  expect(c.textContent).toContain("合同 + 变更 102 人日");
  expect(c.textContent).toContain("还没有回访");
  const sel = c.querySelector('select[aria-label="交付件能直接用"]');
  await act(async () => { sel.value = "4"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  await act(async () => c.querySelector('[aria-label="改进要点"] input[type=checkbox]').click());
  await act(async () => btn(c, "登记回访").click());
  expect(stub.revisit).toHaveBeenCalledWith("BANK-A",
    { scores: { pro: 5, usable: 4, comm: 5, burden: 5 }, recommend: true, points: ["training"] });
});

test("issue 1230 复盘页签：有回访记录出雷达和一句结论；成员不能登记", async () => {
  const rec = { scores: { pro: 5, usable: 4, comm: 4, burden: 4 }, recommend: true, points: ["training"], radar: [100, 80, 80, 80, 100] };
  const c = await setup("retro", { ...LIST, revisit: { ...RV, record: rec, can_edit: false } });
  expect(c.querySelector('svg[aria-label="客户回访雷达"]')).not.toBeNull();
  expect(c.textContent).toContain("专业度、愿推荐满分");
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
  expect([...c.querySelectorAll("h3")].map((h) => h.textContent)).toEqual(["归档"]);
});

test("issue 1230 归档页签：没有交付件时空态", async () => {
  const c = await setup("archive", { ...LIST, archive: { deliverables_signed: 0, deliverables_total: 0, sign_proofs: 0, exports: 0 } });
  expect(c.textContent).toContain("还没有可归档的交付件");
});

test("issue 1230 处置页签保留资料删除；收尾顺序取数失败有提示和重试", async () => {
  stub.closingDeletion = vi.fn(async () => { throw new Error("500"); });
  const c = await setup("dispose");
  expect(c.textContent).toContain("数据处置");
  expect(c.textContent).toContain("这部分没取到");
  expect(btn(c, "重试")).toBeTruthy();
});

test("issue 1230 演示：已就绪 开关可走通 验收→复盘→归档→处置（不调删除接口）", async () => {
  stub.startClosingDeletion = vi.fn();
  stub.closingDeletion = vi.fn(async () => ({ ready: false, blocked_reason: "验收未完成", request: null, chain: [],
    steps: [{ name: "验收", done: false }, { name: "复盘", done: false }, { name: "归档", done: false }] }));
  const c = await setup("accept");
  expect(btn(c, "发起资料删除").disabled).toBe(true);
  const box = [...c.querySelectorAll("label")].find((l) => l.textContent.includes("演示：已就绪")).querySelector("input");
  await act(async () => box.click());
  for (let i = 0; i < 3; i++) await act(async () => btn(c, "完成").click());
  expect(btn(c, "发起资料删除").disabled).toBe(false);
  await act(async () => btn(c, "发起资料删除").click());
  expect(c.textContent).toContain("演示不做真实删除");
  expect(stub.startClosingDeletion).not.toHaveBeenCalled();
});

test("issue 1230 纯函数：人日线、结论、回访结论、演示状态", () => {
  expect(mandayLines({ base: 0 })).toBeNull();
  const l = mandayLines({ base: 96, changes: 6, weeks: 12, actual: [0, 50, 102] });
  expect(l.top).toBe(102);
  expect(l.actual.split(" ")).toHaveLength(3);
  expect(mandayConclusion({ base: 96, changes: 6, weeks: 12, actual: [0, 50, 102] })).toContain("实际 102 人日，超计划 6%");
  expect(revisitConclusion({ radar: [100, 80, 60, 80, 0], points: [] })).toContain("“响应沟通”3 分");
  expect(demoView(4).chips.map((x) => x.done)).toEqual([true, true, true, false]);
});
