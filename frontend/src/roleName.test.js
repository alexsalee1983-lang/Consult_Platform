// 六期 A177：角色名统一“项目经理”（负责人 12-08，54-v4 分诊第三节）。
// 结构守卫（A196 #1440 核对）：全仓称谓扫描；按源码文本断言是有意的，行为测试替代不了。
// 界面文案不出现“项目负责人”：我方项目角色叫“项目经理”，project_lead 角色叫“咨询业务负责人”。
// 客户方称谓（客户项目负责人、双方项目负责人）是对方职务，不在此列，前端本就不写死。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, dirname, relative } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = dirname(fileURLToPath(import.meta.url));

function files(dir) {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) return files(p);
    return /\.(jsx?|html)$/.test(n) && !/\.test\.jsx?$/.test(n) ? [p] : [];
  });
}

test("前端源码（含注释）不出现“项目负责人”", () => {
  const bad = [];
  for (const f of files(SRC)) {
    readFileSync(f, "utf8").split("\n").forEach((line, i) => {
      if (line.includes("项目负责人")) bad.push(`${relative(SRC, f).replaceAll("\\", "/")}:${i + 1}`);
    });
  }
  assert.deepEqual(bad, []);
});

test("project_lead 角色显示名为“业务负责人”（术语表 T12）", () => {
  const auth = readFileSync(join(SRC, "auth.jsx"), "utf8");
  assert.match(auth, /project_lead:\s*"业务负责人"/);
});
