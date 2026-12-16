// 六期 A217（issue 1504）：驾驶舱 › 进度泳道 › 调整计划四步向导——四步流程、基线虚影、预警深链还原状态、无硬编码颜色。
// 只用虚拟客户 BANK-A。
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: PlanAdjust, STEPS } = await import("./PlanAdjust.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(path = "/project/BANK-A") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><Routes><Route path="*" element={<PlanAdjust code="BANK-A" />} /></Routes></MemoryRouter>); });
  await flush();
  return el;
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const click = async (b) => { await act(async () => { b.dispatchEvent(new MouseEvent("click", { bubbles: true })); }); await flush(); };
const btn = (t) => [...el.querySelectorAll("button, a")].find((b) => b.textContent.includes(t));
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const SEG = (key, name, start, end) => ({ key, name, start, end });
const BASE = [SEG("s1", "启动", "2027-01-04", "2027-01-17"), SEG("s2", "调研", "2027-01-18", "2027-02-07"),
  SEG("s3", "分析", "2027-02-08", "2027-02-28"), SEG("s4", "验收", "2027-03-01", "2027-03-28")];
const STATE = {
  baseline: BASE, current: [...BASE.slice(0, 3), SEG("s4", "验收", "2027-03-08", "2027-04-02")], today: "2027-02-01",
  warning: { text: "关键资料逾期 3 天以上 1 项，可能延期", reason: "client", origin: "2027-02-01" },
  version: 2, reasons: { client: "客户原因", ours: "我方原因", scope: "范围变化", force: "不可抗力" },
  choices: { postpone: "整体顺延", compress: "压缩后续" }, can_edit: true,
};
const impact = (over) => ({ meetings: 1, materials: 1, ledger: 1, tasks: 1, acceptance_moved: true, payment_moved: false,
  over_contract: over, contract_slip_workdays: over ? 4 : 0, preread_short: 0, end: over ? "2027-04-02" : "2027-03-26" });
const plan = (name, label, over) => ({
  name, label, end: impact(over).end, over_contract: over, contract_slip_workdays: over ? 4 : 0, remaining_slip_workdays: 0,
  impact: impact(over), items: [{ key: "meeting:中期汇报", kind: "meeting", name: "中期汇报", old: "2027-02-28", new: "2027-03-05", moved: true, material_cutoff: "2027-02-26" }],
});
const PREVIEW = { reason: "client", reason_label: "客户原因", origin: "2027-02-01", days: 5, contract_end: "2027-03-28",
  recommend: "compress", overdue_kept: [{ key: "ledger:M-02", name: "制度清单", due_on: "2027-01-27", overdue_days: 5 }],
  plans: { postpone: plan("postpone", "整体顺延", true), compress: plan("compress", "压缩后续", false) } };

test("issue 1504 泳道：每段一条当前计划实条 + 一个基线虚框，改过的段实条与虚框错开", async () => {
  stub.planAdjust = () => Promise.resolve(STATE);
  await render();
  const segs = el.querySelectorAll("[data-seg]");
  expect(segs.length).toBe(4);
  for (const g of segs) { expect(g.querySelector("[data-cur]")).toBeTruthy(); expect(g.querySelector("[data-base]")).toBeTruthy(); }
  const s4 = el.querySelector('[data-seg="s4"]');
  expect(s4.querySelector("[data-cur]").getAttribute("x")).not.toBe(s4.querySelector("[data-base]").getAttribute("x"));
  expect(el.textContent).toContain("虚框为基线");
  expect(el.querySelector('[role="dialog"]')).toBeNull();
});

test("issue 1504 四步：选原因与起点 → 两个方案（建议压缩后续）→ 看影响 → 确认，超合同出客户确认文本", async () => {
  stub.planAdjust = () => Promise.resolve(STATE);
  const sent = [];
  stub.planAdjustPreview = (code, body) => { sent.push(["preview", body]); return Promise.resolve(PREVIEW); };
  stub.planAdjustConfirm = (code, body) => { sent.push(["confirm", body]); return Promise.resolve({
    repeat: false, version: { version: 3, change_order: { id: 7, reg_code: "BG-07" } },
    client_text: "【计划调整客户确认】BANK-A 项目超出合同工期", notices: ["【日程变更通知 · 计划 v3】中期汇报改期"] }); };
  await render("/project/BANK-A?adjust=1");
  const dlg = () => el.querySelector('[role="dialog"]');
  expect(dlg().getAttribute("aria-label")).toBe("调整计划 · 四步");
  expect([...dlg().querySelectorAll('[aria-label="步骤"] li')].map((x) => x.textContent.slice(2))).toEqual(STEPS);
  await click(btn("程序算两个方案"));
  expect(sent[0]).toEqual(["preview", { reason: "client", origin: "2027-02-01", days: 5 }]);
  expect(dlg().querySelector('[data-plan="compress"]').textContent).toContain("建议");
  expect(dlg().querySelector('[data-plan="postpone"]').textContent).toContain("超 4 个工作日");
  await act(async () => { dlg().querySelector('input[aria-label="整体顺延"]').click(); });
  await click(btn("看影响"));
  const im = dlg().querySelector('[aria-label="影响预览"]').textContent;
  expect(im).toContain("超合同工期 4 个工作日");
  expect(im).toContain("中期汇报：02-28 → 03-05");
  expect(im).toContain("保留逾期记录");
  await click(btn("下一步：确认"));
  expect(dlg().querySelector('[aria-label="确认说明"]').textContent).toContain("自动登记一条变更");
  await click(btn("确认采用：整体顺延"));
  expect(sent[1]).toEqual(["confirm", { reason: "client", origin: "2027-02-01", days: 5, choice: "postpone" }]);
  expect(dlg().textContent).toContain("已登记变更 BG-07");
  expect(dlg().querySelector('textarea[aria-label="客户确认文本"]').value).toContain("客户确认");
  expect(dlg().textContent).toContain("由人发出");
  expect(el.textContent).not.toMatch(/人日|工时/);
});

test("issue 1504 预警深链：可能延期卡带原因与起点进向导，深链地址还原表单", async () => {
  stub.planAdjust = () => Promise.resolve(STATE);
  await render();
  const card = el.querySelector('[aria-label="可能延期"]');
  expect(card.textContent).toContain("可能延期");
  expect(card.querySelector("button").dataset.deeplink).toBe("adjust=1&reason=client&from=2027-02-01");
  await click(card.querySelector("button"));
  expect(el.querySelector('[role="dialog"]')).toBeTruthy();
  expect(el.querySelector('input[aria-label="起点"]').value).toBe("2027-02-01");
  act(() => root.unmount()); el.remove();
  await render("/project/BANK-A?adjust=1&reason=scope&from=2027-02-10&days=3");
  expect(el.querySelector('select[aria-label="原因"]').value).toBe("scope");
  expect(el.querySelector('input[aria-label="起点"]').value).toBe("2027-02-10");
  expect(el.querySelector('input[aria-label="顺延工作日"]').value).toBe("3");
});

test("issue 1504 不是项目经理：能看方案和影响，确认处只提示由项目经理确认", async () => {
  stub.planAdjust = () => Promise.resolve({ ...STATE, can_edit: false });
  stub.planAdjustPreview = () => Promise.resolve(PREVIEW);
  await render("/project/BANK-A?adjust=1");
  await click(btn("程序算两个方案"));
  await click(btn("看影响"));
  await click(btn("下一步：确认"));
  expect(btn("确认采用")).toBeUndefined();
  expect(el.textContent).toContain("只有本项目项目经理能确认");
});

test("issue 1504 无硬编码颜色：组件源码不写十六进制、rgb 颜色", () => {
  const src = readFileSync(join(process.cwd(), "src", "components", "PlanAdjust.jsx"), "utf8");
  expect(src).not.toMatch(/#[0-9a-fA-F]{3,8}\b|rgba?\(/);
});

test("issue 1504 日程改期深链：工作日数跳过周末，地址带原因、起点与天数", async () => {
  const { workdaysBetween, adjustHref } = await import("./PlanAdjust.jsx");
  expect(workdaysBetween("2027-02-26", "2027-03-05")).toBe(5);       // 周五 → 下周五
  expect(adjustHref("BANK-A", "2027-02-26", 5)).toBe("/project/BANK-A?adjust=1&reason=client&from=2027-02-26&days=5");
  expect(adjustHref("BANK-A", "2027-02-26", 90)).toContain("days=60");
});
