// issue 1606（A249；总成 v3.5 2.10 动作表“定稿”、2.11 第 7 条“定稿弹框按签 / 审 / 看 / 免分级”；v10 “定稿 · 按审阅级分级”）。
// 签：定稿链 + 输入项目代号二次确认；审：有未通过段不能定稿；看：勾已阅即定稿；免：不渲染定稿按钮。只用虚拟客户 BANK-A。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { finalCheck, selfCheckWhy, TIERS } from "./bench/workbench.js";
import Workbench from "./components/Workbench.jsx";

const mocks = vi.hoisted(() => ({ reviewTier: vi.fn(), finalize: vi.fn(), reviewPass: vi.fn(), reviewBulkPass: vi.fn() }));
vi.mock("./api.js", () => ({ api: mocks }));
const { useFinal } = await import("./bench/useFinal.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = el = null; vi.clearAllMocks(); });
const btn = (txt, scope = el) => [...scope.querySelectorAll("button")].find((b) => b.textContent.trim() === txt);
const click = async (b) => { await act(async () => { b.click(); }); };
const type = async (inp, v) => {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(inp, v);
    inp.dispatchEvent(new Event("input", { bubbles: true }));
  });
};
const MEMBERS = [{ username: "pm1", display_name: "项目经理甲", project_role: "manager" }];
const TABS = [{ key: "doc", name: "差距分析报告", form: "doc", items: [{ id: "p1", text: "现状概述。" }] }];
const dlg = () => el.querySelector("dialog[aria-label='定稿 · 差距分析报告']");

test("纯逻辑：四级说明与能否确认", () => {
  expect(Object.values(TIERS).map((t) => t.name)).toEqual(["签", "审", "看", "免"]);
  expect(finalCheck("exempt").ok).toBe(false);
  expect(finalCheck("review", { pending: 2 })).toEqual({ ok: false, why: expect.stringContaining("还有 2 段") });
  expect(finalCheck("review", { pending: 0 }).ok).toBe(true);
  expect(finalCheck("glance").ok).toBe(false);
  expect(finalCheck("glance", { seen: true }).ok).toBe(true);
  expect(finalCheck("sign", { chain: { ok: false } }).why).toContain("团队表");
  expect(finalCheck("sign", { code: "BANK-A", typed: "BANK" }).ok).toBe(false);
  expect(finalCheck("sign", { code: "BANK-A", typed: "BANK-A" }).ok).toBe(true);
});

test("AC-p59-survey-prep-26：签级：定稿链 + 输入项目代号二次确认后才能确认", async () => {
  const onFinal = vi.fn();
  await render(<Workbench title="差距分析报告" tabs={TABS} members={MEMBERS} level="sign" projectCode="BANK-A" onFinal={onFinal} />);
  await click(btn("定稿"));
  expect(dlg().querySelector("[data-level=sign]").textContent).toContain("签级");
  expect(dlg().textContent).toContain("签署 · 项目经理甲");
  expect(btn("确认定稿", dlg()).disabled).toBe(true);
  await type(dlg().querySelector("input[aria-label=二次确认]"), "BANK-A");
  expect(btn("确认定稿", dlg()).disabled).toBe(false);
  await click(btn("确认定稿", dlg()));
  expect(onFinal).toHaveBeenCalledWith(expect.objectContaining({ ok: true }), "sign");
});

test("审级：有未通过段不能定稿，全部通过可定稿；不出定稿链与二次确认", async () => {
  await render(<Workbench title="差距分析报告" tabs={TABS} members={MEMBERS} level="review" pending={2} projectCode="BANK-A" onFinal={vi.fn()} />);
  await click(btn("定稿"));
  expect(dlg().querySelector("[data-level=review]").textContent).toContain("审级");
  expect(dlg().textContent).toContain("还有 2 段");
  expect(dlg().querySelector("input[aria-label=二次确认]")).toBeNull();
  expect(btn("确认定稿", dlg()).disabled).toBe(true);
  act(() => root.unmount());
  const onFinal = vi.fn();
  await render(<Workbench title="差距分析报告" tabs={TABS} members={MEMBERS} level="review" pending={0} onFinal={onFinal} />);
  await click(btn("定稿"));
  await click(btn("确认定稿", dlg()));
  expect(onFinal).toHaveBeenCalledWith(expect.anything(), "review");
});

test("看级：勾“已阅”即定稿，不需签字", async () => {
  const onFinal = vi.fn();
  await render(<Workbench title="差距分析报告" tabs={TABS} members={MEMBERS} level="glance" onFinal={onFinal} />);
  await click(btn("定稿"));
  expect(dlg().textContent).toContain("不需签字");
  expect(btn("确认定稿", dlg()).disabled).toBe(true);
  await click(dlg().querySelector("input[aria-label=已阅]"));
  await click(btn("确认定稿", dlg()));
  expect(onFinal).toHaveBeenCalledWith(expect.anything(), "glance");
});

test("AC-p59-survey-prep-26：免级：不渲染定稿按钮，标“免级 · 程序产出”", async () => {
  await render(<Workbench title="差距分析报告" tabs={TABS} members={MEMBERS} level="exempt" onFinal={vi.fn()} />);
  expect(btn("定稿")).toBeUndefined();
  expect(el.textContent).toContain("免级 · 程序产出");
});

