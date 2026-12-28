// issue 1603（六期 A246，总成 v3.5 5.14.2；演示 v10 方案材料 › 评审 PPT）：评审 PPT 工作台。
// 对照演示逐项：等前置列缺哪份；就绪后三栏（外壳目录 = 幻灯目录，中间可改预览，右栏来源与批注）；母版锁定、审级“审”；
// 改字存新版本；加批注；需更新可“用上游 / 忽略”。接口打桩，只用虚拟客户 BANK-A。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
const slide = (key, no, title, extra = {}) => ({
  key, no, title, points: [`${title}要点（虚拟）`], table: null, notes: "", version: 0, edited: false, stale: false,
  comments: [], upstream: null, src: [{ label: "目标方案 · 第 1 章", dcode: "D5", tab: "target" }], ...extra,
});
const DRAFT = {
  status: "draft", level: "审", master: "公司母版", stale: 1,
  ready: [{ key: "tradeoff", name: "取舍决策卡", ok: true }, { key: "target", name: "目标方案", ok: true }, { key: "roadmap", name: "整改建议路线图", ok: true }],
  slides: [
    slide("target", 1, "目标方案要点", { comments: [{ who: "周岚", text: "结论再短一点" }] }),
    slide("pack", 2, "项目包（四要素与追溯 D4 发现）", { points: [], table: [["编号", "措施"], ["M-01", "建立夜间值守"]], src: [{ label: "整改建议路线图", dcode: "D7", tab: "roadmap" }] }),
    slide("points", 3, "待您决定的取舍点", { edited: true, stale: true, version: 2, upstream: { title: "待您决定的取舍点", points: ["方向 3 · 出境评估"] }, src: [{ label: "取舍决策卡", dcode: "", tab: "tradeoff" }] }),
  ],
};
let deck = DRAFT;
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    members: async () => [],
    closingReport: async () => ({ audience_candidates: [] }),
    slidesQa: async () => ({ qa: [] }),
    tradeoffs: async () => ({ directions: [] }),
    exportPrecheck: async () => ({ items: [], format: [] }),
    exportPlanReview: async () => {},
    reviewDeck: async (code) => { calls.push(["deck", code]); if (deck instanceof Error) { const e = deck; deck = DRAFT; throw e; } return deck; },
    reviewSlideEdit: async (code, key, body) => { calls.push(["edit", key, body]); return deck; },
    reviewSlideComment: async (code, key, text) => { calls.push(["comment", key, text]); return deck; },
    reviewSlideStale: async (code, key, action) => { calls.push(["stale", key, action]); return deck; },
  },
}));
const { default: SlidesPage } = await import("./SlidesPage.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; calls.length = 0; deck = DRAFT; });
const render = async () => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><SlidesPage code="BANK-A" seg="n4-slides" /></MemoryRouter>); });
  // ReviewDeck 按需加载：等懒加载模块落地再断言
  for (let i = 0; i < 50 && !el.querySelector('[aria-label^="评审 PPT"]'); i++) {
    await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
  }
};
const part = (label) => el.querySelector(`[aria-label="${label}"]`);
const btn = (t, scope = el) => [...scope.querySelectorAll("button")].find((b) => b.textContent.includes(t));
const type = (node, value) => {
  const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node), "value").set;
  set.call(node, value);
  node.dispatchEvent(new Event("input", { bubbles: true }));
};

// AC-p59-plan-pack-04：前三份未就绪，页签与目录“等前置”，列缺哪份，不出幻灯（就绪自动出草稿见 test_review_deck_a246.py::test_draft_from_three_sources）
test("前三份未就绪：页签显示等前置并列缺哪份，不出幻灯", async () => {
  deck = { status: "wait", level: "审", master: "公司母版", stale: 0, slides: [],
    ready: [{ key: "tradeoff", name: "取舍决策卡", ok: true }, { key: "target", name: "目标方案", ok: false }, { key: "roadmap", name: "整改建议路线图", ok: false }] };
  await render();
  const w = part("评审 PPT · 等前置");
  expect(w.textContent).toContain("缺 2 份");
  expect(w.textContent).toContain("目标方案");
  expect(w.textContent).toContain("整改建议路线图");
  expect(part("目录").textContent).toContain("等前置");
  expect(part("评审 PPT 工作台")).toBeNull();
});

