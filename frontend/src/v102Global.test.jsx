// issue 2563（v10.2 总成 2.13、附录 H.1 第四五行）：AC-v102-17～26（编号按总成 F.10，#2588 改名）——悬停、同级手风琴、左栏组件异常原因与恢复、共用组件名表、项目总览断点。接口打桩，只用虚拟客户
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("./api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("./auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", displayName: "顾问甲", roles: ["consultant"] }, logout: async () => {} }),
}));
const { default: Sidebar } = await import("./components/Sidebar.jsx");
const { CHECKS, healthLine, healthTip, statusText } = await import("./healthNames.js");
const { installAccordion } = await import("./accordion.js");
const here = dirname(fileURLToPath(import.meta.url));
const read = (p) => readFileSync(join(here, p), "utf8");
const THEME = read("theme.css");
const BLOCK = THEME.slice(THEME.indexOf("issue 2563"));

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path = "/my-tasks") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = null; el = null; for (const k in stub) delete stub[k]; });

test("AC-v102-17 左栏组件异常：一行写“组件名异常·原因类别”，悬停列各组件与最近失败时间，不含原文", async () => {
  const h = { status: "degraded", checks: { database: "ok", rerank: "down: 重排服务返回 HTTP 401 key=sk-xxx", review_family: "ok" },
    reasons: { rerank: "auth" }, last_failed: { rerank: "2027-01-08T05:40:00+08:00" } };
  expect(healthLine(h)).toBe("重排服务异常·密钥被拒");
  const tip = healthTip(h);
  expect(tip).toBe("组件状况：数据库 正常 · 重排服务 异常·密钥被拒（最近失败 01-08 05:40；下次定时检查通过即恢复） · 审核模型家族 正常");
  expect(tip).not.toMatch(/sk-|HTTP|key=/);
  stub.myTasks = async () => ({ tasks: [] });
  stub.health = async () => h;
  const c = await render(<Sidebar />);
  const hd = c.querySelector('[aria-label="系统状态"] .sys-hd');
  expect(hd.textContent).toContain("重排服务异常·密钥被拒");
  expect(hd.getAttribute("title")).toBe(tip);
  await act(async () => hd.click());
  expect(c.querySelector('[aria-label="系统状态"]').textContent).not.toMatch(/sk-|key=/);
});

test("AC-v102-18 AC-v102-19 后端未给原因字段时兼容：从 down 文本推断类别；探测通过即恢复“系统正常”", () => {
  expect(healthLine({ status: "degraded", checks: { embedding: "down: ConnectError" } })).toBe("向量服务异常·连不上");
  expect(healthLine({ status: "degraded", checks: { llm: "down: ReadTimeout" } })).toBe("大模型异常·超时");
  expect(statusText("down: HTTP 402")).toBe("异常·欠费");
  expect(healthLine({ status: "ok", checks: { rerank: "ok" }, last_failed: { rerank: "2027-01-08T05:40:00+08:00" } })).toBe("系统正常");
  expect(healthTip({ status: "ok", checks: { rerank: "ok" }, last_failed: { rerank: "2027-01-08T05:40:00+08:00" } })).toBe("组件状况：重排服务 正常");
  expect(healthLine(null)).toBe("检查中");
});

test("AC-v102-20 review_family 纳入组件名表，缺失只告警不影响总状态；左栏与平台管理同一份 CHECKS", () => {
  expect(CHECKS.review_family).toBe("审核模型家族");
  expect(healthLine({ status: "ok", checks: { database: "ok", review_family: "warn: 缺第二家族" } })).toBe("系统正常·审核模型家族告警");
  for (const f of ["components/Sidebar.jsx", "pages/AdminStatus.jsx"]) {
    const s = read(f);
    expect(s).toMatch(/import \{[^}]*CHECKS[^}]*\} from "\.\.\/healthNames\.js"/);
    expect(s).not.toMatch(/const CHECKS = /);
  }
});

