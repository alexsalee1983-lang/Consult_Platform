// #1127：作业指导书验证清单与按角色 e2e 用例对账。清单改了（编号增删、不再标 ✓、锚点变了）这里报出哪些用例过时、哪些行没覆盖。
import assert from "node:assert/strict";
import test from "node:test";
import { loadChecklist, parseChecklist, reconcile } from "../e2e/sop/checklist.js";
import { ALL_CASES, CASES } from "../e2e/sop/cases.js";

const SAMPLE = `### 附录 B
| D07 | 顾问 | 只有启动会有会议模式 | 是 |
### 附录 C 验证清单
| 编号 | 路由 / 页面锚点 | 操作 | 预期 | 需模型 | 适合自动化 |
|---|---|---|---|---|---|
| G1 | \`/login\` | 登录 | 左栏有我的任务 | 否 | 是 |
| G2 | \`/my-tasks\` | 看 | 卡片出现 | 否 | 是（只验可达） |
| G4 | \`/project/:code/n1-mat\` | 生成 | 待签署 | 是 | 否 |`;

test("解析清单：只读附录 C，“适合自动化”为“是”的行标为可自动化", () => {
  const rows = parseChecklist(SAMPLE);
  assert.deepEqual(Object.keys(rows), ["G1", "G2", "G4"]);
  assert.equal(rows.G1.auto, true);
  assert.equal(rows.G2.reachOnly, true);
  assert.equal(rows.G4.auto, false);
  assert.match(rows.G4.route, /n1-mat/);
});

test("对账：报未覆盖与过时", () => {
  const rows = parseChecklist(SAMPLE);
  const r = reconcile(rows, [
    { id: "G1", anchors: ["/login"] },
    { id: "G4", anchors: ["/project/:code/n1-mat"] },
    { id: "G9", anchors: [] },
    { id: "G2", anchors: ["/projects"] },
  ]);
  assert.deepEqual(r.missing, []);
  assert.deepEqual(r.stale, ["G4：清单不再标“适合自动化”", "G9：清单里已没有这一行", "G2：清单锚点不含 /projects"]);
  assert.deepEqual(reconcile(rows, [{ id: "G1", anchors: ["/login"] }]).missing, ["G2"]);
});

test("用例编号不重复，按角色前缀归组", () => {
  const ids = ALL_CASES.map((c) => c.id);
  assert.equal(new Set(ids).size, ids.length);
  const prefix = { CONSULTANT: "G", PM: "P", KB_EXPERT: "E", KB_ADMIN: "K", BIZ_OWNER: "L", SYSADMIN: "S", AUDITOR: "AU" };
  for (const [k, cs] of Object.entries(CASES)) for (const c of cs) assert.equal(c.id.replace(/\d+$/, ""), prefix[k], `${c.id} 不属 ${k}`);
});

test("仓库里的验证清单（作业指导书附录 C）与用例一一对应，八个角色都有", () => {
  const rows = loadChecklist();
  assert.ok(rows, "docs/作业指导书/作业指导书.md 不在，清单对账不能跳过");
  assert.ok(Object.keys(rows).length > 50, "附录 C 没解析出来");
  assert.deepEqual(reconcile(rows, ALL_CASES), { missing: [], stale: [] });
});
