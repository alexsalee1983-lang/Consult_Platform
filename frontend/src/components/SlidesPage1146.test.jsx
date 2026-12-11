// #1146：三个材料页（中期汇报 / 方案评审 / 结项汇报）接已有接口（打桩，只用虚拟客户 BANK-A）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    midtermPpt: async (code) => { calls.push(["midterm", code]); },
    exportPlanReview: async (code) => { calls.push(["review", code]); },
    exportPpt: async (code, d) => { calls.push(["ppt", code, d]); },
    tradeoffs: async () => ({
      directions: [
        { id: 1, no: 1, title: "分级与访问控制联动", state: "pending", candidates: ["全量联动", "先管三级以上"] },
        { id: 2, no: 2, title: "牵头部门", state: "decided", candidates: ["风险部统筹", "科技部统筹"] },
      ],
    }),
    closingReport: async () => ({
      audience_candidates: [{ key: "C1", label: "高层汇报对象", value: "分管副行长" }],
      missing: [{ code: "D7", reason: "未签" }], counts: { gap: 3, plan: 2 }, minutes: 30, pages: 10,
    }),
    closingReportDraft: async (code, body) => {
      calls.push(["draft", body]);
      return { pages: 10, gap: ["F-01"], plan: ["M-01"], removed: 0, conclusion: "先补牵头部门 [F-01]",
        qa: [{ q: "投入多少？", a: "见 [M-01]" }] };
    },
    closingReportWrite: async (code, body) => { calls.push(["write", body]); return { written: 4, removed: 0 }; },
  },
}));
const { default: SlidesPage } = await import("./SlidesPage.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; calls.length = 0; });
const btn = (t) => [...el.querySelectorAll("button")].find((b) => b.textContent.includes(t));
const render = async (seg) => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><SlidesPage code="BANK-A" seg={seg} /></MemoryRouter>); });
};
const type = (node, v) => {
  const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node), "value").set;
  set.call(node, v);
  node.dispatchEvent(new Event("input", { bubbles: true }));
};

test("中期汇报材料：从差距分析报告抽页生成，评审签字链到报告", async () => {
  await render("n3-slides");
  expect(el.textContent).toContain("前 5 项高风险");
  expect(el.textContent).not.toMatch(/D[1-8]/);
  expect(el.querySelector('a[href="/project/BANK-A/n3-report?tab=wb"]')).not.toBeNull();
  await act(async () => { btn("生成中期汇报 PPT").click(); });
  expect(calls).toContainEqual(["midterm", "BANK-A"]);
});

test("方案评审材料：只列未定方向为待决取舍点，导出评审 PPT", async () => {
  await render("n4-slides");
  const box = el.querySelector('[aria-label="待您决定的取舍点"]');
  expect(box.textContent).toContain("分级与访问控制联动");
  expect(box.textContent).toContain("全量联动 / 先管三级以上");
  expect(box.textContent).not.toContain("牵头部门");
  await act(async () => { btn("生成评审 PPT").click(); });
  expect(calls).toContainEqual(["review", "BANK-A"]);
});

test("结项汇报材料：起草 → 人改 → 写入，导出结项汇报 PPT", async () => {
  await render("n5-slides");
  expect(el.textContent).toContain("实施路线图还没有签字定稿");
  expect(el.textContent).not.toMatch(/D[1-8]/);
  await act(async () => { type(el.querySelector('input[placeholder^="用顿号"]'), "人员调整、预算"); });
  await act(async () => { btn("Agent 起草").click(); });
  expect(calls[0]).toEqual(["draft", { audience: "分管副行长", minutes: 30, avoid: ["人员调整", "预算"] }]);
  await act(async () => { type(el.querySelector('textarea[aria-label="答 1"]'), "约 200 人日 [M-01]"); });
  await act(async () => { btn("写入结项汇报").click(); });
  expect(calls[1][1]).toMatchObject({ conclusion: "先补牵头部门 [F-01]", qa: [{ q: "投入多少？", a: "约 200 人日 [M-01]" }] });
  expect(el.textContent).toContain("已写入结项汇报");
  await act(async () => { btn("导出结项汇报 PPT").click(); });
  expect(calls).toContainEqual(["ppt", "BANK-A", "D8"]);
});
