// 六期 #1149 D14：结项汇报起草前端（A118 closing-report 三个接口）。接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { BANNED_TERMS } from "../v4Terms.js";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: ClosingReport } = await import("./ClosingReport.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));
function typeIn(node, text) {
  const proto = node.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  act(() => { Object.getOwnPropertyDescriptor(proto, "value").set.call(node, text); node.dispatchEvent(new Event("input", { bubbles: true })); });
}

const VIEW = { audience_candidates: [{ key: "sponsor", label: "汇报对象", value: "分管副行长（虚拟）", source: "启动会回流" }],
  missing: [{ code: "D7", reason: "D7 实施路线图还没有定稿签字（方案评审回流后签署）" }],
  counts: { gap: 4, plan: 3 }, minutes: 30, pages: 12, export: "/api/projects/BANK-A/deliverables/D8/export?format=pptx" };
const DRAFT = { audience: "分管副行长（虚拟）", minutes: 20, pages: 8, conclusion: "值班交接与告警分级是主要差距",
  gap: [], plan: [], qa: [{ q: "整改要多久", a: "按路线图分三批" }], removed: 1, missing: [], demo: true };

test("工作项1149 D14 结项汇报：起草 → 人核改 → 写入四章；缺的来源不显示内部编号", async () => {
  stub.closingReport = vi.fn(async () => VIEW);
  stub.closingReportDraft = vi.fn(async () => DRAFT);
  stub.closingReportWrite = vi.fn(async () => ({ written: 4, removed: 1 }));
  const onChanged = vi.fn(async () => {});
  const c = await render(<ClosingReport code="BANK-A" strict={false} onChanged={onChanged} />);
  const s = c.querySelector('[aria-label="结项汇报起草"]');
  expect(s.textContent).toContain("差距分析 4 条、方案与路线图 3 条");
  expect(s.querySelector('[aria-label="缺的来源"]').textContent).toContain("实施路线图");
  expect(s.textContent).not.toMatch(BANNED_TERMS);
  expect(s.textContent).not.toMatch(/D[1-8]\b/);
  expect(s.querySelector('[aria-label="汇报对象"]').value).toBe("分管副行长（虚拟）");
  typeIn(s.querySelector('[aria-label="时长"]'), "20");
  typeIn(s.querySelector('[aria-label="回避话题"]'), "预算，人员调整");
  await act(async () => { btn(s, "起草结论").click(); });
  expect(stub.closingReportDraft).toHaveBeenCalledWith("BANK-A", { audience: "分管副行长（虚拟）", minutes: 20, avoid: ["预算", "人员调整"] });
  const dr = c.querySelector('[aria-label="结项汇报草稿"]');
  expect(dr.textContent).toContain("模拟模型");
  expect(dr.textContent).toContain("已剔除 1 条");
  typeIn(dr.querySelector('[aria-label="结论"]'), "值班交接是主要差距（已核）");
  await act(async () => { btn(dr, "写入结项汇报四章").click(); });
  expect(stub.closingReportWrite).toHaveBeenCalledWith("BANK-A", { audience: "分管副行长（虚拟）", minutes: 20,
    avoid: ["预算", "人员调整"], conclusion: "值班交接是主要差距（已核）", qa: [{ q: "整改要多久", a: "按路线图分三批" }] });
  expect(onChanged).toHaveBeenCalled();
  expect(c.querySelector('[role="status"]').textContent).toContain("已写入 4 章");
});

test("工作项1149 D14 结项汇报：严格档不起草、不调接口", async () => {
  stub.closingReport = vi.fn(async () => VIEW);
  const c = await render(<ClosingReport code="BANK-A" strict onChanged={() => {}} />);
  expect(c.textContent).toContain("平台不起草");
  expect(stub.closingReport).not.toHaveBeenCalled();
  expect(c.querySelector("button")).toBeNull();
});

test("工作项1149 D14 结项汇报：还没有客户确认版要点时起草按钮不可用", async () => {
  stub.closingReport = async () => ({ ...VIEW, counts: { gap: 0, plan: 0 } });
  const c = await render(<ClosingReport code="BANK-A" strict={false} />);
  expect(btn(c, "起草结论").disabled).toBe(true);
});
