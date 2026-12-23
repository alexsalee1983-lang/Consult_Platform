// 六期 A158（#973）：非项目内页面的加载 / 空 / 失败三态，接口一律打桩、只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};   // 未填的接口一直挂起（页面停在加载中）
const me = { username: "admin1", roles: ["sys_admin"] };
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: me }),
}));

const { default: Users } = await import("./Users.jsx");
const { default: Projects } = await import("./Projects.jsx");
const { EarlyStarts } = await import("../components/ApproveCards.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; me.roles = ["sys_admin"]; });

const USERS = [
  { username: "admin1", display_name: "管理员甲", roles: ["sys_admin"], is_active: true },
  { username: "zhang3", display_name: "张三", roles: ["consultant"], is_active: true },
  { username: "li4", display_name: "李四", roles: ["project_lead"], is_active: false },
  { username: "wang5", display_name: "王五", roles: ["knowledge_expert"], is_active: true, locked: true },
];
const rowNames = (c) => [...c.querySelectorAll("tbody tr td.mono")].map((td) => td.textContent.replace("（我）", ""));

test("用户与角色：接口未返回时显示加载中", async () => {
  const c = await render(<Users />);
  expect(c.textContent).toContain("加载中");
});

test("用户与角色：接口返回空列表时显示空态，不再一直“加载中”", async () => {
  stub.adminUsers = async () => [];
  const c = await render(<Users />);
  expect(c.textContent).not.toContain("加载中");
  expect(c.querySelector('[role="status"]')?.textContent).toContain("还没有用户");
});

test("用户与角色：接口失败时显示失败原因和重试，点重试重新加载", async () => {
  let n = 0;
  stub.adminUsers = async () => { n += 1; if (n === 1) throw new Error("网络中断"); return USERS; };
  const c = await render(<Users />);
  expect(c.textContent).toContain("用户列表加载失败：网络中断");
  expect(c.textContent).not.toContain("加载中");
  const retry = [...c.querySelectorAll("button")].find((b) => b.textContent === "重试");
  await act(async () => { retry.click(); });
  expect(rowNames(c)).toContain("zhang3");
});

test("用户与角色：按姓名、角色、状态筛选", async () => {
  stub.adminUsers = async () => USERS;
  const c = await render(<Users />);
  expect(rowNames(c)).toHaveLength(4);
  const set = async (sel, v) => {
    const input = c.querySelector(sel);
    const proto = input.tagName === "SELECT" ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    await act(async () => {
      Object.getOwnPropertyDescriptor(proto, "value").set.call(input, v);
      input.dispatchEvent(new Event(input.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
    });
  };
  await set('input[aria-label="按姓名或用户名筛选"]', "张");
  expect(rowNames(c)).toEqual(["zhang3"]);
  await set('input[aria-label="按姓名或用户名筛选"]', "");
  await set('select[aria-label="按角色筛选"]', "project_lead");
  expect(rowNames(c)).toEqual(["li4"]);
  await set('select[aria-label="按角色筛选"]', "");
  await set('select[aria-label="按状态筛选"]', "locked");
  expect(rowNames(c)).toEqual(["wang5"]);
  await set('select[aria-label="按状态筛选"]', "disabled");
  expect(rowNames(c)).toEqual(["li4"]);
  await set('input[aria-label="按姓名或用户名筛选"]', "不存在的人");
  expect(c.textContent).toContain("没有符合筛选条件的用户");
});

test("我的项目：0 个项目时给空态，告诉顾问请项目经理把你加入；没有立项角色不给可点的新建", async () => {
  me.roles = ["consultant"];
  stub.projects = async () => [];
  stub.confirmations = async () => [];
  const c = await render(<Projects />);
  const empty = c.querySelector('[role="status"]');
  expect(empty?.textContent).toContain("你还不是任何项目的成员，请项目经理把你加入");
  expect(c.textContent).not.toContain("点击进入项目驾驶舱");
  expect([...c.querySelectorAll("button")].filter((b) => b.textContent.includes("新建项目") && !b.disabled)).toHaveLength(0);
});

test("我的项目：业务负责人 0 个项目时空态里给“新建项目”", async () => {
  me.roles = ["project_lead"];
  stub.projects = async () => [];
  stub.confirmations = async () => [];
  const c = await render(<Projects />);
  const empty = c.querySelector('[role="status"]');
  expect(empty?.textContent).toContain("还没有项目");
  expect([...empty.querySelectorAll("button")].some((b) => b.textContent.includes("新建项目") && !b.disabled)).toBe(true);
});

test("我的项目：接口失败时显示加载失败", async () => {
  me.roles = ["consultant"];
  stub.projects = async () => { throw new Error("服务暂不可用"); };
  stub.confirmations = async () => [];
  const c = await render(<Projects />);
  expect(c.textContent).toContain("加载失败：服务暂不可用");
});

test("先行启动卡（我的任务抽屉）：清单加载失败时提示，不当成没有", async () => {
  me.roles = ["project_lead"];
  stub.portfolio = async () => [];
  stub.earlyStarts = async () => { throw new Error("超时"); };
  const c = await render(<EarlyStarts only="BANK-A" />);
  expect(c.textContent).toContain("先行启动清单加载失败：超时");
});
