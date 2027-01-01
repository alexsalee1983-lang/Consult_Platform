// issue 2556（负责人 01-01 试用反馈）：工序树手风琴（只展开一个）、系统状态“异常”带原因、统一 hover；接口打桩，只用虚拟客户
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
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
const { default: ProjectRail } = await import("./components/ProjectRail.jsx");
const { default: Sidebar, downReason, statusText } = await import("./components/Sidebar.jsx");
const { nodesOf } = await import("./cockpit/navTree.js");
const THEME = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "theme.css"), "utf8");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const PROJECT = { code: "BANK-A", service: "差距分析", industry: "银行", tier: "standard", depth: "standard", phase: 1, phase_name: "调研", week: 3, deliverables: [], confirmations: [] };
const openNodes = (c) => [...c.querySelectorAll(".tnode")].filter((n) => !n.querySelector(".kids").hidden).map((n) => n.dataset.node);

test("工序树手风琴：当前工序展开、其余收起；点别的节点换成它，只展开一个", async () => {
  stub.project = async () => PROJECT;
  const nodes = nodesOf("standard");
  const [id2, , kids2] = nodes[1];
  const c = await render(<Routes><Route path="/project/:code/*" element={<ProjectRail code="BANK-A" />} /></Routes>, `/project/BANK-A/${kids2[0][0]}`);
  expect(openNodes(c)).toEqual([id2]);
  const other = nodes[2][0];
  await act(async () => c.querySelector(`.tnode[data-node="${other}"] .nd`).click());
  expect(openNodes(c)).toEqual([other]);
  expect(c.querySelectorAll('.nd[aria-expanded="true"]').length).toBe(1);
  await act(async () => c.querySelector(`.tnode[data-node="${other}"] .nd`).click());
  expect(openNodes(c)).toEqual([]);
  // hidden 属性要真的收起：.rail .kids 设了 display:flex，必须有 [hidden] 规则把它盖回去
  expect(THEME).toMatch(/\.rail \.kids\[hidden\] \{ display: none; \}/);
});

test("系统状态：down 显示原因类别，悬停看原文；审核模型家族有中文名，warn 显示告警", async () => {
  expect(statusText("down: 最近一次重排失败（重排服务返回 HTTP 401）")).toBe("异常 · 最近一次调用失败，鉴权被拒（HTTP 401）");
  expect(statusText("down: 重排请求被拒绝 HTTP 402")).toBe("异常 · 欠费或额度用尽（HTTP 402）");
  expect(statusText("down: ReadTimeout")).toBe("异常 · 超时");
  expect(statusText("down: ConnectError")).toBe("异常 · 连不上服务");
  expect(statusText("down: HTTP 500")).toBe("异常 · 服务返回错误（HTTP 500）");
  expect(statusText("down: 重排服务上没有 rr-1")).toBe("异常 · 配置不符");
  expect(downReason("down: 奇怪")).toBe("其他");
  expect(statusText("ok")).toBe("正常");
  stub.myTasks = async () => ({ tasks: [] });
  stub.health = async () => ({ status: "degraded", checks: { rerank: "down: 重排请求被拒绝 HTTP 401", review_family: "warn: 缺第二家族" } });
  const c = await render(<Sidebar />, "/my-tasks");
  await act(async () => c.querySelector('[aria-label="系统状态"] .sys-hd').click());
  const rows = [...c.querySelectorAll('[aria-label="系统状态"] .sb')];
  const rr = rows.find((r) => r.textContent.startsWith("重排服务"));
  expect(rr.textContent).toContain("异常 · 鉴权被拒（HTTP 401）");
  expect(rr.querySelector(".tx-r").getAttribute("title")).toBe("重排请求被拒绝 HTTP 401");
  const rf = rows.find((r) => r.textContent.startsWith("审核模型家族"));
  expect(rf.textContent).toContain("告警");
});

test("统一 hover：可点击元素在暗色与纸面容器都有底色 / 字色响应，只用令牌", () => {
  for (const sel of [/\.pjc:hover/, /\.u-seg > button:not\(\.on\):not\(:disabled\):hover \{ background: var\(--s2\)/, /button\.u-btn\.pri:not\(:disabled\):hover[^{]*\{ background: var\(--amber-2\)/,
    /\.nav a:not\(\.on\):hover, \.rail a:not\(\.on\):hover \{ background: var\(--s2\)/, /\.tbl tbody tr:hover td \{ background: var\(--s2\)/,
    /\.u-tabs > button:not\(\.on\):hover[^{]*\{ color: var\(--tx\)/, /\.paper \.u-seg > button:not\(\.on\):hover[^{]*\{ background: var\(--paper-th\)/]) expect(THEME).toMatch(sel);
  const block = THEME.slice(THEME.indexOf("issue 2556"));
  expect(block).not.toMatch(/#[0-9a-fA-F]{3,8}\b|rgba?\(/);
});
