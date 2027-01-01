// 六期 issue 2190（附录 G B 类存在性扫描）：总成附录 G 的 B 类 84 条（平台多出、负责人 12-23 同意保留）逐条断言
// 文案仍在平台源码里（frontend/src + backend/app，不含测试），防回退。来源：docs/覆盖核对-2026-12-25.md 第 4 行。
// 口径：附录 G 表即 v10元素清单.md 与平台实抽比对出的 B 类（docs/v10对齐核对-2026-12-22.md），这里直接读附录 G。
// - 一格按“；”拆成多条，表格行再按“ / ”拆列；去掉“→ 路径”去向（去向由 selfcheck60 校验）。
// - 数字是演示数据（今天 1、与基线不同的 28 项），按数字切开后各段都要在；含空格的（访谈提纲 文档）按空格切开各段都要在。
// - 下面 DATA / COMPOSED / SUPERSEDED 是逐条说明过的例外，每条都必须对得上附录 G 里真实存在的文案（防例外表过期）。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = dirname(fileURLToPath(import.meta.url));
const ROOT = join(SRC, "..", "..");

function sources(dir, re, out = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) { if (n !== "__pycache__" && n !== "node_modules") sources(p, re, out); }
    else if (re.test(n) && !n.includes(".test.")) out.push(readFileSync(p, "utf8"));
  }
  return out;
}
const CORPUS = [...sources(SRC, /\.(jsx?|tsx?)$/), ...sources(join(ROOT, "backend", "app"), /\.py$/)].join("\n");

// 附录 G 表行：| 编号 | 页面 | 写回层 | 平台元素 |
const MD = readFileSync(join(ROOT, "docs", "平台整体设计总成.md"), "utf8");
const SEC = MD.slice(MD.indexOf("## 附录 G"));
const ROWS = SEC.split("\n").filter((l) => /^\| B-\d+-\d+ \|/.test(l)).map((l) => {
  const c = l.split("|").map((s) => s.trim());
  return { id: c[1], page: c[2], layer: c[3], el: c[4] };
});

function tokens(el) {
  return el.split(/；|\s\/\s/)
    .map((s) => s.replace(/\s*→\s*\/\S*$/, "").replace(/^→\s*/, "").replace(/^\/\s*|\s*\/$/g, "").trim())
    .filter(Boolean);
}

// 数据渲染：控制域名称来自本体（种子数据），不是界面文案。
const DOMAINS = ["治理与战略", "人员与组织", "风险与合规", "资产与配置", "网络与边界", "主机与应用", "身份与访问",
  "数据安全与个人信息", "安全监测与运营", "事件响应与报告", "业务连续性与恢复", "供应"];
const DATA = { "B-29-3": DOMAINS.slice(0, 3), "B-32-1": DOMAINS };   // B-29-3 附录 G 原文在第 3 个域处截断
// 渲染时拼接：源码分两段，页面上连成一串。
const COMPOSED = {
  "B-8-1|咨询档位：标准": ["咨询档位：{", "标准"],                       // DepthChange.jsx：咨询档位：{档位名}
  "B-20-2|标为须客户高层定": ["标为{", "须客户高层定"],                 // Tradeoffs.jsx：标为{DECIDERS}
  "B-20-2|标为顾问可定": ["标为{", "顾问可定"],
  "B-29-1|行业参考只提示，不作依据": ["行业参考", "只提示，不作依据"],   // KbPanorama.jsx：REF + NO_BASIS
  "B-29-2|行业参考只提示，不作依据": ["行业参考", "只提示，不作依据"],
};
// 已被 A 类对齐取代：#2036（PR 2042）缺口清单表头按 v10 列改为 编号 / 缺口 · 怎么来的 / 域 · 层 / 状态 / 来源 / 卡在 …；
// 附录 G 写的是改前的平台列，冲突按原表（v10），这里断言取代后的列在。
const SUPERSEDED = { "B-33-1|格子（产品 × 控制域）": ["缺口 · 怎么来的"], "B-33-1|谁": ["域 · 层"], "B-33-1|卡了": ["卡在"],
  "B-33-1|为谁急": ["个项目要用"] };   // #2566：总成 v3.7 6.3 “为谁急”并入“影响”列（解锁 N 章 · N 个项目要用）

function parts(t) {
  return t.split(/\s*[（(]?\d+[)）%]?\s*/).flatMap((s) => s.split(/\s+/)).filter(Boolean);
}

test("附录 G B 类共 84 条", () => {
  assert.equal(ROWS.length, 84, "附录 G 表行数变了：先改本测试的口径再改表");
});

test("例外表每条都对得上附录 G 里真实的文案", () => {
  const all = new Set(ROWS.flatMap((r) => tokens(r.el).map((t) => `${r.id}|${t}`)));
  for (const [id, names] of Object.entries(DATA)) for (const n of names) assert.ok(all.has(`${id}|${n}`), `DATA 过期：${id} ${n}`);
  for (const k of [...Object.keys(COMPOSED), ...Object.keys(SUPERSEDED)]) assert.ok(all.has(k), `例外过期：${k}`);
});

test("附录 G B 类逐条文案在平台源码中存在", () => {
  const miss = [];
  let n = 0;
  for (const r of ROWS) {
    for (const t of tokens(r.el)) {
      if (DATA[r.id]?.includes(t)) continue;
      n += 1;
      const key = `${r.id}|${t}`;
      const need = COMPOSED[key] || SUPERSEDED[key] || (CORPUS.includes(t) ? [] : parts(t));
      const lack = need.filter((p) => !CORPUS.includes(p));
      if (lack.length) miss.push(`${r.id} ${r.page}：${t}（缺 ${lack.join("、")}）`);
    }
  }
  assert.ok(n >= 230, `扫描条数异常：${n}`);
  assert.deepEqual(miss, [], `附录 G B 类文案在源码中找不到：\n${miss.join("\n")}`);
});
