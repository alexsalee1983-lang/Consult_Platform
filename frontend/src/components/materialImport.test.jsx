// 六期 #1232（收口 #1204 项目侧）：回收 › 资料 导入栏（A108 拖入、催收）与 立项 › 授权签回（A104 签字页、承诺日期）。接口打桩，只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => (stub[k] || (() => new Promise(() => {})))(...a) }),
}));
const { default: MaterialImport, detailText } = await import("./MaterialImport.jsx");
const { SignBack } = await import("./Intake.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(t));
const click = async (b) => { await act(async () => { b.click(); }); await tick(); };

const LEDGER = {
  items: [{ code: "R-07", name: "数据管理办法", provider: "科技部", required: true, status: "missing", overdue: true, due_on: "2027-01-05" }],
  counts: { stored: 3, missing: 1 }, required_open: 1, unlinked: ["E-09"], overdue: 1, followups: [], refusal: "",
  chases: [{ id: 5, items: ["R-07"], status: "drafted", status_name: "待审", body: "请于本周提供数据管理办法。" }],
};

test("资料回流：汇总一行；点开拖入多份，逐份显示归入与结果（机密级拦截给原因）", async () => {
  stub.materials = async () => LEDGER;
  const sent = [];
  stub.materialsIntake = async (code, files) => {
    sent.push([code, files.length]);
    return { results: [
      { filename: "数据管理办法.docx", item_code: "R-07", item_name: "数据管理办法", result: "stored", evidence_code: "E-10" },
      { filename: "附件3.xlsx", item_code: "", item_name: "", result: "blocked", detail: { blocked: true, categories: ["口令"] } },
    ], ledger: { ...LEDGER, overdue: 0, counts: { stored: 4 } } };
  };
  const c = await render(<MaterialImport code="BANK-A" />);
  const bar = c.querySelector('[aria-label="资料回流"]');
  expect(bar.textContent).toContain("资料台账 1 项");
  expect(bar.textContent).toContain("已回收 3");
  expect(bar.textContent).toContain("逾期 1");
  expect(bar.textContent).toContain("E-09");   // 未挂清单项
  expect(c.querySelector('[aria-label="回收投放区"]')).toBeNull();
  await click(btn(c, "导入文件夹 / 压缩包 / 离线包"));
  // 六期 A210：投放区就是统一导入面板；没有隐藏编号的进未对位，默认类型“资料”，归入资料台账
  expect(c.querySelector('[aria-label="回收投放区"] [aria-label="导入面板"]')).not.toBeNull();
  const TYPES = [{ type: "material", name: "资料" }, { type: "signback", name: "签回件" }];
  stub.importFile = async (code, f) => ({ batch: `b-${f.name}`, filename: f.name, status: "unmatched", items: [], types: TYPES, type: "" });
  const input = c.querySelector('input[type="file"]');
  expect(input.multiple).toBe(true);
  const files = [new File(["x"], "数据管理办法.docx"), new File(["y"], "附件3.xlsx")];
  Object.defineProperty(input, "files", { value: files });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
  await tick();
  expect(c.querySelector('[aria-label="未对位"]').textContent).toContain("未对位 2 份");
  await click(btn(c, "归入资料台账（2 份）"));
  expect(sent).toEqual([["BANK-A", 2]]);
  const res = c.querySelector('[aria-label="本次导入结果"]').textContent;
  expect(res).toContain("本次 2 份 · 已入库 1 · 拦截 1 · 未挂项 1");
  expect(res).toContain("R-07 数据管理办法");
  expect(res).toContain("E-10");
  expect(res).toContain("机密级拦截");
  expect(res).toContain("命中：口令");
});

test("授权未签回或严格档：导入入口灰掉并写原因", async () => {
  stub.materials = async () => ({ ...LEDGER, refusal: "附件三未签回，客户资料暂不接收", chases: [] });
  const c = await render(<MaterialImport code="BANK-A" />);
  expect(btn(c, "导入文件夹 / 压缩包 / 离线包").disabled).toBe(true);
  expect(c.textContent).toContain("附件三未签回");
});

test("催收：逾期项起草催收函；拟好的审过发接口人", async () => {
  stub.materials = async () => LEDGER;
  const calls = [];
  stub.chaseMaterials = async (code) => { calls.push(["chase", code]); return {}; };
  stub.sendMaterialChase = async (code, id) => { calls.push(["send", code, id]); return {}; };
  const c = await render(<MaterialImport code="BANK-A" />);
  await click(btn(c, "起草催收（1）"));
  expect(c.querySelector('[aria-label="催收函"]').textContent).toContain("请于本周提供数据管理办法");
  await click(btn(c, "审过，登记已发接口人"));
  expect(calls).toEqual([["chase", "BANK-A"], ["send", "BANK-A", 5]]);
});

test("detailText：字符串、带 message、命中类别都能读", () => {
  expect(detailText("重复")).toBe("重复");
  expect(detailText({ message: "格式不支持" })).toBe("格式不支持");
  expect(detailText({ categories: ["密钥", "IP 规划"] })).toBe("命中：密钥、IP 规划");
  expect(detailText(null)).toBe("");
});

test("授权签回：上传签字页核验，不过给原因；登记承诺签回日期；逾期标红", async () => {
  const calls = [];
  stub.uploadSignature = async (code, f) => { calls.push(["sig", code, f.name]); return { passed: false, reasons: ["缺附件三签字", "签署日期晚于今天"] }; };
  stub.setSignPromise = async (code, due) => { calls.push(["due", code, due]); return {}; };
  const run = async (fn) => { await fn(); };
  const c = await render(<SignBack code="BANK-A" strict={false} promise={{ due: "2027-01-03", overdue: true }} run={run} />);
  expect(c.textContent).toContain("承诺签回 2027-01-03 · 已逾期");
  expect(c.querySelector(".u-chip.c-r")).toBeTruthy();
  const up = btn(c, "上传签字页核验");
  expect(up.disabled).toBe(true);
  const fin = c.querySelector('input[aria-label="签字页"]');
  Object.defineProperty(fin, "files", { value: [new File(["s"], "签字页.pdf")] });
  await act(async () => { fin.dispatchEvent(new Event("change", { bubbles: true })); });
  await click(btn(c, "上传签字页核验"));
  expect(c.querySelector('[role="alert"]').textContent).toContain("缺附件三签字；签署日期晚于今天");
  const din = c.querySelector('input[aria-label="承诺签回日期"]');
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  await act(async () => { setter.call(din, "2027-01-08"); din.dispatchEvent(new Event("input", { bubbles: true })); });
  await click(btn(c, "登记承诺日期"));
  expect(calls).toEqual([["sig", "BANK-A", "签字页.pdf"], ["due", "BANK-A", "2027-01-08"]]);
});

test("严格档：签字页留在客户现场，不出上传，只登记承诺日期", async () => {
  const c = await render(<SignBack code="GRID-B" strict promise={null} run={async (f) => f()} />);
  expect(c.querySelector('input[aria-label="签字页"]')).toBeNull();
  expect(btn(c, "登记承诺日期")).toBeTruthy();
});

test("逐项登记：改状态（替代须写说明、已入库须给资料编号）、登记与清除承诺提供日期", async () => {
  stub.materials = async () => LEDGER;
  const calls = [];
  stub.markMaterial = async (code, item, body) => { calls.push(["mark", code, item, body]); return {}; };
  stub.setMaterialDue = async (code, item, due) => { calls.push(["due", code, item, due]); return {}; };
  const c = await render(<MaterialImport code="BANK-A" />);
  expect(c.querySelector('[aria-label="逐项登记"]')).toBeNull();
  await click(btn(c, "逐项登记"));
  const t = c.querySelector('table[aria-label="逐项登记"]');
  expect(t.textContent).toContain("R-07");
  expect(t.textContent).toContain("2027-01-05");
  expect(t.textContent).toContain("逾期");
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  const sel = c.querySelector('select[aria-label="R-07 状态"]');
  await act(async () => { sel.value = "substitute"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(btn(c, "保存状态").disabled).toBe(true);   // 替代 / 不适用须写说明
  const note = c.querySelector('input[aria-label="R-07 说明"]');
  await act(async () => { setter.call(note, "以制度汇编第三章替代"); note.dispatchEvent(new Event("input", { bubbles: true })); });
  await click(btn(c, "保存状态"));
  await act(async () => { sel.value = "stored"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(btn(c, "保存状态").disabled).toBe(true);   // 已入库须给资料编号
  const ev = c.querySelector('input[aria-label="R-07 资料编号"]');
  await act(async () => { setter.call(ev, "D-03"); ev.dispatchEvent(new Event("input", { bubbles: true })); });
  await click(btn(c, "保存状态"));
  const due = c.querySelector('input[aria-label="R-07 承诺提供日期"]');
  await act(async () => { setter.call(due, "2027-01-12"); due.dispatchEvent(new Event("input", { bubbles: true })); });
  await click(btn(c, "登记日期"));
  await click(btn(c, "清除日期"));
  expect(calls).toEqual([
    ["mark", "BANK-A", "R-07", { status: "substitute", note: "以制度汇编第三章替代", evidence_code: "" }],
    ["mark", "BANK-A", "R-07", { status: "stored", note: "以制度汇编第三章替代", evidence_code: "D-03" }],
    ["due", "BANK-A", "R-07", "2027-01-12"],
    ["due", "BANK-A", "R-07", null],
  ]);
});

test("issue 2194（总成 2.7）：台账改状态先显示新状态；失败回滚并给“没保存上 · 原因 · 重试”", async () => {
  stub.materials = async () => LEDGER;
  let release;
  stub.markMaterial = vi.fn(() => new Promise((ok, no) => { release = { ok, no }; }));
  const c = await render(<MaterialImport code="BANK-A" />);
  await click(btn(c, "逐项登记"));
  const cap = () => c.querySelector('table[aria-label="逐项登记"] .cap').textContent;
  expect(cap()).toBe("未提供");
  const sel = c.querySelector('select[aria-label="R-07 状态"]');
  await act(async () => { sel.value = "offline"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  await click(btn(c, "保存状态"));
  expect(cap()).toBe("已收未传");                                         // 服务端还没回，本地先变
  await act(async () => { release.no(new Error("网络不通")); }); await tick();
  expect(cap()).toBe("未提供");                                           // 回滚
  const alert = c.querySelector('[aria-label="逐项登记"] [role="alert"]');
  expect(alert.textContent).toContain("没保存上 · 网络不通");
  stub.markMaterial = vi.fn(async () => ({}));
  await click(btn(alert, "重试"));
  expect(stub.markMaterial).toHaveBeenCalledWith("BANK-A", "R-07", { status: "offline", note: "", evidence_code: "" });
  expect(c.querySelector('[aria-label="逐项登记"] [role="alert"]')).toBeNull();
});

test("资料回流（issue 1336）：基线表 清单项/提供人/截止/状态常显；没挂项的资料列为待你确认，选清单项确认归入", async () => {
  stub.materials = async () => LEDGER;
  const calls = [];
  stub.markMaterial = async (...a) => { calls.push(a); return {}; };
  const c = await render(<MaterialImport code="BANK-A" />);
  expect(c.querySelector("b").textContent).toBe("资料回流");
  const base = c.querySelector('[aria-label="资料清单基线表"]');
  expect([...base.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["清单项", "提供人", "截止", "状态"]);
  expect(base.textContent).toContain("R-07 数据管理办法");
  expect(base.textContent).toContain("科技部");
  expect(base.textContent).toContain("01-05");
  expect(base.textContent).toContain("逾期");
  const pend = c.querySelector('[aria-label="待你确认"]');
  expect(pend.textContent).toContain("待你确认 1");
  expect(pend.textContent).toContain("E-09");
  const ok = btn(pend, "确认归入");
  expect(ok.disabled).toBe(true);
  const sel = pend.querySelector("select");
  await act(async () => { sel.value = "R-07"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  await click(btn(pend, "确认归入"));
  expect(calls).toEqual([["BANK-A", "R-07", { status: "stored", note: "", evidence_code: "E-09" }]]);
});

test("资料回流（issue 1345）：不属于清单的资料点“不入库”（不删）；标了的单列，可撤销", async () => {
  const calls = [];
  let led = LEDGER;
  stub.materials = async () => led;
  stub.excludeMaterial = async (...a) => { calls.push(["ex", ...a]); led = { ...LEDGER, unlinked: [], excluded: ["E-09"] }; return led; };
  stub.includeMaterial = async (...a) => { calls.push(["in", ...a]); led = { ...LEDGER, excluded: [] }; return led; };
  const c = await render(<MaterialImport code="BANK-A" />);
  await click(btn(c.querySelector('[aria-label="待你确认"]'), "不入库"));
  expect(calls).toEqual([["ex", "BANK-A", "E-09"]]);
  expect(c.querySelector('[aria-label="待你确认"]')).toBeNull();
  const ex = c.querySelector('[aria-label="不入库"]');
  expect(ex.textContent).toContain("E-09");
  await click(btn(ex, "撤销"));
  expect(calls[1]).toEqual(["in", "BANK-A", "E-09"]);
  expect(c.querySelector('[aria-label="待你确认"]').textContent).toContain("E-09");
});
