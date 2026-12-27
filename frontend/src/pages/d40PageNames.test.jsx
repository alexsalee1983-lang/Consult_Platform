// #1152 D40：平台管理页签名与页内标题一致（54-v4：用户与权限、模型与网关、运行配置、运行状况）
// A196（#1440）：页内标题改为渲染断言（原先按字符串读页面源码）。接口打桩，只用虚拟账号
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, expect, test, vi } from "vitest";
import { ADMIN_TABS } from "../systemTabs.js";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};
vi.mock("../api.js", async (orig) => (await import("../testUtils.jsx")).apiStub(orig, () => stub));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ status: "ok", user: { username: "admin1", roles: ["sys_admin"] } }) }));
const { mount, unmount } = await import("../testUtils.jsx");
const PAGE = {
  "/admin/users": () => import("./Users.jsx"), "/admin/models": () => import("./Models.jsx"),
  "/admin/runtime-config": () => import("./RuntimeConfig.jsx"), "/admin/status": () => import("./AdminStatus.jsx"),
};
afterEach(unmount);

// #2037：60-v10 padmin 四个页签共用页标题“平台管理”，页签名写在页头说明第一句
test("平台管理每个页签：页标题为平台管理，页头说明以页签名开头", async () => {
  stub.health = async () => ({ status: "ok", checks: {} });
  expect(ADMIN_TABS.map((t) => t.to).sort()).toEqual(Object.keys(PAGE).sort());
  for (const t of ADMIN_TABS) {
    const { default: Page } = await PAGE[t.to]();
    const c = await mount(<Page />, { path: t.to });
    await vi.waitFor(() => expect(c.querySelector("h1"), t.to).not.toBeNull());
    expect(c.querySelector("h1").textContent, t.to).toBe("平台管理");
    expect(c.querySelector("h1").nextElementSibling?.textContent || "", t.to).toMatch(new RegExp(`^${t.label}`));
    unmount();
  }
});

// 结构守卫：登录失败提示是运行时文案分支，扫源码防旧名回来
test("登录提示里的页名也用“用户与权限”", () => {
  const auth = readFileSync(join(process.cwd(), "src", "auth.jsx"), "utf8");
  expect(auth).not.toMatch(/用户与角色/);
});
