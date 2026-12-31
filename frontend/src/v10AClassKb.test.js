// 六期 issue 2537（v10 对齐第 5 步）：docs/v10对齐核对-2026-12-22.md 第 29～45 页（知识中心七页 + 管理规则页）的 A 类行，
// 逐条断言“v10 值”列的文案在对应页源码里存在，防第 4 步（#2036、#2037）补上的列、区块、按钮、页签悄悄回退。
// 依据：docs/v10元素清单.md 第 3 行（第 5 步 CI 断言）；docs/覆盖核对-2026-12-25.md 第二节第 4 行（#2190 只做了 B 类，见 v10BClass2190.test.js）。
// 口径：
// - 对应页源码 = 页面入口文件 + 它静态 import 的本地模块（递归，不含测试）；页面框（知识运营、平台管理页签）在 App.jsx，相关页把 App.jsx 一并算入口。
// - 一格按“；”拆；去掉“ ⟶ 去向”（去向由 selfcheck60 校验）；去掉“（甲|乙）”切换项的候选列表；“页签「X」”取 X；表头按“|”拆列。
// - 首尾“→”是链接箭头：平台 RelLink 组件统一在前面渲染“→ ”，这里去掉箭头只比文字。
// - 末尾数字是演示计数（全部 300、例外 4），去掉后比文字。
// - 下面 IDENTITY / CHART / DATA / COMPOSED 是逐条说明过的例外，每条都必须对得上核对表里真实存在的行或文案（防例外表过期）。
// 本测试只读不改页面；发现真缺口按 issue 2537 先列 PR 评论、另开单，不在这里放宽。
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join, dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = dirname(fileURLToPath(import.meta.url));
const ROOT = join(SRC, "..", "..");

// 页码 → 页面入口（相对 frontend/src）。路由见 App.jsx。
const PAGES = {
  29: ["pages/KbPanorama.jsx"],                    // kpano  /kb/panorama
  30: ["pages/KbProduct.jsx"],                     // kprod  /kb/product
  31: ["pages/KbPanorama.jsx"],                    // kdom   /kb/panorama?domain=（全景按域视图）
  32: ["pages/KbHealth.jsx"],                      // health /kb/health
  33: ["pages/KbGaps.jsx"],                        // gap    /kb/gaps
  34: ["pages/KbIntake.jsx"],                      // intake /kb/intake
  35: ["pages/KbBatches.jsx", "App.jsx"],          // kopsk  /kb/batches（Ops 框与页签在 App.jsx）
  36: ["pages/Settings.jsx"],                      // me     /settings
  37: ["pages/SettingsRules.jsx"],                 // rules-prod   /settings/rules?tab=prod
  38: ["pages/SettingsRules.jsx"],                 // rules-deliv
  39: ["pages/SettingsRules.jsx"],                 // rules-kb
  40: ["pages/SettingsRules.jsx"],                 // rules-ver
  41: ["pages/SettingsRules.jsx"],                 // p59-templates（规则与阈值 › 公司模板，CompanyTemplates.jsx）
  42: ["pages/AdminStatus.jsx", "App.jsx"],        // padmin /admin/*（Admin 框标题“平台管理”在 App.jsx）
  43: ["pages/Audit.jsx"],                         // auditlog /audit
  44: ["pages/Indicators.jsx"],                    // metrics /indicators
  45: ["pages/QualityIncidents.jsx"],              // qevents /quality-incidents
};

function resolveImport(from, spec) {
  const base = resolve(dirname(from), spec);
  for (const p of [base, `${base}.jsx`, `${base}.js`, join(base, "index.js")]) if (existsSync(p) && /\.jsx?$/.test(p)) return p;
  return null;
}
function corpus(entries) {
  const seen = new Set();
  const stack = entries.map((e) => join(SRC, e));
  while (stack.length) {
    const f = stack.pop();
    if (seen.has(f)) continue;
    seen.add(f);
    const text = readFileSync(f, "utf8");
    if (f.endsWith("App.jsx")) continue;   // App.jsx 只取自身文案（页面框），不顺着它的 import 扩到全站
    for (const m of text.matchAll(/from\s+["'](\.[^"']+)["']/g)) {
      const p = resolveImport(f, m[1]);
      if (p && !p.includes(".test.")) stack.push(p);
    }
  }
  return [...seen].map((f) => readFileSync(f, "utf8")).join("\n");
}
const CORPUS = Object.fromEntries(Object.entries(PAGES).map(([k, v]) => [k, corpus(v)]));

// 核对表 A 类行：| 编号 | 元素 | v10 值 | 平台值 | 建议 |（格内“\|”是转义的竖线）
const MD = readFileSync(join(ROOT, "docs", "v10对齐核对-2026-12-22.md"), "utf8");
const PIPE = "\u0000";
const ROWS = MD.split("\n").filter((l) => /^\| A-(29|3\d|4[0-5])-\d+ \|/.test(l)).map((l) => {
  const c = l.split("\\|").join(PIPE).split("|").map((s) => s.trim().split(PIPE).join("|"));
  return { id: c[1], page: Number(c[1].split("-")[1]), el: c[2], v10: c[3] };
});

function tokens(v) {
  return v.split("；")
    .map((s) => s.replace(/\s*⟶.*$/, "").replace(/（[^（）]*\|[^（）]*）/g, "").replace(/^页签「(.*)」$/, "$1").trim())
    .flatMap((s) => s.split("|"))
    .map((s) => s.trim().replace(/^→\s*/, "").replace(/\s*→$/, "").trim())
    .filter(Boolean);
}

