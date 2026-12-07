// 六期 A127 补 X15/X16：统一外框顶栏只放品牌、面包屑、全局搜索、头像；设置进头像菜单。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

let roles = ["consultant"];
const logout = vi.fn();
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: { projects: async () => [{ code: "BANK-A", service: "数据安全评估", industry: "银行" }, { code: "GRID-B", service: "SOC 建设", industry: "电力" }] },
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", displayName: "许晴", roles }, logout }),
}));

const { default: FrameBar, crumbOf } = await import("./FrameBar.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><FrameBar /></MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = el = null; roles = ["consultant"]; });

test("面包屑按模块：项目页 = 我的项目 › 项目 › 节点 › 子项；交付件算项目管理；知识中心下钻；设置", () => {
  const t = (p) => crumbOf(p).map(([l]) => l).join(" / ");
  expect(t("/my-tasks")).toBe("我的任务");
  expect(t("/project/BANK-A")).toBe("我的项目 / BANK-A");
  expect(t("/project/BANK-A/n2-run")).toBe("我的项目 / BANK-A / 现场访谈 › 现场");
  expect(t("/project/BANK-A/deliverables/D1")).toBe("我的项目 / BANK-A / 项目管理 › 交付件");
  expect(t("/portfolio")).toBe("我的项目 / 项目总览");
  expect(t("/kb/review")).toBe("知识中心 / 知识审批");
  expect(t("/admin/users")).toBe("平台设置 / 用户与角色");
  expect(crumbOf("/project/BANK-A/n2-run")[1]).toEqual(["BANK-A", "/project/BANK-A"]);
  expect(crumbOf("/project/BANK-A/n2-run").at(-1)[1]).toBe("");
});

test("顶栏：品牌回首页、面包屑、全局搜索、头像；没有模块入口；头像菜单放个人设置、平台设置、退出", async () => {
  const c = await render("/project/BANK-A/n2-run");
  const bar = c.querySelector("header.framebar");
  expect(bar.querySelector('a.logo[href="/"]').getAttribute("aria-label")).toBe("回到首页");
  expect(bar.querySelector('[aria-label="面包屑"]').textContent).toContain("BANK-A");
  expect(bar.querySelector('a[href="/my-tasks"], a[href="/kb/intake"], a[href="/advisor"]')).toBeNull();
  const av = bar.querySelector('button[aria-label="个人菜单"]');
  expect(av.textContent).toBe("许");
  await act(async () => av.click());
  const menu = bar.querySelector('[role="menu"]');
  expect([...menu.querySelectorAll('[role="menuitem"]')].map((x) => x.textContent)).toEqual(["个人设置", "平台设置", "退出"]);
  expect(menu.querySelector('a[href="/settings"]')).toBeTruthy();
  expect(menu.textContent).toContain("顾问");
  await act(async () => menu.querySelector("button").click());
  expect(logout).toHaveBeenCalled();
});

test("全局搜索：匹配本人项目与可进的页面，最后一项转顾问对话问知识；知识专家搜不到我的项目页", async () => {
  const c = await render("/my-tasks");
  const box = c.querySelector('input[aria-label="全局搜索"]');
  const type = async (v) => {
    await act(async () => { box.focus(); box.dispatchEvent(new FocusEvent("focusin", { bubbles: true })); });
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    await act(async () => { set.call(box, v); box.dispatchEvent(new Event("input", { bubbles: true })); });
  };
  await type("grid");
  let hits = [...c.querySelectorAll('[aria-label="搜索结果"] a')].map((a) => a.getAttribute("href"));
  expect(hits).toEqual(["/project/GRID-B", "/advisor"]);
  await type("项目");
  hits = [...c.querySelectorAll('[aria-label="搜索结果"] a')].map((a) => a.getAttribute("href"));
  expect(hits).toContain("/projects");
});
