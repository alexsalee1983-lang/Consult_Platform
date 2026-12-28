// 六期 A210（#1497）：统一导入面板——页头与回收页复用同一面板；逐处接受 / 拒绝；旧入口已移除。接口打桩，只用虚拟客户
import { readFileSync, existsSync } from "node:fs";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
const calls = [];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => { calls.push([k, ...a]); return (stub[k] || (() => new Promise(() => {})))(...a); } }),
}));
const real = (await vi.importActual("../api.js")).api;
const { default: ImportPanel, ImportButton } = await import("./ImportPanel.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; calls.length = 0; });
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(t));
const btnIn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.includes(t));
const click = async (b) => { await act(async () => { b.click(); }); await tick(); };
async function drop(c, files) {
  const input = c.querySelector('[aria-label="导入面板"] input[type="file"]');
  Object.defineProperty(input, "files", { value: files, configurable: true });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
  await tick();
}
const src = (p) => readFileSync(new URL(p, import.meta.url), "utf-8");

const EDIT = {
  batch: "abc123", filename: "D4 现状评估报告.docx", format: "docx", type: "edit", type_name: "材料编辑稿", target: "D4",
  status: "matched", note: "", items: [
    { id: "s1", where: "第 1 章 现状", old: "值班 2 人", new: "值班 3 人", source: "EX-0001", status: "matched" },
    { id: "s2", where: "第 2 章 差距", old: "旧", new: "新", source: "EX-0001", status: "conflict" },
  ],
};

test("材料编辑稿：逐处接受 / 拒绝后带同一份文件写回，只传所选", async () => {
  stub.importFile = async () => EDIT;
  let sent;
  stub.importApply = async (...a) => { sent = a; return { target: "D4", changed: [{ seq: 1, version: 3 }], review: true, review_note: "已自动发起质量评审" }; };
  const changed = vi.fn();
  const c = await render(<ImportPanel code="BANK-A" onChanged={changed} />);
  const f = new File(["x"], "D4 现状评估报告.docx");
  await drop(c, [f]);
  const diff = c.querySelector('[aria-label="导入变更集"]');
  expect(diff.textContent).toContain("值班 2 人");
  expect(diff.textContent).toContain("值班 3 人");
  expect(diff.textContent).toContain("EX-0001");
  expect(diff.textContent).toContain("平台里也改过");
  expect(btn(c, "应用到").disabled).toBe(true);
  const row = (w) => c.querySelector(`[aria-label="变更 ${w}"]`);
  await click([...row("第 1 章 现状").querySelectorAll("button")].find((b) => b.textContent === "接受"));
  await click([...row("第 2 章 差距").querySelectorAll("button")].find((b) => b.textContent === "拒绝"));
  expect(diff.textContent).toContain("接受 1 · 拒绝 1");
  await click(btnIn(c, "已接受 1 处"));
  expect(sent).toEqual(["BANK-A", "abc123", f, ["s1"], ["s2"]]);
  expect(changed).toHaveBeenCalled();
  expect(c.textContent).toContain("已写回：第 1 章 v3；已自动发起质量评审");
});

test("写回遇并发修改（409）给出原因；全部接受一键", async () => {
  stub.importFile = async () => EDIT;
  stub.importApply = async () => { throw Object.assign(new Error("导出后平台里已改过第 2 章，请先核对"), { status: 409 }); };
  const c = await render(<ImportPanel code="BANK-A" />);
  await drop(c, [new File(["x"], "a.docx")]);
  await click(btn(c, "全部接受"));
  await click(btnIn(c, "已接受 2 处"));
  expect(c.querySelector('[role="alert"]').textContent).toContain("导出后平台里已改过第 2 章");
});

test("机密级命中整份拦截、别的项目导出拒收：都写明原因", async () => {
  stub.importFile = async (code, f) => {
    if (f.name === "a.docx") throw Object.assign(new Error("x"), { detail: { blocked: true, summary: "命中口令 1 处，整份未收" } });
    throw new Error("这份文件不是本项目导出的：请用本项目导出的模板或文件改好后再导入");
  };
  const c = await render(<ImportPanel code="BANK-A" />);
  await drop(c, [new File(["x"], "a.docx"), new File(["y"], "b.pptx")]);
  expect(c.textContent).toContain("命中口令 1 处，整份未收");
  expect(c.textContent).toContain("用本项目导出的模板");
});

test("客户 Excel 按隐藏编号对上：显示类型与去哪写回，不出逐处写回按钮", async () => {
  stub.importFile = async () => ({ batch: "x1", filename: "问卷.xlsx", type: "questionnaire", type_name: "问卷回填", target: "P-02",
    status: "matched", items: [], note: "已按隐藏编号对上（不看行号，旧版条目也照样对上）；到调研页“导入回填”逐题核对写回" });
  const c = await render(<ImportPanel code="BANK-A" />);
  await drop(c, [new File(["x"], "问卷.xlsx")]);
  expect(c.textContent).toContain("问卷回填");
  expect(c.textContent).toContain("旧版条目也照样对上");
  expect(btn(c, "应用到")).toBeUndefined();
});

