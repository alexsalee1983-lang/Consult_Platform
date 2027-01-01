// issue 2032（60-v10 deletions A-3-2～A-3-5）：资料删除页英雄区步骤图 + 待终确认件数 + 终确认 / 退回，删除范围条形图，删除记录表。
// 接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "lead1", roles: ["project_lead"] } }) }));
const { default: Deletions } = await import("./Deletions.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const base = { tier: "standard", kind: "closing", overdue: false, flowback_allowed: true, counts: {}, allowed_actions: ["confirm"] };
const PEND = { ...base, id: 8, project_code: "INS-D", status: "pending", requested_by: "pm1", requested_at: "2027-01-06T02:00:00Z",
  due_by: "2027-01-20", confirmed_by: "", confirmed_at: null, certificate_no: "" };
const DONE = { ...base, id: 5, project_code: "EDU-F", status: "done", requested_by: "pm2", requested_at: "2026-11-24T02:00:00Z",
  due_by: "2026-12-01", confirmed_by: "lead1", confirmed_at: "2026-11-25T02:00:00Z", certificate_no: "DC-2026-004", counts: { files: 3 } };

test("英雄区：两步分人担责步骤图（发起 → 终确认 → 确认书 → 客户签收）、待终确认件数、终确认删除… / 退回", async () => {
  stub.deletions = vi.fn(async () => [PEND, DONE]);
  stub.deletion = vi.fn(async () => ({ ...PEND, pending_counts: { files: 12, deliverables: 4 } }));
  const c = await render(<Deletions />);
  const hero = c.querySelector('[aria-label="删除进度"]');
  expect(hero).not.toBeNull();
  const steps = hero.querySelector('svg[role="img"][aria-label="两步分人担责"]');
  expect([...steps.querySelectorAll("[data-st]")].map((g) => `${g.getAttribute("data-st")}|${g.textContent}`)).toEqual([
    expect.stringMatching(/^done\|项目经理发起pm1 01-06/),
    expect.stringMatching(/^mine\|业务负责人终确认待你确认/),
    expect.stringMatching(/^wait\|生成删除确认书/),
    expect.stringMatching(/^wait\|客户签收/),
  ]);
  expect(hero.querySelector(".kpi-v").textContent).toBe("1");
  expect(hero.textContent).toContain("INS-D");
  const btn = (t) => [...hero.querySelectorAll("button")].find((b) => b.textContent === t);
  expect(btn("终确认删除…")).toBeTruthy();
  expect(btn("退回")).toBeTruthy();
  await act(async () => btn("终确认删除…").click());
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(c.querySelector('[aria-label="删除申请 8"]').textContent).toContain("终确认删除");
});

test("删除范围条形图按待删计数画（只画有数的类），删除记录表 确认书 | 项目 | 发起 | 终确认 | 客户签收", async () => {
  stub.deletions = vi.fn(async () => [PEND, DONE]);
  stub.deletion = vi.fn(async () => ({ ...PEND, pending_counts: { files: 12, deliverables: 4 } }));
  const c = await render(<Deletions />);
  const scope = c.querySelector('[aria-label="删除范围"]');
  expect(scope.querySelector("h3").textContent).toBe("删除范围");
  const bars = scope.querySelectorAll('svg[role="img"] [data-k]');
  expect([...bars].map((b) => b.getAttribute("data-k"))).toEqual(["files", "deliverables"]);
  expect(scope.querySelector(".chartnote").textContent).toContain("2 类共 16 项");
  const rec = c.querySelector('[aria-label="删除记录"]');
  expect(rec.querySelector("h3").textContent).toBe("删除记录");
  expect([...rec.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["确认书", "项目", "发起", "终确认", "客户签收"]);
  const rows = [...rec.querySelectorAll("tbody tr")].map((tr) => [...tr.querySelectorAll("td")].map((td) => td.textContent));
  expect(rows).toEqual([["—", "INS-D", "pm1 01-06", "待确认", "—"], ["DC-2026-004", "EDU-F", "pm2 11-24", "lead1 11-25", "待客户签收"]]);
  expect(rec.textContent).toContain("审计只记确认书编号、计数与哈希，不记客户原文");
});

test("审计员只读：有步骤图与记录表，没有终确认 / 退回按钮；没有申请时版面不变（issue 2583：步骤全待、范围 0 条、记录表空行）", async () => {
  stub.deletions = vi.fn(async () => [PEND]);
  stub.deletion = vi.fn(async () => ({ ...PEND, pending_counts: {} }));
  const c = await render(<Deletions readOnly />);
  const hero = c.querySelector('[aria-label="删除进度"]');
  expect(hero.querySelector('svg[role="img"]')).not.toBeNull();
  expect(hero.querySelectorAll("button")).toHaveLength(0);
  expect(hero.querySelector('[data-st="wait"]').textContent).toContain("业务负责人终确认");
  act(() => root.unmount()); el.remove();
  stub.deletions = vi.fn(async () => []);
  const c2 = await render(<Deletions />);
  const hero2 = c2.querySelector('[aria-label="删除进度"]');
  expect([...hero2.querySelectorAll("[data-st]")].map((g) => g.getAttribute("data-st"))).toEqual(["wait", "wait", "wait", "wait"]);
  expect(hero2.querySelectorAll("button")).toHaveLength(0);
  const scope = c2.querySelector('[aria-label="删除范围"] svg[data-ch="hbar"]');
  expect(scope.querySelectorAll("[data-k]").length).toBeGreaterThan(0);
  expect(c2.querySelector('[aria-label="删除范围"] .chartnote').textContent).toContain("没有要删除的内容");
  expect(c2.querySelector('[aria-label="删除记录"] tbody').textContent).toBe("没有删除记录");
});
