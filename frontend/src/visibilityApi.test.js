// 六期 A189：前后端权限对拍（前端这一半）。visibilityApi.json 每个页面键写明可见角色与对应接口，
// 这里核对 visibility.js 逐角色可见性与表一致；后端 tests/test_visibility_api.py 用同一张表核对接口 403。只用虚拟账号。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { access, canSee, PAGE_KEYS } from "./visibility.js";

const { pages } = JSON.parse(readFileSync(new URL("./visibilityApi.json", import.meta.url), "utf8"));
const ROLES = ["consultant", "project_lead", "knowledge_expert", "knowledge_admin", "sys_admin", "security_auditor"];

test("每个页面键都登记在对拍表里，表里没有多余的键", () => {
  assert.deepEqual(Object.keys(pages).sort(), [...PAGE_KEYS].sort());
});

test("逐页面键 × 单一角色：前端可见 ⇔ 对拍表 roles（含只报告）", () => {
  for (const [key, p] of Object.entries(pages)) {
    for (const r of ROLES) {
      const want = p.roles.includes(r) || (p.report || []).includes(r);
      assert.equal(canSee({ roles: [r] }, key), want, `${key} × ${r}`);
    }
    for (const r of p.report || []) assert.equal(access({ roles: [r] }, key), "report", `${key} × ${r} 只报告`);
    for (const r of p.wider || []) assert.ok(p.理由, `${key} 后端放宽 ${r} 须写理由`);
  }
});
