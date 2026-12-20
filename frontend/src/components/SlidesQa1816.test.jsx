// 六期 issue 1816（AC-p59-plan-pack-08）：决策卡“预判问答”进来 ?tab=qa&card=N，问答筛本卡，可切看全部。接口打桩，只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const QA = [
  { q: "分类分级为什么先做核心系统？", a: "先核心系统能在年中前完成定级打标" },
  { q: "这个结论能拿去给监管看吗？", a: "这是差距分析初判" },
  { q: "按业务条线分批会不会更稳？", a: "周期更长" },
];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    tradeoffs: async () => ({ questions: [{ id: 7, title: "数据分类分级推进方式", options: [{ key: "A", text: "一步到位全行打标" }, { key: "C", text: "按业务条线分批" }] }] }),
    slidesQa: async (code, stage) => ({ stage, points: 3, demo: false, qa: QA }),
  },
}));
const { SlidesQa, qaForCard } = await import("./SlidesPage.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; });
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const btn = (t) => [...el.querySelectorAll("button")].find((b) => b.textContent.includes(t));
async function render(card) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><SlidesQa code="BANK-A" stage="review" title="方案评审材料" card={card} /></MemoryRouter>); });
  await tick();
  await act(async () => { btn("Agent 起草预判问答").click(); });
  await tick();
}
const shown = () => [...el.querySelectorAll('[aria-label^="问答 "] summary')].map((s) => s.textContent);

test("qaForCard：按卡标题与选项做法片段匹配；没卡返回 null", () => {
  const card = { title: "数据分类分级推进方式", options: [{ text: "按业务条线分批" }] };
  expect([...qaForCard(QA, card)]).toEqual([0, 2]);
  expect(qaForCard(QA, null)).toBeNull();
});

test("AC-p59-plan-pack-08 从决策卡 7 进入：问答只列本卡相关，可切看全部", async () => {
  await render("7");
  expect(el.querySelector('[aria-label="本卡筛选"]').textContent).toContain("与“数据分类分级推进方式”相关 2 条 / 共 3 条");
  expect(shown()).toEqual(["问：分类分级为什么先做核心系统？", "问：按业务条线分批会不会更稳？"]);
  await act(async () => { btn("看全部").click(); });
  expect(shown().length).toBe(3);
});

test("不带 card 进入：不筛，列全部", async () => {
  await render(null);
  expect(el.querySelector('[aria-label="本卡筛选"]')).toBeNull();
  expect(shown().length).toBe(3);
});
