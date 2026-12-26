// issue 1229（54-v4 交付管理 › 变更 / M6.change）：变更登记册一份表 + 三选一判定 + 累计工期对照合同工期图 + 对照合同基线 + 就地记为变更（六期去人日）。
// 接口打桩，只用虚拟客户 BANK-A。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
const stub = {};
vi.mock("../api.js", async (orig) => ({ ...(await orig()), api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }) }));
const { default: ChangeRegister, chartConclusion } = await import("./ChangeRegister.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; calls.length = 0; for (const k of Object.keys(stub)) delete stub[k]; });
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><ChangeRegister code="BANK-A" /></MemoryRouter>); });
  await tick();
  return el;
}
async function setVal(node, v) {
  const proto = node.tagName === "SELECT" ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  await act(async () => {
    Object.getOwnPropertyDescriptor(proto, "value").set.call(node, v);
    node.dispatchEvent(new Event(node.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
  });
}
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.includes(t));
const exact = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent === t);
const SUMMARY = { counts: { draft: 1 }, contract_duration: 116, duration_effective: 2, duration_pending: 10, baseline: 1,
  conclusion: "已生效变更累计工期 +2 天", series: [{ reg_code: "BG-01", date: "2027-01-05", duration_days: 2, cum: 2 }] };
const ITEMS = [
  { id: 1, reg_code: "BG-01", request: "中期汇报提前一周", kind_name: "时间", origin: "启动会意见", source: "记为变更", impact: { duration_days: 2, deliverables: { add: [], remove: [] } }, affects: [],
    status: "effective", status_name: "已生效", verdict: "adjust", baseline_check: "合同未约定具体日期", verdict_name: "范围内调整", allowed_actions: [] },
  { id: 2, reg_code: "BG-02", request: "新增数据安全考核办法", kind_name: "客户额外需求", origin: "风险部电话", source: "记为变更", impact: { duration_days: 10, deliverables: { add: ["考核办法"], remove: [] } }, affects: ["D6"],
    commercial: true, baseline_check: "超出（范围基线 v1 不含）", status: "draft", status_name: "待项目经理确认", verdict: "", created_by: "u1", allowed_actions: ["clarify", "adjust", "formal", "confirm", "reject"] },
  { id: 3, reg_code: "BG-03", request: "分行补 1 场访谈", kind_name: "范围", origin: "", source: "会议纪要", affects: [],
    status: "agreement", status_name: "待补充协议", verdict: "formal", verdict_name: "正式变更", allowed_actions: ["agreement_signed", "reject"] },
];
const stubAll = (items = ITEMS) => {
  stub.changeOrders = async () => ({ items, summary: SUMMARY, signers: [{ key: "sponsor", name: "项目发起人" }, { key: "security_head", name: "安全负责人" }] });
  stub.decideChangeOrder = async (...a) => { calls.push(["decide", ...a]); return {}; };
  stub.clientFiles = async () => ({ exports: [] });
};