test("useFinal：取审阅级与未通过段数，定稿调后端按级入口；取不到按签级", async () => {
  mocks.reviewTier.mockResolvedValue({ level: "review", sections: [{ seq: 1, version: 2, passed: true }, { seq: 2, version: 1, passed: false }, { seq: 3, version: 0, passed: false }] });
  mocks.finalize.mockResolvedValue({ result: "finalized", level: "review" });
  let got;
  function Probe() { got = useFinal("BANK-A", "D4"); return null; }
  await render(<Probe />);
  expect(mocks.reviewTier).toHaveBeenCalledWith("BANK-A", "D4");
  expect([got.level, got.pending]).toEqual(["review", 1]);
  await act(async () => { await got.finalize(); });
  expect(mocks.finalize).toHaveBeenCalledWith("BANK-A", "D4");
  act(() => root.unmount());
  mocks.reviewTier.mockRejectedValue(new Error("x"));
  await render(<Probe />);
  expect([got.level, got.pending]).toEqual(["sign", 0]);
});

// #1724 走查阻断：审级材料此前界面上没有“通过”入口（review/pass、review/bulk-pass 前端零引用），D1/D2 等审级定稿永远 409。
test("审级：定稿弹框逐段“通过”与批量通过与基线一致的段", async () => {
  const onPass = vi.fn().mockResolvedValue({}), onBatchPass = vi.fn().mockResolvedValue({});
  const sections = [{ seq: 1, title: "现状", version: 2, passed: true }, { seq: 2, title: "差距", version: 1, passed: false }];
  await render(<Workbench title="差距分析报告" tabs={TABS} members={MEMBERS} level="review" pending={1} sections={sections}
    bulkPassable={1} onPass={onPass} onBatchPass={onBatchPass} onFinal={vi.fn()} />);
  await click(btn("定稿"));
  const list = dlg().querySelector("[aria-label=待审核段]");
  expect(list.textContent).toContain("第 2 章 差距");
  expect(list.textContent).not.toContain("现状");
  await click(btn("通过", list));
  expect(onPass).toHaveBeenCalledWith(2);
  await click(btn("批量通过与基线一致的 1 段", dlg()));
  expect(onBatchPass).toHaveBeenCalled();
});

test("useFinal：通过与批量通过调后端并以返回的审阅级刷新未通过段数", async () => {
  mocks.reviewTier.mockResolvedValue({ level: "review", bulk_passable: 1, sections: [{ seq: 1, version: 1, passed: false }, { seq: 2, version: 1, passed: false }] });
  mocks.reviewPass.mockResolvedValue({ level: "review", bulk_passable: 1, sections: [{ seq: 1, version: 1, passed: false }, { seq: 2, version: 1, passed: true }] });
  mocks.reviewBulkPass.mockResolvedValue({ level: "review", bulk_passable: 0, sections: [{ seq: 1, version: 1, passed: true }, { seq: 2, version: 1, passed: true }] });
  let got;
  function Probe() { got = useFinal("BANK-A", "D1"); return null; }
  await render(<Probe />);
  expect([got.pending, got.bulkPassable, got.sections.length]).toEqual([2, 1, 2]);
  await act(async () => { await got.onPass(2); });
  expect(mocks.reviewPass).toHaveBeenCalledWith("BANK-A", "D1", 2);
  expect(got.pending).toBe(1);
  await act(async () => { await got.onBatchPass(); });
  expect(mocks.reviewBulkPass).toHaveBeenCalledWith("BANK-A", "D1");
  expect([got.pending, got.bulkPassable]).toEqual([0, 0]);
});

// issue 2477（总成附录 C 各工序页“定稿”前置：草稿通过自检）：没过自检置灰，悬停列未过项；取不到自检结果不拦（后端定稿仍按级把关）。
test("定稿前置：草稿没过自检置灰、悬停列未过项；通过或没给结果照常", async () => {
  expect(selfCheckWhy(null)).toBe("");
  expect(selfCheckWhy({ passed: true, missing: [] })).toBe("");
  expect(selfCheckWhy({ passed: false, missing: ["第 1 章 · 口径冲突", "第 3 章 · 保密"] })).toBe("草稿未通过自检：第 1 章 · 口径冲突；第 3 章 · 保密");
  await render(<Workbench title="差距分析报告" tabs={TABS} members={MEMBERS} level="review" onFinal={vi.fn()}
    selfCheck={{ passed: false, missing: ["第 1 章 · 口径冲突"] }} />);
  expect(btn("定稿").disabled).toBe(true);
  expect(btn("定稿").title).toContain("第 1 章 · 口径冲突");
  expect(el.textContent).toContain("草稿未通过自检");
  act(() => root.unmount()); el.remove();
  await render(<Workbench title="差距分析报告" tabs={TABS} members={MEMBERS} level="review" onFinal={vi.fn()} selfCheck={{ passed: true, missing: [] }} />);
  expect(btn("定稿").disabled).toBe(false);
});

test("useFinal：带出后端审阅级视图里的自检结果", async () => {
  mocks.reviewTier.mockResolvedValue({ level: "sign", self_check: { passed: false, missing: ["还没有完成的质量评审"] } });
  let got;
  function Probe() { got = useFinal("BANK-A", "D4"); return null; }
  await render(<Probe />);
  expect(got.selfCheck).toEqual({ passed: false, missing: ["还没有完成的质量评审"] });
});
