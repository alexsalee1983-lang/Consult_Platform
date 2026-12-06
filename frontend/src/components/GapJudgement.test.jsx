// 六期 A112 / #818：差距判定清单前端最小页——默认只看需你看、点选判定 / 再补证、发现卡；理由后台静默补。只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: GapJudgement } = await import("./GapJudgement.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const ITEM = { fid: "F-01", domain: "值守", item: "7×24 值守", conclusion: "unmet", conclusion_label: "不符合", score: 0,
  pending_check: true, reasons: ["high_risk"], reason_labels: ["高风险"], reason_text: "夜间无人值守，与 5.1 存在差距", reason_source: "agent" };
const VIEW = { total: 5, needs_review: 1, judged: 0, items: [ITEM], reasons_job: { status: "", error: "" },
  cards: [{ fid: "F-01", domain: "值守", gap: "7×24 值守", conclusion_label: "不符合", risk_level: "高", current: "夜间无人值守",
    basis: "5.1（2024）", impact: "夜间事件发现滞后", direction: "建立夜间值守" }] };

test("默认只看需你看：初判、原因、待核对、发现卡；理由静默补一次", async () => {
  stub.gapJudgement = vi.fn(async () => VIEW);
  stub.gapReasons = vi.fn(async () => ({ job_id: 1 }));
  const n = await render(<GapJudgement code="BANK-A" />);
  expect(stub.gapJudgement).toHaveBeenCalledWith("BANK-A", false);
  const li = n.querySelector('[aria-label="评估项 F-01"]');
  expect(li.textContent).toContain("初判：不符合（0）");
  expect(li.textContent).toContain("高风险");
  expect(li.textContent).toContain("待核对");
  expect(li.textContent).toContain("夜间无人值守，与 5.1 存在差距");
  expect(n.textContent).not.toContain("Agent");
  expect(n.textContent).toContain("发现卡 1 张");
  expect(n.querySelector('[aria-label="发现卡 F-01"]').textContent).toContain("建立夜间值守");
  expect(stub.gapReasons).toHaveBeenCalledTimes(1);
  expect(n.textContent).not.toMatch(/测评结论|认证结论/);
});

test("点选判定与再补证后刷新；已补过理由不再发起", async () => {
  stub.gapJudgement = vi.fn(async () => ({ ...VIEW, reasons_job: { status: "done", error: "" } }));
  stub.gapReasons = vi.fn(async () => ({}));
  stub.gapJudge = vi.fn(async () => ({}));
  const n = await render(<GapJudgement code="BANK-A" />);
  const btn = (t) => [...n.querySelectorAll("button")].find((b) => b.textContent === t);
  await act(async () => btn("部分符合").click());
  expect(stub.gapJudge).toHaveBeenCalledWith("BANK-A", "F-01", { action: "judge", conclusion: "partial" });
  await act(async () => btn("再补证").click());
  expect(stub.gapJudge).toHaveBeenLastCalledWith("BANK-A", "F-01", { action: "evidence" });
  expect(stub.gapJudgement).toHaveBeenCalledTimes(3);
  expect(stub.gapReasons).not.toHaveBeenCalled();
});

test("看全部评估项；清单为空时给说明", async () => {
  stub.gapJudgement = vi.fn(async (_, all) => (all ? VIEW : { ...VIEW, items: [], needs_review: 0 }));
  const n = await render(<GapJudgement code="BANK-A" />);
  expect(n.textContent).toContain("没有需要你看的评估项");
  await act(async () => n.querySelector('input[type="checkbox"]').click());
  expect(stub.gapJudgement).toHaveBeenLastCalledWith("BANK-A", true);
  expect(n.querySelector('[aria-label="评估项 F-01"]')).not.toBeNull();
});
