// 六期 A127 补 X15：顶部一行的全局搜索（左栏、面包屑、账户区由 A139 负责，见 Sidebar.test.jsx）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

let roles = ["consultant"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: { projects: async () => [{ code: "BANK-A", service: "数据安全评估", industry: "银行" }, { code: "GRID-B", service: "SOC 建设", industry: "电力" }] },
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", displayName: "许晴", roles } }),
}));

const { default: GlobalSearch } = await import("./GlobalSearch.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><GlobalSearch /></MemoryRouter>); });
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
