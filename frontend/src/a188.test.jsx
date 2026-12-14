// A188（#1430）：同一数字同源——项目待办数只取 /api/my-tasks（tasks/view.js projectTally），项目健康灯只取 health5 卡。
// 结构守卫（A196 #1440 核对）：同源约定（取数函数与接口），projectTally 本身另有行为断言；按源码文本断言是有意的，行为测试替代不了。
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "vitest";
import { projectTally } from "./tasks/view.js";

const here = dirname(fileURLToPath(import.meta.url));
const src = (f) => readFileSync(join(here, f), "utf-8");

test("项目待办数：驾驶舱“本项目待办”与项目栏驾驶舱角标同一函数、同一接口", () => {
  expect(src("pages/Overview.jsx")).toMatch(/projectTally\(box, p\.code\)/);
  expect(src("components/ProjectRail.jsx")).toMatch(/const todo = projectTally\(tasks, code\)\.n/);
  expect(src("components/ProjectRail.jsx")).not.toMatch(/const todo = items\.length/);    // 不再用多接口合并的驾驶舱待办条数
  const tasks = [{ project_code: "BANK-A", overdue: true }, { project_code: "BANK-A" }, { project_code: "GRID-B" },
    { project_code: "BANK-A", blocked: true }];
  expect(projectTally(tasks, "BANK-A")).toEqual({ n: 2, overdue: 1 });       // 别人的卡（blocked）不算
});

test("项目健康灯：项目卡、驾驶舱只读健康卡接口，前端不自算总灯", () => {
  expect(src("pages/Projects.jsx")).toMatch(/api\.projectsHealth\(\)/);
  expect(src("pages/Overview.jsx")).toMatch(/api\.projectHealth\(code\)/);
  for (const f of ["pages/Projects.jsx", "pages/Overview.jsx", "pages/Portfolio.jsx"]) {
    expect(src(f)).not.toMatch(/stepLights\([^)]*\)\.light|healthLight\(/);
  }
});
