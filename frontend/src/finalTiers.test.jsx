// issue 1606（A249；总成 v3.5 2.10 动作表“定稿”、2.11 第 7 条“定稿弹框按签 / 审 / 看 / 免分级”；v10 “定稿 · 按审阅级分级”）。
// 签：定稿链 + 输入项目代号二次确认；审：有未通过段不能定稿；看：勾已阅即定稿；免：不渲染定稿按钮。只用虚拟客户 BANK-A。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { finalCheck, TIERS } from "./bench/workbench.js";
import Workbench from "./components/Workbench.jsx";

const mocks = vi.hoisted(() => ({ reviewTier: vi.fn(), finalize: vi.fn() }));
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

test("签级：定稿链 + 输入项目代号二次确认后才能确认", async () => {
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

test("免级：不渲染定稿按钮，标“免级 · 程序产出”", async () => {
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
