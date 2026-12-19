// 六期 A243：中期材料工作台右栏“依据”放项目级问卷 / 访谈 / 观察汇总，事实每条点开可追到来源（虚拟客户 BANK-A）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const BASIS = {
  questionnaire: { roles: 2, answered: 3, conflict: 1, unclear: 1,
    triggers: [{ control: "SOC.RSK.01", trigger: "部门间矛盾", ref: "SOC-RSK-001" }, { control: "SOC.RSK.01", trigger: "不清楚 / 未答", ref: "SOC-RSK-002" }] },
  controls: [{ control: "SOC.RSK.01", domain: "风险评估", q: ["SOC-RSK-001"], i: ["I-01"], o: ["O-01"], d: [] }],
  interviews: [{ code: "I-01", role: "风险管理部负责人", date: "2027-01-12", title: "风险管理部访谈", controls: ["SOC.RSK.01"] }],
  observations: [{ code: "O-01", role: "", date: "2027-01-13", title: "运维中心特权操作", controls: ["SOC.RSK.01"] }],
  documents: [],
  facts: [{ id: 7, qid: "SOC-RSK-001", control: "SOC.RSK.01", role: "风险管理部负责人", label: "未评估", status: "pending", conflict: true,
    sources: [{ kind: "q", ref: "SOC-RSK-001", label: "问卷 SOC-RSK-001 · 风险管理部负责人 · 客户自评" },
      { kind: "i", ref: "I-01", label: "访谈纪要 I-01" }, { kind: "o", ref: "O-01", label: "现场观察 O-01" }] }],
};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    midBasis: async () => BASIS,
    members: async () => [],
    exportPrecheck: async () => ({ items: [], format: [] }),
    surveyFacts: async () => [],
    findingRows: async () => ({ rows: [] }),
    closingReport: async () => ({ audience_candidates: [] }),
    slidesQa: async () => ({ qa: [] }),
    tradeoffs: async () => ({ directions: [] }),
    planRoadmap: async () => ({ rows: [] }),
  },
}));
const { default: SlidesPage } = await import("./SlidesPage.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; });
const render = async (seg) => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><SlidesPage code="BANK-A" seg={seg} /></MemoryRouter>); });
  await act(async () => {});
};
const basis = () => el.querySelector('section[aria-label="依据"]');
const click = async (n) => { await act(async () => n.dispatchEvent(new MouseEvent("click", { bubbles: true }))); };

test("中期材料右栏“依据”：问卷汇总 KPI 与触发、按检查点四类来源", async () => {
  await render("n3-slides");
  const b = basis();
  expect(b.querySelector('[aria-label="项目级汇总"]')).not.toBeNull();
  const q = b.querySelector('[aria-label="问卷汇总"]').textContent;
  expect(q).toContain("受访角色2");
  expect(q).toContain("矛盾1");
  expect(q).toContain("部门间矛盾");
  expect(q).toContain("不清楚 / 未答");
  const row = b.querySelector('[aria-label="按检查点"] tbody tr').textContent;
  expect(row).toContain("SOC.RSK.01");
  expect(row).toContain("I-01");
  expect(row).toContain("O-01");
});

test("切到访谈 / 观察：只列编号、角色、日期、检查点", async () => {
  await render("n3-slides");
  const tabs = [...basis().querySelectorAll('[aria-label="汇总类别"] [role="tab"]')];
  expect(tabs.map((t) => t.textContent)).toEqual(["问卷", "访谈", "观察"]);
  await click(tabs[1]);
  expect(basis().querySelector('[aria-label="访谈汇总"]').textContent).toContain("风险管理部负责人");
  await click(basis().querySelectorAll('[aria-label="汇总类别"] [role="tab"]')[2]);
  expect(basis().querySelector('[aria-label="观察汇总"]').textContent).toContain("运维中心特权操作");
});

test("事实每条点开可追到来源：问卷题号 · 访谈 · 观察", async () => {
  await render("n3-slides");
  const f = basis().querySelector('[data-fact="7"]');
  expect(f.querySelector("summary").textContent).toContain("矛盾");
  const src = [...f.querySelectorAll("li")].map((li) => li.textContent);
  expect(src).toEqual(["问卷 SOC-RSK-001 · 风险管理部负责人 · 客户自评", "访谈纪要 I-01", "现场观察 O-01"]);
});

test("方案评审材料不放项目级汇总", async () => {
  await render("n4-slides");
  expect(el.querySelector('[aria-label="项目级汇总"]')).toBeNull();
});
