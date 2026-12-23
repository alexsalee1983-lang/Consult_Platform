// 六期 A218（#1511）：产品模板包——公司模板页列出 SOC/IRE v1（已生效、待专家复核）与版本记录；
// 模板页与交付件页都能打开报告、问卷、访谈提纲三类预览。接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: TemplatePacks, PackSamples } = await import("./TemplatePacks.jsx");
const { default: CompanyTemplates } = await import("./CompanyTemplates.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const V1 = { version: "v1", label: "v1 首版", date: "2026-12-15", source: "统筹首稿 · 通用模型补", status: "active",
  status_name: "已生效", expert_review: "pending", expert_pending: true, note: "" };
const FILES = [
  { key: "00", title: "产品说明与适用范围", level: "看", kind: "", kind_name: "" },
  { key: "02", title: "自评问卷", level: "审", kind: "questionnaire", kind_name: "问卷" },
  { key: "03", title: "访谈提纲", level: "看", kind: "interview", kind_name: "访谈提纲" },
  { key: "05", title: "报告框架与汇报大纲", level: "签", kind: "report", kind_name: "报告" },
];
const pack = (product, name) => ({ product, name, current: V1, versions: [V1], files: FILES });
const PACKS = [pack("IRE", "IRE 事件后评估与整改 · 模板包"), pack("SOC", "SOC 运营体系设计 · 模板包")];
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));
const click = (b) => act(async () => { b.click(); });

function stubAll() {
  stub.templatePacks = vi.fn(async () => ({ packs: PACKS }));
  stub.templatePack = vi.fn(async (code) => PACKS.find((p) => p.product === code));
  stub.templatePackFile = vi.fn(async (code, key) => ({ product: code, key, version: "v1",
    title: FILES.find((f) => f.key === key).title, text: `# ${code} 正文 ${key}` }));
}

test("公司模板 › 产品模板包：SOC/IRE v1 已生效、待专家复核，版本记录含首版与来源", async () => {
  stubAll();
  let c = await render(<CompanyTemplates />);   // 公司模板页签只出模板包列表（60-v10 p59-templates）
  let t = c.textContent;
  expect(t).toContain("SOC 运营体系设计 · 模板包");
  expect(t).toContain("IRE 事件后评估与整改 · 模板包");
  expect(t).toContain("已生效 v1");
  expect(t).toContain("待专家复核");
  expect([...c.querySelectorAll("section[aria-label='产品模板包'] th")].map((x) => x.textContent))
    .toEqual(["产品", "文件", "签 · 审 · 看", "示例项目", "版本", ""]);
  expect(t).not.toContain("统筹首稿 · 通用模型补");
  act(() => root.unmount()); el.remove();
  c = await render(<TemplatePacks part="versions" />);   // 版本记录在 版本与审批 页签（60-v10 rules-ver）
  t = c.textContent;
  expect(t).toContain("v1 首版");
  expect(t).toContain("统筹首稿 · 通用模型补");
  expect(btn(c, "预览")).toBeTruthy();
});

test("模板页可打开报告、问卷、访谈提纲三类预览", async () => {
  stubAll();
  const c = await render(<TemplatePacks />);
  await click(c.querySelectorAll("section[aria-label='产品模板包'] button")[1]);   // SOC 行的“预览”
  for (const [label, key] of [["预览报告", "05"], ["预览问卷", "02"], ["预览访谈提纲", "03"]]) {
    await click(btn(c, label));
    expect(stub.templatePackFile).toHaveBeenLastCalledWith("SOC", key);
    expect(c.textContent).toContain(`# SOC 正文 ${key}`);
  }
  expect(c.textContent).toContain("不构成测评或认证结论");
});

test("交付件页 · 模板与样例：显示本项目套用版本，可预览三类", async () => {
  stubAll();
  const c = await render(<PackSamples p={{ code: "BANK-A", template_pack: { product: "SOC", version: "v1" } }} />);
  expect(c.textContent).toContain("本项目套用 SOC 模板包 v1");
  await click(btn(c, "IRE 包"));
  for (const [label, key] of [["预览报告", "05"], ["预览问卷", "02"], ["预览访谈提纲", "03"]]) {
    await click(btn(c, label));
    expect(stub.templatePackFile).toHaveBeenLastCalledWith("IRE", key);
  }
});

test("老项目没有套用模板包时如实说明", async () => {
  stubAll();
  const c = await render(<PackSamples p={{ code: "GRID-B", template_pack: null }} />);
  expect(c.textContent).toContain("立项时没有套用产品模板包");
});
