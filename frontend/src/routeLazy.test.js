// #1195：路由页按需加载。App.jsx 只静态导入外壳（左栏、面包屑、搜索、顾问抽屉）和登录页，
// 结构守卫（A196 #1440 核对）：App.jsx 拆包方式（静态导入与 lazyPage），属构建约定；按源码文本断言是有意的，行为测试替代不了。
// 其余路由页一律经 lazyPage(() => import(...)) 拆包，免得主包又涨回 1.2MB。
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const app = readFileSync(new URL("./App.jsx", import.meta.url), "utf8");

test("App.jsx 不静态导入 pages/ 下的路由页（登录页除外）", () => {
  const eager = [...app.matchAll(/^import .* from "\.\/pages\/([^"]+)";/gm)].map((m) => m[1]);
  assert.deepEqual(eager, ["Login.jsx"]);
});

test("路由页经 lazyPage 按需加载，每页自带 Suspense 加载态", () => {
  assert.match(app, /function lazyPage\(load, name = "default"\)/);
  assert.match(app, /<Suspense fallback=\{<Loading \/>\}>/);
  // #1234 K2：KbReview、ExpertBench、KbSignoff 随单卡处理页 KbCard 一起拆包
  for (const p of ["Deliverable", "ProjectPages", "MyTasks", "KbCard"]) {
    assert.match(app, new RegExp(`lazyPage\\(\\(\\) => import\\("\\./pages/${p}\\.jsx"\\)`), p);
  }
});
