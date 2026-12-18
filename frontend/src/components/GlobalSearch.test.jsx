// 六期 A127 补 X15：顶部一行的全局搜索（左栏、面包屑、账户区由 A139 负责，见 Sidebar.test.jsx）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

let roles = ["consultant"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    projects: async () => [{ code: "BANK-A", service: "数据安全评估", industry: "银行" }, { code: "GRID-B", service: "SOC 建设", industry: "电力" }],
    // #1432：后端只回本人项目里的交付件、证据和可见条目（越权断言在后端 test_global_search）
    globalSearch: async (q) => (q === "告警" ? {
      deliverables: [{ project: "BANK-A", code: "D4", title: "告警现状评估报告" }],
      evidences: [{ project: "BANK-A", code: "O-01", kind: "observation", title: "告警值班巡查" }],
      kb_items: [{ doc_id: "KB-000001", title: "虚拟告警分级锚定" }],
    } : { deliverables: [], evidences: [], kb_items: [] }),
  },
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", displayName: "许晴", roles } }),
}));

const { default: GlobalSearch } = await import("./GlobalSearch.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el, loc;
function Probe() { loc = useLocation(); return null; }
async function render(path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><GlobalSearch /><Probe /></MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = el = null; roles = ["consultant"]; });

async function type(c, v) {
  const box = c.querySelector('input[aria-label="全局搜索"]');
  await act(async () => { box.focus(); box.dispatchEvent(new FocusEvent("focusin", { bubbles: true })); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  await act(async () => { set.call(box, v); box.dispatchEvent(new Event("input", { bubbles: true })); });
  return [...c.querySelectorAll('[aria-label="搜索结果"] a')].map((a) => a.getAttribute("href"));
}

test("全局搜索：匹配本人项目与可进的页面，最后一项打开顾问对话抽屉问知识", async () => {
  const c = await render("/my-tasks");
  expect(await type(c, "grid")).toEqual(["/project/GRID-B", "/my-tasks"]);   // #1236：不在项目里到“我的任务”开抽屉
  expect(c.textContent).toContain("在顾问对话里问“grid”");
  expect(await type(c, "项目")).toContain("/projects");
  expect(await type(c, "投料")).toContain("/kb/intake");
});

test("全局搜索：知识专家搜不到我的项目页；系统管理员不查项目、不转顾问对话", async () => {
  roles = ["knowledge_expert"];
  let c = await render("/my-tasks");
  expect(await type(c, "项目")).not.toContain("/projects");
  act(() => root.unmount()); el.remove();
  roles = ["sys_admin"];
  c = await render("/admin/users");
  const hits = await type(c, "平台");
  expect(hits).toContain("/admin/users");
  expect(c.textContent).not.toContain("在顾问对话里问");
});

test("issue 1406 搜索框按 57-v3：占位文案与 Ctrl K 提示，Ctrl K 聚焦", async () => {
  const c = await render();
  const box = c.querySelector("input.gsrch");
  expect(box.getAttribute("placeholder")).toBe("搜索项目、交付件、知识条目");
  expect(c.querySelector(".gsrch-k").textContent).toBe("Ctrl K");
  await act(async () => window.dispatchEvent(new KeyboardEvent("keydown", { key: "k", ctrlKey: true })));
  expect(document.activeElement).toBe(box);
});

const wait = (ms) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });
const key = (k) => act(async () => { document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true })); });

test("工作项 1432 搜索命中交付件、证据、知识条目，各自一跳到页", async () => {
  const c = await render("/my-tasks");
  await type(c, "告警");
  await wait(300);
  const hrefs = [...c.querySelectorAll('[aria-label="搜索结果"] a')].map((a) => a.getAttribute("href"));
  expect(hrefs).toContain("/project/BANK-A/n3-report?tab=wb");   // A193：直达所属工序页工作台，不经旧地址
  expect(hrefs).toContain("/project/BANK-A/n2-run?tab=collect");   // issue 1595：证据进 现场调研 › 回收
  expect(hrefs).toContain("/kb/panorama?item=KB-000001");
  for (const k of ["交付件", "证据", "条目"]) expect(c.textContent).toContain(k);
});

test("工作项 1432 “问顾问”把问题文字带进顾问对话", async () => {
  const c = await render("/kb/panorama");
  await type(c, "告警分级");
  const a = [...c.querySelectorAll('[aria-label="搜索结果"] a')].find((x) => x.textContent.includes("在顾问对话里问"));
  await act(async () => { a.click(); });
  expect(loc.pathname).toBe("/my-tasks");
  expect(loc.state).toEqual({ openAdvisor: true, ask: "告警分级" });
});

test("工作项 1432 命令面板：Ctrl K 不输入即列动作与页面，↑↓ 选、Enter 去，Esc 收起", async () => {
  const c = await render("/my-tasks");
  await act(async () => window.dispatchEvent(new KeyboardEvent("keydown", { key: "k", ctrlKey: true })));
  const panel = c.querySelector('[aria-label="命令面板"]');
  expect(panel).toBeTruthy();
  const items = [...panel.querySelectorAll("li")].map((li) => li.textContent);
  expect(items[0]).toContain("打开顾问对话");
  expect(items.some((t) => t.includes("投料"))).toBe(true);
  expect(items.some((t) => t.startsWith("页面"))).toBe(true);
  await key("ArrowDown");
  expect(panel.querySelectorAll("li")[1].getAttribute("aria-selected")).toBe("true");
  await key("Enter");
  expect(loc.pathname).toBe("/kb/intake");
  await act(async () => window.dispatchEvent(new KeyboardEvent("keydown", { key: "k", ctrlKey: true })));
  expect(c.querySelector('[aria-label="命令面板"]')).toBeTruthy();
  await key("Escape");
  expect(c.querySelector('[aria-label="命令面板"]')).toBeNull();
});