// 身份行：不是文案。核对表口径注明“项目经理、知识专家、知识管理员无测试账号……平台拒绝访问的身份该页内容无法比对，只记一条身份差异”，
// 页面可见性由 visibility.js（前端）与 backend/tests/test_permissions.py（后端权限矩阵）守，改可见性须走权限变更，不在文案扫描里断言。
// A-35-1、A-37-1～A-41-1 经 #2544 负责人 01-01 选项 1 改记 D 类（以总成为准，不改权限）；A-43-1 平台已满足（审计员可进 audit）。
const IDENTITY = ["A-35-1", "A-37-1", "A-38-1", "A-39-1", "A-40-1", "A-41-1", "A-43-1"];
// 图表行：v10 值是图表个数（“1 个”），不是文案；这里断言对应页源码里确有图（svg 或图表组件），个数由各页测试与 selfcheck60 管。
const CHART = ["A-30-7", "A-34-1", "A-36-3", "A-37-4", "A-38-3", "A-39-4", "A-40-4", "A-41-6", "A-42-6", "A-45-2", "A-45-5"];
const CHART_MARK = /<svg|<polyline|<Ring|<Spark|<Bar|<Line|<Donut|<Trend|<Heat|<Flow|<\w*Chart/;
// 数据渲染：不是界面文案，来自后端数据或演示数据。
const DATA = {
  "A-30-4|SOC 运营体系设计": "产品名来自 /api/kb/panorama options.products（产品目录种子数据）",
  "A-30-4|IRE 事件响应": "同上",
  "A-30-4|DSM 数据安全管理体系": "同上",
  "A-31-1|09 安全监测与运营": "域标题来自本体（控制域种子数据），v10 演示取 09 域",
  "A-31-4|G-009": "缺口编号是演示数据（缺口编号链接见 kbV10Align2036a.test.jsx）",
  "A-31-4|G-010": "同上",
  "A-31-4|G-011": "同上",
  "A-45-1|QE-0105 · P2 · 差距报告引用了已废止条款": "演示质量事件，标题来自 /api/quality-incidents 数据",
};
// 渲染时拼接：源码是模板串，页面上连成一串。
const COMPOSED = {
  "A-29-2|对照 2026-12-01": ["`对照 ${asOf}`"],                                   // KbPanorama.jsx：现状 / 对照某日切换，日期是所选日
  "A-40-5|生效 v(n+1) 0": ["生效 v(n+1)"],                                         // CompanyTemplates.jsx 审批链五段，末尾是计数
  "A-40-5|批准 r8": ["`批准 ${next}`"],                                            // SettingsRules.jsx：规则集下一版本号
  "A-41-3|模板库清单 v1 · 41 项": ["模板库清单 v1 · {LIB_TOTAL} 项"],              // CompanyTemplates.jsx：合计按清单算
  "A-41-7|资料清单基线候选 1": ["资料清单", "基线{c ? `候选 ${c}` : \"生效\"}"],   // CompanyTemplates.jsx BaselineList：{基线类}基线候选 n / 生效
  "A-41-7|观察清单基线生效": ["观察清单", "基线{c ? `候选 ${c}` : \"生效\"}"],
};

test("核对表第 29～45 页 A 类共 72 行，每页都有", () => {
  assert.equal(ROWS.length, 72, "核对表 A 类行数变了：先改本测试的口径再改表");
  assert.deepEqual([...new Set(ROWS.map((r) => r.page))], Object.keys(PAGES).map(Number));
});

test("例外表每条都对得上核对表里真实的行或文案", () => {
  const byId = Object.fromEntries(ROWS.map((r) => [r.id, r]));
  for (const id of IDENTITY) assert.match(byId[id]?.el || "", /身份$/, `IDENTITY 过期：${id}`);
  for (const id of CHART) assert.match(byId[id]?.el || "", /图表$/, `CHART 过期：${id}`);
  const all = new Set(ROWS.flatMap((r) => tokens(r.v10).map((t) => `${r.id}|${t}`)));
  for (const k of [...Object.keys(DATA), ...Object.keys(COMPOSED)]) assert.ok(all.has(k), `例外过期：${k}`);
  const typed = new Set([...IDENTITY, ...CHART]);
  for (const r of ROWS) if (/(身份|图表)$/.test(r.el)) assert.ok(typed.has(r.id), `新的身份/图表行没归类：${r.id}`);
});

test("图表行：对应页源码里有图", () => {
  const miss = CHART.map((id) => ROWS.find((r) => r.id === id)).filter((r) => !CHART_MARK.test(CORPUS[r.page])).map((r) => `${r.id} ${r.el}`);
  assert.deepEqual(miss, [], `v10 有图、对应页源码里找不到图：\n${miss.join("\n")}`);
});

test("核对表第 29～45 页 A 类逐条文案在对应页源码中存在", () => {
  const miss = [];
  let n = 0;
  for (const r of ROWS) {
    if (IDENTITY.includes(r.id) || CHART.includes(r.id)) continue;
    for (const t of tokens(r.v10)) {
      const key = `${r.id}|${t}`;
      if (DATA[key]) continue;
      n += 1;
      const src = CORPUS[r.page];
      const need = COMPOSED[key] || [src.includes(t) ? t : t.replace(/\s*\d+$/, "")];
      const lack = need.filter((p) => !src.includes(p));
      if (lack.length) miss.push(`${r.id} ${r.el}：${t}（缺 ${lack.join("、")}）`);
    }
  }
  assert.ok(n >= 200, `扫描条数异常：${n}`);
  assert.deepEqual(miss, [], `核对表 A 类文案在对应页源码中找不到：\n${miss.join("\n")}`);
});
