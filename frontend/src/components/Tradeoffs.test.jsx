// 六期 A114：方案取舍（问答型）——先列已知约束，逐题 2～3 个选项与利弊、标推荐；点选看 D5/D6/D7 影响预览，写理由再选定；只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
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
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const IMP = (s) => ({ D5: `D5 ${s}`, D6: `D6 ${s}`, D7: "" });
const VIEW = {
  constraints: [
    { source: "启动会回流", label: "预算", value: "年内 50 万以内", pending: false },
    { source: "中期汇报回流", label: "上线窗口", value: "", pending: true },
  ],
  questions: [{
    id: 9, title: "日志审计：自建还是采购", status: "open", recommendation: "B", reason: "受预算约束（F-03）",
    choice: "", resolution: "",
    options: [
      { key: "A", text: "自建", pros: "可控", cons: "人力多", impact: IMP("自建") },
      { key: "B", text: "采购", pros: "上线快", cons: "费用高", impact: IMP("采购") },
    ],
  }],
  decided: [{ id: 3, title: "身份管理先做哪块", choice: "A", option: "先做特权账号", reason: "风险最高", impact: IMP("x") }],
  job: { status: "", error: "" },
};

test("先列已知约束，逐题给选项利弊并标推荐", async () => {
  stub.tradeoffs = async () => VIEW;
  const c = await render(<Tradeoffs code="BANK-A" />);
  const cons = c.querySelector('[aria-label="已知约束"]').textContent;
  expect(cons).toContain("年内 50 万以内");
  expect(cons).toContain("待定");
  const q = c.querySelector('[aria-label="日志审计：自建还是采购"]').textContent;
  expect(q).toContain("上线快");
  expect(q).toContain("人力多");
  expect(q).toContain("建议");
  expect(q).toContain("受预算约束（F-03）");
});

test("点选定先看联动与 D5/D6/D7 影响预览，写理由后确认选定（A244）", async () => {
  stub.tradeoffs = async () => VIEW;
  stub.tradeoffPreview = async (code, id, key) => ({ sections: [], roadmap_tasks: 0, appendix: ["B"], roadmap: "",
    badges: ["目标方案", "整改建议路线图", "评审 PPT"], lines: [`D5 测算：D5 ${key === "A" ? "自建" : "采购"}`, "D6 制度清单：D6 自建"] });
  const sent = [];
  stub.tradeoffChoose = async (code, id, body) => { sent.push([code, id, body]); return {}; };
  const c = await render(<Tradeoffs code="BANK-A" />);
  const row = c.querySelector('[aria-label="选项 A"]');
  await act(async () => [...row.querySelectorAll("button")].find((b) => b.textContent === "选定").click());
  expect(sent).toEqual([]);
  const pv = c.querySelector('[aria-label="联动预览"]').textContent;
  expect(pv).toContain("D5 测算：D5 自建");
  expect(pv).toContain("D6 制度清单：D6 自建");
  const ta = c.querySelector('textarea[aria-label="一句理由"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "已有运维团队");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const ok = [...c.querySelectorAll("button")].find((b) => b.textContent === "确认选定");
  await act(async () => ok.click());
  expect(sent).toEqual([["BANK-A", 9, { choice: "A", reason: "已有运维团队" }]]);
  const rec = c.querySelector("details");
  expect(rec.open).toBe(false);
  expect(rec.textContent).toContain("先做特权账号");
});

// AC-p59-plan-pack-02：没有决策卡题目时给“Agent 出题”下一步（路线图空态见 RoadmapTable.test.jsx）
test("没有题目时可请 Agent 出题", async () => {
  stub.tradeoffs = async () => ({ ...VIEW, questions: [], decided: [] });
  let called = 0;
  stub.tradeoffsGenerate = async () => { called += 1; return { job_id: 1 }; };
  const c = await render(<Tradeoffs code="BANK-A" />);
  const btn = [...c.querySelectorAll("button")].find((b) => b.textContent.includes("Agent 出题"));
  await act(async () => btn.click());
  expect(called).toBe(1);
});
