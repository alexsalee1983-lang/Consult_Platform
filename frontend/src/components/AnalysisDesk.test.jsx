// 五期 A74：分析页专家判断台——状态一行、待你做（六类判断 + 签 D3/D4）、判断记录默认折叠；只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: AnalysisDesk } = await import("./AnalysisDesk.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const F1 = { row: "finding", key: "x:F-01", fid: "F-01", domain: "值守", item: "7×24 值守", current: "夜间无人值守", recommendation: "",
  conclusion: "unmet", priority: "高", rule_priority: "中", status: "draft", doubt: false, evidence: 0, deliverable: "D4", gate: true };
const DESK = {
  groups: [
    { key: "conflict", name: "矛盾定案", action: "定案", items: [
      { row: "card", key: "c:1", id: 1, kind: "来源冲突", type: "确认卡", title: "值班制度两份资料说法不一", options: [], gate: true, deliverable: "" },
      { row: "facts", key: "facts:conflict", count: 2, text: "2 条事实的答案相互矛盾，去 D3 定案", deliverable: "D3", gate: true }] },
    { key: "evidence", name: "证据不足处置", action: "补证", items: [] },
    { key: "unsure", name: "拿不准的发现", action: "认可", items: [F1] },
    { key: "priority", name: "优先级例外", action: "例外说明", items: [F1] },
    { key: "wording", name: "客户口径敏感点", action: "改口径", items: [F1] },
    { key: "objection", name: "客户异议", action: "回应异议", items: [] },
  ],
  other: [], open: 5, gate: 5,
  sign: [{ code: "D3", name: "事实清单", status: "review", exists: true, blocking: 2 },
    { code: "D4", name: "差距分析", status: "drafting", exists: true, blocking: 3 }],
  history: [{ id: 9, kind: "优先级例外", title: "F-02 优先级中（规则低）", choice: "A", choice_text: "保持例外", auto: false }],
};

test("分析页判断台：状态一行 + 六类判断 + 签 D3/D4 入口，记录默认折叠，不放成熟度图", async () => {
  stub.analysisDesk = async () => DESK;
  stub.cardEvidence = async () => ({ groups: [], evidence: {} });
  const c = await render(<AnalysisDesk code="BANK-A" />);
  expect(c.querySelector('[aria-label="状态"] [data-count="pend"]').textContent).toBe("待确认 5");   // A75 统一状态一行
  expect(c.querySelector('[aria-label="待你做"] [data-n]').textContent).toBe("5");
  const queue = c.querySelector('[aria-label="待你做"]');
  expect([...queue.querySelectorAll("section")].map((s) => s.getAttribute("aria-label")))
    .toEqual(["矛盾定案", "拿不准的发现", "优先级例外", "客户口径敏感点"]);
  expect(queue.querySelector('[aria-label="矛盾定案"]').textContent).toContain("值班制度两份资料说法不一");
  expect(queue.querySelector('[aria-label="矛盾定案"] a[href="/project/BANK-A/n3-report?part=facts&d=D3"]').textContent).toBe("定案");
  const signs = [...c.querySelectorAll('[aria-label="签署"] a')].map((a) => [a.getAttribute("href"), a.textContent]);
  expect(signs).toEqual([["/project/BANK-A/n3-report?part=facts&d=D3", "签调研事实清单（还有 2 项判断）"], ["/project/BANK-A/n3-report?tab=wb", "签差距分析报告（还有 3 项判断）"]]);
  const hist = c.querySelector('[aria-label="判断记录"]');
  expect(hist.tagName).toBe("DETAILS");
  expect(hist.open).toBe(false);
  expect(hist.textContent).toContain("保持例外");
  expect(c.textContent).not.toContain("成熟度");
});

test("判断台：认可、例外说明（须写理由）、保持原文 都走判断接口并刷新", async () => {
  stub.analysisDesk = vi.fn(async () => DESK);
  stub.cardEvidence = async () => ({ groups: [], evidence: {} });
  stub.deskAction = vi.fn(async () => ({}));
  const c = await render(<AnalysisDesk code="BANK-A" />);
  const btn = (sec, t) => [...c.querySelectorAll(`[aria-label="${sec}"] button`)].find((b) => b.textContent === t);
  await act(async () => { btn("拿不准的发现", "认可").click(); });
  expect(stub.deskAction).toHaveBeenLastCalledWith("BANK-A", "F-01", { action: "confirm" });
  await act(async () => { btn("优先级例外", "例外说明").click(); });
  const submit = btn("优先级例外", "提交例外说明");
  expect(submit.disabled).toBe(true);
  const ta = c.querySelector('[aria-label="优先级例外"] textarea');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "客户已有夜班外包合同");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { btn("优先级例外", "提交例外说明").click(); });
  expect(stub.deskAction).toHaveBeenLastCalledWith("BANK-A", "F-01", { action: "exception", reason: "客户已有夜班外包合同", priority: "高" });
  await act(async () => { btn("客户口径敏感点", "保持原文").click(); });
  expect(stub.deskAction).toHaveBeenLastCalledWith("BANK-A", "F-01", { action: "wording", keep: true });
  expect(stub.analysisDesk.mock.calls.length).toBe(4);
});