test("登记册一份表（issue 1333 按 54-v4；issue 2033 按 60-v10 补 登记 / 工期影响 / 交付件影响 / 判定列）", async () => {
  stubAll();
  const c = await render();
  const t = c.querySelector('table[aria-label="变更登记表"]');
  expect([...t.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["编号", "登记", "内容", "类型", "来源", "对照基线", "工期影响", "交付件影响", "影响（Agent 评估）", "状态", "判定"]);
  const rows = [...t.querySelectorAll("tbody tr")];
  expect(rows[0].textContent).toContain("范围内调整");
  expect(rows[1].textContent).toContain("工期 +10 天");
  expect(rows[1].textContent).toContain("新增 考核办法");
  expect(c.textContent).not.toContain("人日");
  expect(rows[1].textContent).toContain("超出合同");
  expect(rows[1].textContent).toContain("建议：正式变更");
  expect(rows[1].textContent).toContain("待项目经理评估");
  expect(rows[1].querySelectorAll("td")[5].textContent).toBe("超出（范围基线 v1 不含）");
  expect(rows[0].querySelectorAll("td")[5].textContent).toBe("合同未约定具体日期");
  expect(rows[2].querySelectorAll("td")[5].textContent).toBe("—");               // 旧数据没有对照结论时显示破折号
  expect(rows[2].querySelectorAll("td")[9].textContent).toContain("正式变更");
  expect(rows[2].textContent).toContain("会议纪要");          // 没有来源页时显示登记来源
  expect(t.parentElement.className).toBe("tbl-wrap");
  expect(c.textContent).toContain("范围基线 v1");
});

test("AC-docs-12 三选一判定：超出合同的不能判范围内调整；选定后走 decide 接口带意见", async () => {
  stubAll();
  const c = await render();
  await act(async () => exact(c, "判定").click());
  const dlg = c.querySelector("dialog");
  expect(dlg.getAttribute("aria-label")).toBe("变更判定 · BG-02");
  const opts = [...dlg.querySelectorAll('[role="radio"]')];
  expect(opts.map((o) => o.querySelector("b").textContent)).toEqual(["范围内澄清", "范围内调整", "正式变更"]);
  expect(opts[1].disabled).toBe(true);
  expect(opts[2].getAttribute("aria-checked")).toBe("true");          // 默认选建议
  await act(async () => opts[0].click());
  await act(async () => btn(dlg, "登记变更").click());
  await tick();
  expect(calls).toEqual([["decide", "BANK-A", 2, "clarify", ""]]);
  expect(c.querySelector("dialog")).toBeNull();
});

test("AC-docs-12 没有判定权的成员只看到“待项目经理判定”和原因；待签认的项目经理可点客户已签回", async () => {
  stubAll([{ ...ITEMS[1], allowed_actions: [], blocked_reason: "只有项目经理能判定" }, ITEMS[2]]);
  const c = await render();
  expect(exact(c, "判定")).toBeUndefined();
  expect(c.textContent).toContain("待项目经理判定 · 只有项目经理能判定");
  await act(async () => btn(c, "登记签回").click());
  const dlg = c.querySelector('dialog[aria-label="登记签回 · BG-03"]');
  expect(dlg).toBeTruthy();
  await setVal(dlg.querySelector('input[aria-label="签回日期"]'), "2026-12-01");
  await setVal(dlg.querySelector('select[aria-label="签署人（客户）"]'), "security_head");
  await act(async () => btn(dlg, "确认签回").click());
  await tick();
  expect(calls).toEqual([["decide", "BANK-A", 3, "agreement_signed", "", { signed_on: "2026-12-01", signer: "security_head" }]]);
  expect(c.textContent).toContain("变更单（BG-03）");
});

test("issue 1688：已签回的显示签回日期与签署人；未关的变更可补影响说明", async () => {
  stubAll([{ ...ITEMS[0], status: "effective", verdict: "formal", verdict_name: "正式变更",
    signed: { on: "2026-12-01", signer: "security_head", signer_name: "安全负责人" } }, ITEMS[1]]);
  stub.updateChangeImpact = async (...a) => { calls.push(["impact", ...a]); return {}; };
  const c = await render();
  const rows = [...c.querySelectorAll('table[aria-label="变更登记表"] tbody tr')];
  expect(rows[0].textContent).toContain("2026-12-01 签回 · 安全负责人");
  expect(btn(rows[0], "补影响说明")).toBeUndefined();          // 已生效的不再改影响
  await act(async () => btn(rows[1], "补影响说明").click());
  const dlg = c.querySelector('dialog[aria-label="补影响说明 · BG-02"]');
  expect(dlg.querySelector('input[aria-label="工期影响"]').value).toBe("10");
  expect(dlg.querySelector('input[aria-label="新增交付件"]').value).toBe("考核办法");
  await setVal(dlg.querySelector('input[aria-label="工期影响"]'), "14");
  await setVal(dlg.querySelector('input[aria-label="去掉的交付件"]'), "D2、D3");
  await act(async () => btn(dlg, "保存影响说明").click());
  await tick();
  expect(calls).toEqual([["impact", "BANK-A", 2, { duration_days: 14, deliverables_add: ["考核办法"], deliverables_remove: ["D2", "D3"] }]]);
  expect(c.querySelector("dialog")).toBeNull();
  expect(c.textContent).toContain("BG-02 影响说明已保存");
});

test("累计工期对照合同工期：图 + 一句结论；没有合同工期时只给结论", async () => {
  stubAll();
  let c = await render();
  const fig = c.querySelector('figure[aria-label="累计工期对照合同工期"]');
  expect(fig.querySelector("svg")).toBeTruthy();
  expect(fig.textContent).toContain("合同 116 天");
  expect(fig.querySelector("figcaption").textContent).toBe("合同工期 116 天，已生效变更 +2 → 118 天（+2%）；待判定和待签认的 +10 天若都生效，到 128 天");
  expect(chartConclusion({ contract_duration: 0, conclusion: "x" })).toBe("x");
  act(() => root.unmount()); el.remove();
  stub.changeOrders = async () => ({ items: [], summary: { ...SUMMARY, contract_duration: 0 } });
  c = await render();
  expect(c.querySelector("figure")).toBeNull();
  expect(c.textContent).toContain("已生效变更累计工期 +2 天");
  expect(c.textContent).toContain("变更登记册还是空的");
});

test("AC-docs-11 页头“记为变更”就地开抽屉登记，登记后刷新登记册", async () => {
  stubAll();
  let n = 0;
  stub.changeOrders = async () => { n += 1; return { items: ITEMS, summary: SUMMARY }; };
  stub.registerChange = async (code, body) => { calls.push(["reg", code, body.origin]); return { id: 4, reg_code: "BG-04" }; };
  const c = await render();
  await act(async () => btn(c, "记为变更").click());
  const f = c.querySelector('dialog form[aria-label="记为变更"]');
  const ta = f.querySelector("textarea");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "客户新增一家分行");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => btn(f, "提交项目经理审批").click());
  await tick();
  expect(calls).toEqual([["reg", "BANK-A", "变更登记册"]]);
  expect(c.querySelector("dialog")).toBeNull();
  expect(c.textContent).toContain("已记为变更 BG-04");
  expect(n).toBe(2);
});

