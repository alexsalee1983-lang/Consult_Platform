// #1152 D40：平台管理页签名与页内标题一致（54-v4：用户与权限、模型与网关、运行配置、运行状况）
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "vitest";
import { ADMIN_TABS } from "../systemTabs.js";

const PAGE = { "/admin/users": "Users.jsx", "/admin/models": "Models.jsx", "/admin/runtime-config": "RuntimeConfig.jsx", "/admin/status": "AdminStatus.jsx", "/admin/storage": "AdminStorage.jsx" };
const src = (f) => readFileSync(join(process.cwd(), "src", "pages", f), "utf8");

test("平台管理每个页签的页内标题与页签名相同", () => {
  for (const t of ADMIN_TABS) {
    const titles = [...src(PAGE[t.to]).matchAll(/PageHeader[^>]*?title="([^"]+)"/g)].map((m) => m[1]);
    expect(titles.length, t.to).toBeGreaterThan(0);
    for (const x of titles) expect(x, t.to).toBe(t.label);
  }
});

test("登录提示里的页名也用“用户与权限”", () => {
  const auth = readFileSync(join(process.cwd(), "src", "auth.jsx"), "utf8");
  expect(auth).not.toMatch(/用户与角色/);
});
