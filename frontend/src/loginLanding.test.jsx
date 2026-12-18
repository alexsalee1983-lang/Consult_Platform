// 六期 修复（负责人 2026-12-15）：正常登录进首页，链接进来（有权限）回原页面
import { expect, test } from "vitest";
import { loginLanding } from "./auth.jsx";

const consultant = { roles: ["consultant"], prefs: null };
const auditor = { roles: ["security_auditor"], prefs: null };

test("空、根、登录页、一级导航页 → 首页", () => {
  for (const f of ["//evil.com", "https://evil.com", "/" + String.fromCharCode(92) + "evil.com", "evil"]) {
    expect(loginLanding(f, consultant)).toBe("/my-tasks");
  }
});
test("项目内页、带 query 的条目页 → 原页面", () => {
  expect(loginLanding("/project/BANK-A/deliverables", consultant)).toBe("/project/BANK-A/deliverables");
  expect(loginLanding("/kb/card/entry?id=12", consultant)).toBe("/kb/card/entry?id=12");
  expect(loginLanding("/kb/intake?batch=3", consultant)).toBe("/kb/intake?batch=3");
});
test("无权限深链 → 首页", () => {
  expect(loginLanding("/admin/users", consultant)).toBe("/my-tasks");
  expect(loginLanding("/audit/deletions", consultant)).toBe("/my-tasks");
  expect(loginLanding("/project/BANK-A", auditor)).toBe("/audit");
});
test("审计员根路径 → /audit；自选首页按自选", () => {
  expect(loginLanding("/", auditor)).toBe("/audit");
  const u = { roles: ["consultant"], prefs: { home_page: "projects", home_options: [{ key: "projects" }] } };
  expect(loginLanding("/my-tasks", u)).toBe("/projects");
});
test("站外或畸形路径 → 首页", () => {
  for (const f of ["//evil.com", "https://evil.com", "/"+String.fromCharCode(92)+"evil.com", "evil"]) expect(loginLanding(f, consultant)).toBe("/my-tasks");
});
