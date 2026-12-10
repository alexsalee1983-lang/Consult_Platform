// #1127：作业指导书验证清单与按角色 e2e 用例对账。清单改了（编号增删、不再标 ✓、锚点变了）这里报出哪些用例过时、哪些行没覆盖。
import assert from "node:assert/strict";
import test from "node:test";
import { loadChecklist, parseChecklist, reconcile } from "../e2e/sop/checklist.js";
import { ALL_CASES, CASES } from "../e2e/sop/cases.js";

const SAMPLE = `| 编号 | 页面锚点 / 路由 | 操作 | 预期 | 自动化 |
|---|---|---|---|---|
| G1 | \`/login\` | 登录 | 左栏有我的任务 | ✓ |
| G2 | \`/my-tasks\` | 看 | 卡片出现 | ✓（只验可达） |
| G4 | \`/project/:code/n1-mat\` | 生成（模型） | 待签署 | |`;

test("解析清单：只把自动化列带 ✓ 的行标为可自动化", () => {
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
  const prefix = { CONSULTANT: "G", PM: "P", KB_ADMIN: "K" };
  for (const [k, cs] of Object.entries(CASES)) for (const c of cs) assert.ok(c.id.startsWith(prefix[k]), `${c.id} 不属 ${k}`);
});

test("仓库里的验证清单与用例一一对应", (t) => {
  const rows = loadChecklist();
  if (!rows) return t.skip("docs/作业指导书/验证清单.md 尚未合入，跳过对账");
  const prefixes = new Set(ALL_CASES.map((c) => c.id.replace(/\d+$/, "")));
  const scoped = Object.fromEntries(Object.entries(rows).filter(([id]) => prefixes.has(id.replace(/\d+$/, ""))));
  assert.deepEqual(reconcile(scoped, ALL_CASES), { missing: [], stale: [] });
});