test("对照合同基线：抽屉里列合同基线 / 当前 / 变更后，改了的标出", async () => {
  stubAll();
  stub.changeImpact = async (code, id) => {
    calls.push(["impact", code, id]);
    return { locked: true, baseline_version: 1, conclusion: "工期 +10 天（合同 116 天）、新增交付件 1 项",
      rows: [{ key: "schedule.period", label: "起止日", baseline: "2027-01-04 至 2027-04-30", current: "2027-01-04 至 2027-04-30",
        after: "2027-01-04 至 2027-05-10", changed: true }] };
  };
  const c = await render();
  const row = [...c.querySelectorAll('table[aria-label="变更登记表"] tbody tr')][1];
  await act(async () => btn(row, "对照合同基线").click());
  await tick();
  expect(calls).toEqual([["impact", "BANK-A", 2]]);
  const dlg = c.querySelector("dialog");
  expect(dlg.getAttribute("aria-label")).toBe("对照合同基线 · BG-02");
  const t = dlg.querySelector('table[aria-label="对照合同基线"]');
  expect([...t.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["项", "合同基线", "当前", "变更后"]);
  expect(t.querySelector(".u-chip.c-a").textContent).toBe("2027-01-04 至 2027-05-10");
  expect(dlg.textContent).toContain("工期 +10 天（合同 116 天）");
});

test("AC-docs-03 取数失败给重试", async () => {
  stub.changeOrders = async () => { throw new Error("x"); };
  const c = await render();
  expect(c.textContent).toContain("重试");
});
