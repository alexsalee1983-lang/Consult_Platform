// 六期 D10（#1160）：对客文件统一工作台工具条。接口打桩，只用虚拟数据（BANK-A）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: ClientFileBench, latestExport, mergeHunks } = await import("./ClientFileBench.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = null; el = null; for (const k in stub) delete stub[k]; });

const EXPORTS = [
  { kind: "change_order", ref: "3", version: 1, at: "2027-01-10T09:00:00", actor: "pm1", sha256: "aaaa1111bbbb2222" },
  { kind: "weekly", ref: "", version: 2, at: "2027-01-09T10:30:00", actor: "pm1", sha256: "cccc3333dddd4444" },
  { kind: "weekly", ref: "", version: 1, at: "2027-01-02T10:30:00", actor: "pm1", sha256: "eeee5555ffff6666" },
];

test("latestExport 按类别和编号取最新一次登记", () => {
  expect(latestExport(EXPORTS, "weekly").version).toBe(2);
  expect(latestExport(EXPORTS, "change_order", 3).sha256).toBe("aaaa1111bbbb2222");
  expect(latestExport(EXPORTS, "change_order", 4)).toBeNull();
});

test("工具条四件事：版本与登记、在线编辑、导入离线修改与批注、导出后提示已登记", async () => {
  let ledgerCalls = 0;
  stub.clientFiles = () => { ledgerCalls += 1; return Promise.resolve({ exports: EXPORTS }); };
  const edits = [];
  const adopted = [];
  stub.clientFileImport = (code, kind, file, opt) => {
    edits.push([code, kind, opt.base]);
    return Promise.resolve({ added: ["本周完成访谈 4 场"], removed: ["本周完成访谈 3 场"], comments: [{ text: "请核对场次" }], text: "离线稿全文" });
  };
  const exported = [];
  const c = await render(<ClientFileBench code="BANK-A" kind="weekly" title="周报" base="当前正文" onAdopt={(t) => adopted.push(t)}
    onEdit={() => edits.push("edit")} onExport={() => { exported.push(1); return Promise.resolve({ name: "BANK-A-项目周报.docx", version: 3 }); }} />);
  expect(c.textContent).toContain("v2");
  expect(c.textContent).not.toContain("统一工作台");        // 六期 #1199 #17
  expect(c.textContent).toContain("哈希 cccc3333");
  const btn = (t) => [...c.querySelectorAll("button")].find((x) => x.textContent.startsWith(t));
  await act(async () => { btn("在线编辑").click(); });
  expect(edits).toEqual(["edit"]);

  const input = c.querySelector("input[aria-label='导入离线修改：周报']");
  Object.defineProperty(input, "files", { value: [new File(["x"], "w.docx")] });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(edits[1]).toEqual(["BANK-A", "weekly", "当前正文"]);
  expect(c.textContent).toContain("新增 1 段，删去 1 段");
  expect(c.textContent).toContain("删去 本周完成访谈 3 场");
  await act(async () => { btn("采用离线稿").click(); });
  expect(adopted).toEqual(["离线稿全文"]);

  const ci = c.querySelector("input[aria-label='导入客户批注：周报']");
  Object.defineProperty(ci, "files", { value: [new File(["x"], "w.docx")] });
  await act(async () => { ci.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(c.textContent).toContain("客户批注 1 条");
  expect(c.textContent).toContain("请核对场次");

  await act(async () => { btn("导出").click(); });
  expect(exported).toEqual([1]);
  expect(c.textContent).toContain("已导出 BANK-A-项目周报.docx（v3，已自动登记）");
  expect(c.textContent).toContain("平台不发邮件");
  expect(ledgerCalls).toBe(2);                     // 导出后刷新登记
});

test("Excel 类（离线确认表）不出 Word 导入按钮；未导出显示“未导出”", async () => {
  stub.clientFiles = () => Promise.resolve({ exports: [] });
  const c = await render(<ClientFileBench code="BANK-A" kind="offline" title="离线确认表" fileRef={5} importable={false}
    onExport={() => Promise.resolve({})} />);
  expect(c.textContent).toContain("未导出");
  expect(c.querySelector("input[type='file']")).toBeNull();
});

test("单1199 #8 外发登记取数失败：提示没取到并可重试，不显示“未导出”；操作失败用 .err role=alert", async () => {
  let n = 0;
  stub.clientFiles = () => (n++ ? Promise.resolve({ exports: EXPORTS }) : Promise.reject(new Error("boom")));
  stub.clientFileImport = () => Promise.reject(new Error("导入失败了"));
  const c = await render(<ClientFileBench code="BANK-A" kind="weekly" title="周报" />);
  expect(c.textContent).toContain("外发登记没取到");
  expect(c.textContent).not.toContain("未导出");
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "重试").click(); });
  expect(c.textContent).toContain("v2");
  const input = c.querySelector('input[aria-label="导入离线修改：周报"]');
  await act(async () => {
    Object.defineProperty(input, "files", { value: [new File(["x"], "a.docx")], configurable: true });
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  const a = c.querySelector('.err[role="alert"]');
  expect(a.textContent).toContain("导入失败了");
});

const HUNKS = [{ same: ["BANK-A 项目周报"] }, { removed: ["本周完成访谈 3 场"], added: ["本周完成访谈 4 场"] },
  { same: ["下周计划：现场核查"] }, { removed: [], added: ["附：访谈名单待补"] }];

test("issue 1231 mergeHunks：逐条采纳 / 不采纳合并", () => {
  expect(mergeHunks(HUNKS, [true, true])).toBe("BANK-A 项目周报\n本周完成访谈 4 场\n下周计划：现场核查\n附：访谈名单待补");
  expect(mergeHunks(HUNKS, [false, true])).toBe("BANK-A 项目周报\n本周完成访谈 3 场\n下周计划：现场核查\n附：访谈名单待补");
  expect(mergeHunks(HUNKS, [true, false])).toBe("BANK-A 项目周报\n本周完成访谈 4 场\n下周计划：现场核查");
});

test("issue 1231 离线稿逐条比对：每处选采纳或不采纳，合并为新版本", async () => {
  stub.clientFiles = () => Promise.resolve({ exports: EXPORTS });
  stub.clientFileImport = () => Promise.resolve({ added: ["本周完成访谈 4 场", "附：访谈名单待补"], removed: ["本周完成访谈 3 场"],
    comments: [], text: "离线稿全文", hunks: HUNKS });
  const adopted = [];
  const c = await render(<ClientFileBench code="BANK-A" kind="weekly" title="周报" base="当前正文" onAdopt={(t) => adopted.push(t)} />);
  const input = c.querySelector("input[aria-label='导入离线修改：周报']");
  Object.defineProperty(input, "files", { value: [new File(["x"], "w.docx")] });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
  const table = c.querySelector("table[aria-label='离线稿逐条比对']");
  expect(table.querySelectorAll("tbody tr").length).toBe(2);
  expect([...c.querySelectorAll("button")].some((b) => b.textContent === "采用离线稿")).toBe(false);
  const reject2 = [...c.querySelector("[aria-label='第 2 处处理']").querySelectorAll("button")].find((b) => b.textContent === "不采纳");
  await act(async () => { reject2.click(); });
  expect(reject2.getAttribute("aria-pressed")).toBe("true");
  const merge = [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith("合并为新版本"));
  expect(merge.textContent).toContain("采纳 1 / 2 处");
  await act(async () => { merge.click(); });
  expect(adopted).toEqual(["BANK-A 项目周报\n本周完成访谈 4 场\n下周计划：现场核查"]);
  expect(c.textContent).toContain("已合并离线稿为新版本");
});
