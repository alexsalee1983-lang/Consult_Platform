// issue 1361（54-v4 f-m3-pre / n4-slides / n5-slides）：汇报材料页的版本切换与页结构、汇报对象、会前检查、附件。
// 接口打桩，只用虚拟客户 BANK-A。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    midtermPpt: async (code, version) => { calls.push(["midterm", code, version]); },
    exportPlanReview: async (code) => { calls.push(["review", code]); },
    exportPpt: async () => {},
    tradeoffs: async () => ({ directions: [] }),
    closingReport: async () => ({
      audience_candidates: [{ key: "exec_audience", label: "高层汇报对象", value: "分管副行长 + 首席风险官列席" }],
      missing: [], counts: { gap: 3, plan: 2 }, minutes: 30, pages: 10,
    }),
    exportPrecheck: async (code, dcode, edition) => {
      calls.push(["precheck", code, dcode, edition]);
      return {
        items: [
          { key: "qualification", name: "资质用语与机密级", level: "ok", detail: "未命中对外硬规则" },
          { key: "placeholder", name: "严格档占位符", level: "na", detail: "不适用（标准档）" },
          { key: "version", name: "版本一致", level: "warn", detail: "尚未签署，导出带草稿水印" },
        ],
        format: [],
      };
    },
    surveyFacts: async () => [{ id: 1 }, { id: 2 }],
    findingRows: async () => ({ rows: [{ fid: "F-01" }, { fid: "F-02" }, { fid: "F-03" }] }),
    slidesQa: async () => ({ qa: [] }),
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
const part = (label) => el.querySelector(`[aria-label="${label}"]`);

test("中期汇报：管理层版 / 部门版切换页结构，生成按所选版本", async () => {
  await render("n3-slides");
  const seg = part("汇报版本");
  expect(seg.textContent).toContain("管理层版");
  expect(seg.textContent).toContain("部门版");
  const outline = () => part("页结构").textContent;
  for (const t of ["封面", "调研开展情况", "总体结论", "差距热力图", "前 5 项风险", "分领域差距", "请您确认", "下一步"]) {
    expect(outline()).toContain(t);
  }
  expect(outline()).not.toContain("逐能力域");
  await act(async () => { btn("生成中期汇报 PPT").click(); });
  expect(calls).toContainEqual(["midterm", "BANK-A", "mgmt"]);
  await act(async () => { [...seg.querySelectorAll("button")].find((b) => b.textContent.includes("部门版")).click(); });
  expect(outline()).toContain("逐能力域");
  await act(async () => { btn("生成中期汇报 PPT").click(); });
  expect(calls).toContainEqual(["midterm", "BANK-A", "dept"]);
});

test("中期汇报：汇报对象取启动会会后确认值；会前检查复用导出前检查（客户版）；附件计数", async () => {
  await render("n3-slides");
  expect(el.textContent).toContain("汇报对象：分管副行长 + 首席风险官列席（启动会会后确认）");
  expect(calls).toContainEqual(["precheck", "BANK-A", "D4", "client"]);
  const pre = part("会前检查");
  expect(pre.textContent).toContain("资质用语与机密级");
  expect(pre.textContent).toContain("通过");
  expect(pre.textContent).toContain("尚未签署");
  expect(pre.textContent).not.toContain("严格档占位符");                 // 不适用的不放
  expect(pre.textContent).toContain("不出现测评、认证结论");
  expect(pre.textContent).toContain("预读件导出");
  expect(pre.textContent).toContain("自动外发登记");
  const att = part("附件");
  expect(att.textContent).toContain("事实清单客户版 · 2 条");
  expect(att.textContent).toContain("发现表 · 3 条");
});

test("方案评审材料：页结构含路线图与待您决定的取舍点，不分版本", async () => {
  await render("n4-slides");
  expect(part("汇报版本")).toBeNull();
  const outline = part("页结构").textContent;
  for (const t of ["封面", "目标蓝图", "实施路线图", "项目包", "待您决定的取舍点", "请您评审"]) expect(outline).toContain(t);
  expect(part("会前检查")).not.toBeNull();
  expect(calls).toContainEqual(["precheck", "BANK-A", "D5", "client"]);
  expect(el.textContent).toContain("汇报对象：");
  expect(el.textContent).not.toMatch(/D[1-8]/);
});

test("结项汇报材料：页结构（结论先行、预判问答作备用页）与会前检查", async () => {
  await render("n5-slides");
  const outline = part("页结构").textContent;
  for (const t of ["封面", "结论", "差距分析要点", "方案与路线图要点", "备用页：预判问答"]) expect(outline).toContain(t);
  expect(part("会前检查")).not.toBeNull();
  expect(calls).toContainEqual(["precheck", "BANK-A", "D8", "client"]);
});