test("页头“导入”打开的是同一个导入面板", async () => {
  const c = await render(<ImportButton code="BANK-A" />);
  expect(c.querySelector('[aria-label="导入面板"]')).toBeNull();
  await click(btn(c, "导入"));
  expect(document.querySelector('[aria-label="导入面板"]')).not.toBeNull();
});

test("旧入口已移除：页头、回收页、PPT 改稿都只用统一导入面板", () => {
  expect(existsSync(new URL("./PptReturn.jsx", import.meta.url))).toBe(false);
  for (const k of ["wordReturn", "componentReturn"]) expect(real[k]).toBeUndefined();
  for (const k of ["importFile", "importApply"]) expect(typeof real[k]).toBe("function");
  const all = Object.values(real).map((f) => f.toString()).join("\n");
  for (const gone of ["/word-return", "/component-return"]) expect(all).not.toContain(gone);
  expect(src("../pages/Deliverable.jsx")).toContain("<ImportButton");
  expect(src("../pages/Deliverable.jsx")).not.toMatch(/改完传回|回传 Word 文件/);
  expect(src("./MaterialImport.jsx")).toContain("<ImportPanel");
  expect(src("./MaterialImport.jsx")).not.toMatch(/拖入回收资料|选择回收资料/);
  expect(src("./ComponentEdit.jsx")).not.toMatch(/PptReturn|传回改好的 PPT/);
});

test("issue 1687：项目全景导出件逐项列改动，只读与冲突带说明，写回后报项数", async () => {
  stub.importFile = async () => ({
    batch: "pf1", filename: "BANK-A-项目全景.xlsx", format: "xlsx", type: "panorama", type_name: "项目全景", target: "项目全景",
    status: "matched", note: "已按隐藏编号对上", items: [
      { id: "risks.assumptions", where: "风险假设 › 假设", old: "旧", new: "新", source: "项目全景导出", status: "matched", hint: "" },
      { id: "scope.scope", where: "范围 › 范围", old: "A", new: "B", source: "项目全景导出", status: "readonly", hint: "合同要点只读：走变更登记册" },
    ] });
  let sent;
  stub.importApply = async (...a) => { sent = a; return { target: "项目全景", changed: ["risks.assumptions"], skipped: [], review: null, review_note: "" }; };
  const c = await render(<ImportPanel code="BANK-A" />);
  await drop(c, [new File(["x"], "BANK-A-项目全景.xlsx")]);
  const diff = c.querySelector('[aria-label="导入变更集"]');
  expect(diff.textContent).toContain("只读（走变更）");
  expect(diff.textContent).toContain("走变更登记册");
  const row = c.querySelector('[aria-label="变更 风险假设 › 假设"]');
  await click([...row.querySelectorAll("button")].find((b) => b.textContent === "接受"));
  await click(btnIn(c, "已接受 1 处"));
  expect(sent[3]).toEqual(["risks.assumptions"]);
  expect(c.textContent).toContain("已写回：项目全景 1 项");
});

test("AC-p59-onsite-06、AC-p59-onsite-collect-14（issue 1789）：回收页签导入场次离线记录表，逐处接受后写回，场次变待收尾", async () => {
  stub.importFile = async () => ({
    batch: "s0001", filename: "BANK-A-场次03-离线记录表.xlsx", format: "xlsx", type: "interview", type_name: "访谈记录",
    target: "场次 03 信息科技部", status: "matched", session: 7, note: "已按隐藏场次编号对上场次；写回后场次变“待收尾”",
    items: [{ id: "N-01", where: "速记 01", old: "", new: "证据线索：漏洞扫描报告 2026Q3.xlsx", source: "S7", status: "matched", hint: "" },
      { id: "C-11", where: "题卡 备份记录（CP-1）", old: "", new: "需补证", source: "S7", status: "matched", hint: "" }],
  });
  let sent;
  stub.importApply = async (...a) => { sent = a; return { target: "场次 03", notes: 1, marks: 1, status: "wrap_pending", status_name: "待收尾", changed: [{}, {}] }; };
  const c = await render(<ImportPanel code="BANK-A" />);
  const f = new File(["x"], "BANK-A-场次03-离线记录表.xlsx");
  await drop(c, [f]);
  expect(c.textContent).toContain("归属 场次 03 信息科技部");
  expect(c.querySelector('[aria-label="导入变更集"]').textContent).toContain("漏洞扫描报告 2026Q3.xlsx");
  await click(btn(c, "全部接受"));
  await click(btnIn(c, "已接受 2 处"));
  expect(sent).toEqual(["BANK-A", "s0001", f, ["N-01", "C-11"], []]);
  expect(c.textContent).toContain("已写回：场次 03 速记 1 条、标记 1 处，场次待收尾");
});

