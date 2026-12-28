// 六期 A244（总成 v3.5 5.14.1、演示 v10 p59 取舍决策卡）：五项选项、建议项与理由、须客户高层定 / 顾问可定、预判问答入口；
// 选定先出联动预览（将重写的目标方案章节、路线图任务数、进附录的未选项）再确认；需更新角标、重写稿逐段确认。只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: Tradeoffs } = await import("./Tradeoffs.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.trim() === t);
async function type(node, v) {
  const proto = node.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  await act(async () => {
    Object.getOwnPropertyDescriptor(proto, "value").set.call(node, v);
    node.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

const OPT = (key, text, extra = {}) => ({ key, text, cost: "中", period: "2 个季度", risk: `${text}的风险`,
  roadmap: `${text}：分类分级 2 个季度`, pros: "", cons: "", impact: { D5: "", D6: "", D7: "" }, peer: [], ver: 1, ...extra });
const Q = (over = {}) => ({
  id: 7, title: "数据分类分级推进方式", status: "open", recommendation: "B", reason: "先核心系统能在年中前完成定级打标",
  choice: "", resolution: "", decider: "consultant", decider_name: "顾问可定", section: 2,
  options: [OPT("A", "一步到位全行打标"), OPT("B", "先核心系统后推广", { peer: ["K-0101"] }), OPT("C", "按业务条线分批")],
  ...over,
});
const VIEW = (over = {}) => ({ constraints: [], questions: [Q()], decided: [], job: { status: "", error: "" },
  directions: [], summary: {}, review_points: [], badges: { D5: false, D7: false, review_ppt: false },
  rewrites: [], appendix: [], manager: false, ...over });

// AC-p59-plan-pack-06：选项引用的同业做法条目链接，新标签页打开知识全景对应条目
test("五项选项、建议项与理由、须谁定、同业做法与预判问答入口", async () => {
  stub.tradeoffs = async () => VIEW();
  const c = await render(<Tradeoffs code="BANK-A" qaTo={(id) => `/project/BANK-A/n4-slides?tab=qa&card=${id}`} />);
  const card = c.querySelector('[aria-label="数据分类分级推进方式"]');
  const head = [...card.querySelectorAll("th")].map((x) => x.textContent);
  expect(head).toEqual(expect.arrayContaining(["做法", "成本量级", "周期", "风险", "对路线图的影响"]));
  expect(card.textContent).toContain("按业务条线分批的风险");
  expect(card.textContent).toContain("顾问可定");
  expect(card.textContent).toContain("建议 B：先核心系统能在年中前完成定级打标");
  expect(card.querySelector('a[href="/kb/panorama?item=K-0101"]').getAttribute("target")).toBe("_blank");
  expect(card.querySelector('a[href="/project/BANK-A/n4-slides?tab=qa&card=7"]').textContent).toBe("预判问答");
  expect(btn(card, "标为须客户高层定")).toBeUndefined();          // 只项目经理能切换
});

// AC-p59-plan-pack-10：选定先出联动预览，确认后才提交（未选项进附录见本文件最后一个用例与后端 test_unselected_options_into_appendix）
test("选定先出联动预览，确认后才提交", async () => {
  stub.tradeoffs = async () => VIEW();
  stub.tradeoffPreview = async () => ({ sections: [{ seq: 2, title: "分类分级推进" }], roadmap_tasks: 3,
    appendix: ["A", "C"], roadmap: "先核心系统后推广：分类分级 2 个季度", badges: ["目标方案", "整改建议路线图", "评审 PPT"] });
  const sent = [];
  stub.tradeoffChoose = async (code, id, body) => { sent.push([code, id, body]); return {}; };
  const c = await render(<Tradeoffs code="BANK-A" />);
  const row = c.querySelector('[aria-label="选项 B"]');
  await act(async () => btn(row, "选定").click());
  expect(sent).toEqual([]);
  const pv = c.querySelector('[aria-label="联动预览"]').textContent;
  expect(pv).toContain("第 2 章 分类分级推进");
  expect(pv).toContain("3 项");
  expect(pv).toContain("A、C");
  expect(pv).toContain("需更新");
  await act(async () => btn(c, "确认选定").click());
  expect(sent).toEqual([["BANK-A", 7, { choice: "B", reason: "" }]]);
});

// AC-p59-plan-pack-07：设为建议项要写理由；须谁定只有项目经理能切（成员 403 见 test_tradeoffs_a244.py::test_recommend_and_decider）
test("须客户高层定的卡显示客户选定；项目经理可切换须谁定、设建议项要写理由", async () => {
  stub.tradeoffs = async () => VIEW({ manager: true, questions: [Q({ decider: "exec", decider_name: "须客户高层定" })] });
  const calls = [];
  stub.tradeoffDecider = async (code, id, d) => { calls.push(["decider", id, d]); return {}; };
  stub.tradeoffRecommend = async (code, id, body) => { calls.push(["rec", id, body]); return {}; };
  const c = await render(<Tradeoffs code="BANK-A" />);
  expect(btn(c.querySelector('[aria-label="选项 A"]'), "客户选定")).toBeTruthy();
  await act(async () => btn(c, "标为顾问可定").click());
  await act(async () => btn(c.querySelector('[aria-label="选项 C"]'), "设为建议").click());
  await type(c.querySelector('textarea[aria-label="建议理由"]'), "条线口径已统一");
  await act(async () => btn(c, "保存建议").click());
  expect(calls).toEqual([["decider", 7, "consultant"], ["rec", 7, { key: "C", reason: "条线口径已统一" }]]);
});

// AC-p59-plan-pack-05：行内改选项五项只提交改过的字段（审计卡编号、字段名、版本见 test_tradeoffs_a244.py::test_edit_option_inline）
test("选项五项行内改，只提交改过的字段", async () => {
  stub.tradeoffs = async () => VIEW();
  const sent = [];
  stub.tradeoffOption = async (code, id, body) => { sent.push(body); return {}; };
  const c = await render(<Tradeoffs code="BANK-A" />);
  await act(async () => btn(c.querySelector('[aria-label="选项 A"]'), "改").click());
  await type(c.querySelector('input[aria-label="成本量级"]'), "高");
  await act(async () => btn(c, "保存").click());
  expect(sent).toEqual([{ key: "A", cost: "高" }]);
});

// AC-p59-plan-pack-11：目标方案、路线图、评审 PPT 标“需更新”，重写稿逐段采用 / 保留原文，不静默替换
test("需更新角标与重写稿逐段确认（采用 / 保留原文）", async () => {
  stub.tradeoffs = async () => VIEW({ questions: [Q({ status: "resolved", choice: "B" })],
    badges: { D5: true, D7: true, review_ppt: true },
    rewrites: [{ id: 31, card: 7, seq: 2, title: "分类分级推进", body: "先核心系统完成定级打标（虚拟）。", original: "待定后写。" }],
    appendix: [{ id: 7, title: "数据分类分级推进方式", key: "A", text: "一步到位全行打标", chosen: "B", date: "2027-02-04" }] });
  const done = [];
  stub.resolve = async (id, body) => { done.push([id, body]); return {}; };
  const c = await render(<Tradeoffs code="BANK-A" />);
  const bd = c.querySelector('[aria-label="需更新"]').textContent;
  expect(bd).toContain("目标方案");
  expect(bd).toContain("整改建议路线图");
  expect(bd).toContain("评审 PPT");
  const rw = c.querySelector('[aria-label="重写稿 第 2 章"]');
  expect(rw.textContent).toContain("待定后写。");
  expect(rw.textContent).toContain("先核心系统完成定级打标");
  await act(async () => btn(rw, "采用").click());
  expect(done).toEqual([[31, { choice: "A" }]]);
  expect(c.querySelector('[aria-label="附录 未选项"]').textContent).toContain("一步到位全行打标");
});