test("AC-v102-25 同级 <details> 手风琴：点开一个其余收起，不同组互不影响，初次带 open 的不互相收起", async () => {
  const off = installAccordion(document);
  const box = document.body.appendChild(document.createElement("div"));
  box.innerHTML = '<div id="g1"><details id="a" open><summary>甲</summary>1</details><details id="b"><summary>乙</summary>2</details></div>'
    + '<div id="g2"><details id="c" open><summary>丙</summary>3</details></div>';
  const $ = (id) => box.querySelector(`#${id}`);
  const toggled = (d) => new Promise((r) => d.addEventListener("toggle", () => setTimeout(r, 0), { once: true }));
  let t = toggled($("b"));
  await new Promise((r) => setTimeout(r, 10));   // 先让初次带 open 的 toggle 事件走完，它们不应收起同级
  expect([$("a").open, $("c").open]).toEqual([true, true]);
  $("b").querySelector("summary").click();
  await t;
  expect([$("a").open, $("b").open, $("c").open]).toEqual([false, true, true]);
  // 程序改 open（非用户点开）不收起同级
  t = toggled($("a"));
  $("a").open = true;
  await t;
  expect($("b").open).toBe(true);
  off(); box.remove();
  expect(read("main.jsx")).toMatch(/installAccordion\(\);/);
});

test("AC-v102-26 悬停反馈规范：普通按钮、主按钮提亮加阴影、芯片、列表行琥珀细条、可点面板手形与 --dur 过渡，减少动效关闭；只用令牌", () => {
  for (const re of [
    /\.u-btn:not\(:disabled\):not\(\.on\):hover \{ border-color: var\(--tx3\); background: var\(--s2\); color: var\(--tx\); \}/,
    /\.u-btn\.pri:not\(:disabled\):hover \{ background: var\(--amber\);[^}]*filter: brightness\(1\.12\); box-shadow: 0 2px 10px var\(--shadow\); \}/,
    /\.chips > button:not\(\.on\)[^{]*\{ background: var\(--s2\); color: var\(--tx\); \}/,
    /\.ri:hover[^{]*\{ box-shadow: inset 2px 0 0 var\(--amber\); \}/,
    /\.pnl\[data-go\][^{]*\{ cursor: pointer; transition: background var\(--dur\), border-color var\(--dur\); \}/,
    /\.pnl\[data-go\]:hover, \.pnl\.clk:hover \{ background: var\(--s2\); border-color: var\(--ln2\); \}/,
    /prefers-reduced-motion: reduce\) \{ \.pnl\[data-go\][^}]*transition: none; \}/,
  ]) expect(BLOCK).toMatch(re);
  expect(BLOCK).not.toMatch(/#[0-9a-fA-F]{3,8}\b|rgba?\(/);
});

test("AC-v102-21 AC-v102-22 AC-v102-23 项目总览断点三档：≤1300px 双栏堆叠、图最大宽 520px；≤1100px 关键数两列；标题区可换行", () => {
  expect(BLOCK).toMatch(/@media \(max-width: 1300px\) \{ \.ch-pair\.c-3-2\.pf-pair \{ grid-template-columns: minmax\(0, 1fr\); \} \.ch-pair\.pf-pair svg \{ display: block; max-width: 520px; \} \}/);
  expect(BLOCK).toMatch(/@media \(max-width: 1100px\) \{ \.pf-page \.kpis \{ grid-template-columns: repeat\(2, minmax\(0, 1fr\)\); \} \}/);
  expect(THEME).not.toMatch(/max-width: 1440px\) \{ \.ch-pair\.c-3-2\.pf-pair/);
  const pf = read("pages/Portfolio.jsx");
  expect(pf).toMatch(/className="col g12 pf-page"/);
  expect(pf).toMatch(/ch-pair c-3-2 pf-pair/);
  expect(read("components/kit.jsx")).toMatch(/<div className="sb wrap">/);
});
