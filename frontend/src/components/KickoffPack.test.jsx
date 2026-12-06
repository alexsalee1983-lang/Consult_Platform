// 六期 A102 续：启动包会前版（示意 36）。四件清单、“请您确认”A～G 预填与来源、右栏只放存疑 / 黄金样例差异 / 质量门，
// 签字后一键导出。接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (async () => ({})) }),
}));
const { default: KickoffPack } = await import("./KickoffPack.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.includes(text));

const pack = (over = {}) => ({
  items: [
    { key: "ppt", name: "启动会 PPT", format: "pptx", note: "按 A53 模板 14 页" },
    { key: "confirm_sheet", name: "范围与计划确认单", format: "docx", note: "A～G 逐项" },
    { key: "materials", name: "资料清单", format: "xlsx", note: "按产品基线" },
    { key: "notice", name: "客户数据授权与告知书", format: "docx", note: "模板待法务" },
  ],
  confirm: [
    { category: "A", category_name: "范围", key: "org_scope", label: "组织范围", suggested: "BANK-A 科技部", source: "合同要点卡" },
    { category: "C", category_name: "接口人", key: "contact", label: "日常接口人", suggested: "", source: "待补" },
  ],
  rail: {
    doubts: [{ key: "contact", label: "日常接口人", category: "C" }],
    golden: [],
    gates: [
      { key: "card", name: "合同要点卡已核对", ok: true },
      { key: "guard", name: "无机密级内容", ok: false },
    ],
  },
  export: { ready: false, note: "内部评审签字（D1 已签署）后可一键导出全部" },
  ...over,
});

test("四件、A～G 预填与来源、右栏只放存疑与未过质量门；未签不能导出", async () => {
  stub.kickoffPack = async () => pack();
  const c = await render(<KickoffPack code="BANK-A" />);
  for (const t of ["启动会 PPT", "范围与计划确认单", "资料清单", "客户数据授权与告知书"]) expect(c.textContent).toContain(t);
  expect(c.textContent).toContain("A 范围");
  expect(c.textContent).toContain("BANK-A 科技部");
  expect(c.textContent).toContain("合同要点卡");
  const rail = c.querySelector("[aria-label='待你处理']");
  expect(rail.textContent).toContain("存疑 1");
  expect(rail.textContent).toContain("日常接口人");
  expect(rail.textContent).toContain("质量门 1/2");
  expect(rail.textContent).toContain("无机密级内容");
  expect(rail.textContent).not.toContain("黄金样例");           // 没有差异就不放
  expect(btn(c, "导出全部").disabled).toBe(true);
  expect(c.textContent).toContain("内部评审签字（D1 已签署）后可一键导出全部");
});

test("签字后一键导出；单件下载；黄金样例差异有就放", async () => {
  stub.kickoffPack = async () => pack({
    export: { ready: true, note: "" },
    rail: { doubts: [], golden: [{ key: "weeks", label: "周期", text: "周期 12 周（样例 10 周）" }], gates: [{ key: "card", name: "合同要点卡已核对", ok: true }] },
  });
  stub.kickoffPackExport = vi.fn(async () => ({}));
  stub.kickoffPackFile = vi.fn(async () => ({}));
  const c = await render(<KickoffPack code="BANK-A" />);
  const rail = c.querySelector("[aria-label='待你处理']");
  expect(rail.textContent).toContain("与黄金样例差异 1");
  expect(rail.textContent).toContain("周期 12 周（样例 10 周）");
  expect(rail.textContent).not.toContain("存疑");
  await act(async () => { btn(c, "导出全部").click(); });
  expect(stub.kickoffPackExport).toHaveBeenCalledWith("BANK-A");
  await act(async () => { [...c.querySelectorAll("[aria-label='范围与计划确认单'] button")][0].click(); });
  expect(stub.kickoffPackFile).toHaveBeenCalledWith("BANK-A", "confirm_sheet");
});
