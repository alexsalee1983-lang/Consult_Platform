// 六期 A170（#987）v4 自检：逐角色可见页清单，对照 docs/平台整体设计总成.md 2.2 与第三节。只用虚拟账号。
import { test } from "node:test";
import assert from "node:assert/strict";
import { access, canSee, visiblePages } from "./visibility.js";

const u = (roles, extra = {}) => ({ roles, ...extra });

test("逐角色可见页清单（54-v4）", () => {
  assert.deepEqual(visiblePages(u(["consultant"])), ["tasks", "projects", "panorama", "health", "intake"]);
  assert.deepEqual(visiblePages(u(["consultant"], { managesProjects: true })), ["tasks", "projects", "panorama", "health", "intake", "rules"]);
  assert.deepEqual(visiblePages(u(["knowledge_expert"])), ["tasks", "panorama", "health", "gaps", "linkPool", "intake", "kbSources", "kbPoison", "kbReview"]);
  assert.deepEqual(visiblePages(u(["knowledge_admin"])), ["tasks", "panorama", "health", "gaps", "linkPool", "intake", "rules", "kbOps",
    "kbSources", "kbBatches", "kbPoison", "kbMetrics", "kbReview"]);
  assert.deepEqual(visiblePages(u(["project_lead"])), ["tasks", "projects", "portfolio", "teamLoad", "deletions", "panorama", "health", "gaps",
    "intake", "rules", "indicators", "quality", "kbPoison"]);
  assert.deepEqual(visiblePages(u(["sys_admin"])), ["tasks", "platform"]);
  assert.deepEqual(visiblePages(u(["security_auditor"])), ["deletions", "audit"]);
  assert.deepEqual(visiblePages(u([])), []);
});

test("访问方式：只读、与我相关、例外卡", () => {
  assert.equal(access(u(["consultant"]), "health"), "read");
  assert.equal(access(u(["knowledge_expert"]), "gaps"), "mine");
  assert.equal(access(u(["knowledge_expert"]), "linkPool"), "mine");
  assert.equal(access(u(["security_auditor"]), "deletions"), "read");
  assert.equal(access(u(["project_lead"]), "deletions"), "edit");
  assert.equal(access(u(["sys_admin"]), "tasks"), "exceptions");
  assert.equal(access(u(["consultant"], { managesProjects: true }), "rules"), "read");
  assert.equal(access(u(["knowledge_admin"]), "rules"), "propose");
  assert.equal(access(u(["project_lead"]), "rules"), "approve");
});

test("系统管理员、审计员看不到知识全景与健康总览；顾问、专家看不到团队负载", () => {
  for (const r of ["sys_admin", "security_auditor"]) {
    assert.equal(canSee(u([r]), "panorama"), false);
    assert.equal(canSee(u([r]), "health"), false);
  }
  for (const r of ["consultant", "knowledge_expert"]) assert.equal(canSee(u([r]), "teamLoad"), false);
  assert.equal(canSee(u(["consultant"]), "gaps"), false);
  assert.equal(canSee(u(["security_auditor"]), "tasks"), false);
  assert.equal(canSee(u(["consultant"]), "unknown"), false);
});
