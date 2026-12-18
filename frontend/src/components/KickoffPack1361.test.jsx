// issue 1361（54-v4 f-m1-pre / f-m1-ws）：请您确认清单默认只看与基线不同的项（含会后确认、待补），可展开全部；
// 模板条（写法随黄金样例更新）+ “预览模板结构”逐页取数来源。接口打桩，只用虚拟客户。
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
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const btn = (text) => [...el.querySelectorAll("button")].find((b) => b.textContent.includes(text));

const pack = {
  items: [{ key: "ppt", name: "启动会 PPT", format: "pptx", note: "按公司模板" }],
  confirm: [
    { category: "A", category_name: "范围", key: "org_scope", label: "组织范围", suggested: "BANK-A 总行", source: "合同要点卡" },
    { category: "C", category_name: "接口人", key: "contact", label: "日常接口人", suggested: "", source: "待补" },
    { category: "C", category_name: "接口人", key: "exec_audience", label: "高层汇报对象", suggested: "分管副行长", source: "产品基线", where: "after", why: "需客户内部请示" },
    { category: "D", category_name: "调研", key: "materials", label: "资料清单", suggested: "按产品基线 42 项", source: "产品基线" },
    { category: "E", category_name: "数据", key: "carry", label: "资料能否带离现场", suggested: "可带离", source: "档位规则" },
  ],
  rail: { doubts: [], golden: [], gates: [] },
  export: { ready: false, note: "" },
};

async function render() {
  stub.kickoffPack = async () => pack;
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><KickoffPack code="BANK-A" /></MemoryRouter>); });
}

test("请您确认清单默认只看与基线不同的项，点“显示全部”展开，计数按全部", async () => {
  await render();
  const sec = el.querySelector("[aria-label='请您确认清单']");
  expect(sec.textContent).toContain("与基线不同的 3 项");
  expect(sec.textContent).toContain("组织范围");
  expect(sec.textContent).toContain("日常接口人");
  expect(sec.textContent).toContain("高层汇报对象");          // 会后确认项算需关注
  expect(sec.textContent).not.toContain("资料能否带离现场");   // 档位规则默认值不显示
  expect(sec.textContent).not.toContain("按产品基线 42 项");
  expect(sec.textContent).toContain("A～G 共 5 项 · 会上确认 4 · 会后确认 1");
  await act(async () => { btn("显示全部 5 项").click(); });
  expect(sec.textContent).toContain("资料能否带离现场");
  expect(sec.textContent).toContain("按产品基线 42 项");
  await act(async () => { btn("只看与基线不同的 3 项").click(); });
  expect(sec.textContent).not.toContain("资料能否带离现场");
});

test("模板条：写法随黄金样例更新，预览模板结构给逐页取数来源", async () => {
  await render();
  await act(async () => { [...el.querySelectorAll("[role='tab']")].find((t) => t.textContent.startsWith("启动会 PPT")).click(); });
  const t = el.querySelector("[aria-label='模板']");
  expect(t.textContent).toContain("黄金样例");
  expect(t.textContent).toContain("本项目改动只改本项目稿");
  const det = t.querySelector("details");
  expect(det.querySelector("summary").textContent).toBe("预览模板结构");
  expect(det.open).toBe(false);
  const rows = [...det.querySelectorAll("tbody tr")].map((r) => r.textContent);
  expect(rows[0]).toContain("封面");
  expect(rows.some((r) => r.includes("请您确认（A～G）") && r.includes("取请您确认清单"))).toBe(true);
  expect(rows.some((r) => r.includes("调研安排与访谈日程") && r.includes("取主计划"))).toBe(true);
});