test("就绪：三栏——目录列幻灯，中间预览带母版与审级，右栏来源与批注", async () => {
  await render();
  expect(calls).toContainEqual(["deck", "BANK-A"]);
  const toc = part("目录").textContent;
  for (const t of ["1 目标方案要点", "2 项目包", "3 待您决定的取舍点"]) expect(toc).toContain(t);
  const wb = part("评审 PPT 工作台");
  expect(wb.textContent).toContain("审阅级 审");
  expect(wb.textContent).toContain("公司母版（版式锁定）");
  expect(part("第 1 页预览").textContent).toContain("目标方案要点要点（虚拟）");
  expect(part("母版").textContent).toContain("密级：内部");
  const pane = part("审阅 · 依据 · 版本");
  expect(pane.textContent).toContain("目标方案 · 第 1 章");
  expect(pane.textContent).toContain("结论再短一点");
  await act(async () => { btn("2 项目包", part("幻灯缩略")).click(); });
  expect(part("第 2 页预览").querySelector("table").textContent).toContain("M-01");
  expect(part("审阅 · 依据 · 版本").textContent).toContain("整改建议路线图");
});

// AC-p59-plan-pack-15：改幻灯文字存新版本（带版本号）、加批注（审计不记原文见 test_review_deck_a246.py::test_edit_comment_export_and_stale）
test("改字存新版本（带版本号）、加批注", async () => {
  await render();
  await act(async () => { btn("改这一页文字").click(); });
  const form = part("改这一页");
  await act(async () => { type(form.querySelector('[aria-label="标题"]'), "目标蓝图"); });
  await act(async () => { type(form.querySelector('[aria-label="要点"]'), "三年建成（虚拟）\n先夯基础"); });
  await act(async () => { btn("保存（新版本）").click(); });
  expect(calls).toContainEqual(["edit", "target", { title: "目标蓝图", points: ["三年建成（虚拟）", "先夯基础"], notes: "", version: 0 }]);
  expect(part("改这一页")).toBeNull();
  await act(async () => { type(part("批注"), "第 1 页加数据来源"); });
  await act(async () => { btn("加批注").click(); });
  expect(calls).toContainEqual(["comment", "target", "第 1 页加数据来源"]);
});

test("需更新：标在目录和缩略上，可用上游或忽略", async () => {
  await render();
  expect(part("文件页签").querySelector('[aria-label="需更新"]')).not.toBeNull();
  await act(async () => { btn("3 待您决定的取舍点", part("幻灯缩略")).click(); });
  const g = el.querySelector('[role="group"][aria-label="需更新"]');
  expect(g.textContent).toContain("方向 3 · 出境评估");
  await act(async () => { btn("忽略", g).click(); });
  expect(calls).toContainEqual(["stale", "points", "ignore"]);
  await act(async () => { btn("用上游", el.querySelector('[role="group"][aria-label="需更新"]')).click(); });
  expect(calls).toContainEqual(["stale", "points", "use_source"]);
});

// issue 1811 AC-p59-plan-pack-03：评审 PPT 取数失败给“这部分没取到 · 重试”，重试后恢复（F.9 错误态）
test("AC-p59-plan-pack-03 评审 PPT 取数失败：给重试，重试后出工作台", async () => {
  deck = new Error("x");
  await render();
  const fail = el.querySelector('[role="alert"]');
  expect(fail.textContent).toContain("评审 PPT：这部分没取到");
  await act(async () => { btn("重试", fail).click(); });
  for (let i = 0; i < 20 && !part("评审 PPT 工作台"); i++) await act(async () => { await new Promise((r) => setTimeout(r, 10)); });
  expect(part("评审 PPT 工作台")).toBeTruthy();
});