// 六期 issue 1816（AC-p59-onsite-collect-11）：回收拖放区三种件型——问卷 Excel 回填、书面追问表（场次确认表）、签回件，
// 都进统一导入抽屉，按件型显示去向；签回件无隐藏编号，进“未对位”选“签回件”后指明按该类型登记，不误归资料台账
test("AC-p59-onsite-collect-11 拖放区三种件型各自识别去向", async () => {
  const RES = {
    "问卷回填.xlsx": { batch: "q1", filename: "问卷回填.xlsx", type: "questionnaire", type_name: "问卷回填", target: "P-02", status: "matched", items: [],
      note: "已按隐藏编号对上（不看行号，旧版条目也照样对上）；到调研页“导入回填”逐题核对写回" },
    "书面追问表.xlsx": { batch: "a1", filename: "书面追问表.xlsx", type: "interview", type_name: "访谈记录", target: "MT-03", status: "matched", items: [],
      note: "已按隐藏编号对上（不看行号，旧版条目也照样对上）；到会议页“导入回填表”逐项确认" },
    "授权书签回.pdf": { batch: "s1", filename: "授权书签回.pdf", type: "", type_name: "", target: "", status: "unmatched", items: [],
      types: [{ type: "material", name: "资料" }, { type: "signback", name: "签回件" }] },
  };
  stub.importFile = async (code, f) => RES[f.name];
  const c = await render(<ImportPanel code="BANK-A" />);
  await drop(c, Object.keys(RES).map((n) => new File(["x"], n)));
  const q = c.querySelector('[aria-label="导入 问卷回填.xlsx"]');
  expect(q.textContent).toContain("问卷回填");
  expect(q.textContent).toContain("到调研页“导入回填”逐题核对写回");
  const a = c.querySelector('[aria-label="导入 书面追问表.xlsx"]');
  expect(a.textContent).toContain("访谈记录");
  expect(a.textContent).toContain("到会议页“导入回填表”逐项确认");
  const un = c.querySelector('[aria-label="未对位"]');
  expect(un.textContent).toContain("授权书签回.pdf");
  const sel = un.querySelector('select[aria-label="授权书签回.pdf 的类型"]');
  await act(async () => { sel.value = "signback"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(un.querySelector('select[aria-label="授权书签回.pdf 的凭证类型"]')).not.toBeNull();   // #1846：手选签回件直接登记
  expect(btn(un, "登记签字凭证")).toBeDefined();
  expect(btn(c, "归入资料台账")).toBeUndefined();
});

// #1846（AC-p59-onsite-collect-11 余项）：书面追问表按隐藏追问编号逐条接受后闭合；签回件认出类型后带签字日期登记签字凭证
test("AC-p59-onsite-collect-11 书面追问表写回闭合追问", async () => {
  let sent;
  stub.importFile = async () => ({ batch: "w1", filename: "BANK-A-书面追问表.xlsx", type: "ask", type_name: "书面追问回复", target: "书面追问表",
    status: "matched", note: "已按隐藏追问编号对上", items: [
      { id: "Z-01", where: "追问 Z-01 · CP-1 · 信息科技部", old: "未闭合", new: "书面答复：漏洞扫描报告", source: "Z-01", status: "matched" },
      { id: "Z-03", where: "追问 Z-03 · CP-3 · 信息科技部", old: "未闭合", new: "已答复", source: "Z-03", status: "readonly", hint: "客户选后补，追问保留" }] });
  stub.importApply = async (...a) => { sent = a; return { target: "书面追问表", closed: 1, dropped: 0, changed: [{}], review_note: "已闭合 1 条" }; };
  const c = await render(<ImportPanel code="BANK-A" />);
  const f = new File(["x"], "BANK-A-书面追问表.xlsx");
  await drop(c, [f]);
  expect(c.textContent).toContain("书面追问回复");
  await click(btn(c, "全部接受"));
  await click(btn(c, "应用到"));
  expect(sent.slice(0, 4)).toEqual(["BANK-A", "w1", f, ["Z-01", "Z-03"]]);   // 只读的后端不写回
  expect(c.textContent).toContain("已写回：书面追问已闭合 1 条");
});

test("AC-p59-onsite-collect-11 签回件认出类型后登记签字凭证", async () => {
  let sent;
  stub.importFile = async () => ({ batch: "g1", filename: "验收单-签字页.pdf", type: "signback", type_name: "签回件", target: "验收单", kind: "acceptance",
    status: "matched", note: "已按文件名认出验收单签回件", items: [{ id: "proof", where: "签字凭证 · 验收单", old: "未登记", new: "已签", source: "文件名", status: "matched" }] });
  stub.importApply = async (...a) => { sent = a; return { target: "验收单", changed: [{}], review_note: "已登记签字凭证（验收单，签字日期 2026-12-01）" }; };
  const c = await render(<ImportPanel code="BANK-A" />);
  const f = new File(["x"], "验收单-签字页.pdf");
  await drop(c, [f]);
  const d = c.querySelector('input[aria-label="签字日期"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(d, "2026-12-01");
    d.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click(btn(c, "登记签字凭证"));
  expect(sent).toEqual(["BANK-A", "g1", f, ["proof"], [], { signed_on: "2026-12-01", pages: "" }]);
  expect(c.textContent).toContain("已登记签字凭证（验收单");
});
