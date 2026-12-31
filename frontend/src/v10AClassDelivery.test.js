// 六期 issue 2538（v10 对齐第 5 步 · A 类存在性扫描）：docs/v10对齐核对-2026-12-22.md 第 1～28 页
// （首页三页、我的任务、驾驶舱六页、工序页、交付设置）A 类 113 行，逐条断言“v10 列”文案仍在前端源码里（frontend/src，不含测试），防回退。
// 依据：docs/v10元素清单.md 第 3 行（第 5 步 CI 断言）；docs/覆盖核对-2026-12-25.md 第二节第 4 行（issue 2190 只做了 B 类，见 v10BClass2190.test.js）。
// 口径（仿 v10BClass2190）：
// - 一格按“；”拆成多条；表格 / 表头行再按“|”拆列；页签「X」取 X；切换项去掉括号里的同组选项；“ ⟶ 去向”只取前面的文字。
// - 数字是演示数据（全部 5、回收 5、全部认（2）），按数字切开后各段都要在；含空格的（▾ ORG 组织与职责）按空格切开各段都要在。
// - 去向行（A-5-4、A-15-7、A-22-3）另断言 v10 所指工序路由段与文字在同一处源码里（相距 300 字内）。
// - 下面 DATA / CHART 是逐条说明过的例外，每条都必须对得上核对表里真实存在的条目（防例外表过期），不静默跳过。
// - issue 2493（负责人 12-30“同意”）改字样的两处是 v10 现场调研 › 回收关口标题（六条）与收尾 › 归档包清单，
//   都不在第 1～28 页 A 类行里（已逐行核对），本测试无需为它设例外；D-5-1（日程、回收与汇总去向悬空，待负责人定）
//   只扫按钮文字，不断言去向。issue 2428、2445、2451、2456 的待拍板口径不涉及。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = dirname(fileURLToPath(import.meta.url));
const ROOT = join(SRC, "..", "..");

function sources(dir, out = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) { if (n !== "node_modules") sources(p, out); }
    else if (/\.(jsx?|json)$/.test(n) && !n.includes(".test.")) out.push(readFileSync(p, "utf8"));
  }
  return out;
}
const CORPUS = sources(SRC).join("\n");

// 核对表行：| 编号 | 页面：类型 | v10 | 平台 | 处理 |（格内“\|”是列分隔）
const MD = readFileSync(join(ROOT, "docs", "v10对齐核对-2026-12-22.md"), "utf8");
const ROWS = MD.split("\n").filter((l) => /^\| A-([1-9]|1\d|2[0-8])-\d+ \|/.test(l)).map((l) => {
  const c = l.replaceAll("\\|", "\u0001").split("|").map((s) => s.trim().replaceAll("\u0001", "|"));
  return { id: c[1], kind: c[2], v10: c[3] };
});

function tokens(r) {
  return r.v10.split("；").flatMap((t) => {
    t = t.replace(/^页签「(.*)」$/, "$1");
    if (/切换项/.test(r.kind)) t = t.replace(/（[^（]*\|[^（]*）$/, "");
    const label = t.replace(/\s*⟶.*$/, "").trim();
    return (/表格|表头/.test(r.kind) ? label.split("|") : [label]).map((s) => s.trim()).filter(Boolean);
  });
}
function parts(t) {
  return t.split(/\s*[（(]?\d+[)）%]?\s*/).flatMap((s) => s.split(/\s+/)).filter(Boolean);
}

// 数据渲染：不是界面文案，来自项目数据。
const DATA = {
  // 取证矩阵列头读项目全景 › 组织架构的客户部门（EvidenceMap.jsx：列头读组织架构，部门只在那里增删），v10 演示的是 BANK 类部门名。
  "A-16-3": ["法律合规", "个人金融", "信用卡"],
  // 取舍决策卡标题由 Agent 按项目起草（Tradeoffs），v10 演示三张卡；区块“取舍决策卡”本身照扫。
  "A-20-2": ["D-1 · 数据分类分级推进方式", "D-2 · 数据安全组织", "D-3 · 日志平台"],
};
// 图表行（“N 个 / 0 个 → 补图表”）没有文案可扫：只比有无与个数，由第 4 步各页测试与 selfcheck60（2.11-3 图表文字不出界）守；
// 这里逐条列编号，并断言源码里图表组件（charts.jsx 的导出 / 内联 <svg）用到的处数不少于这些行要求的总数。
const CHART = ["A-3-4", "A-6-4", "A-7-4", "A-8-4", "A-9-4", "A-10-3", "A-13-2", "A-14-3", "A-15-5", "A-17-4",
  "A-18-3", "A-19-4", "A-20-4", "A-21-4", "A-22-1", "A-23-4", "A-24-3", "A-25-3", "A-27-2", "A-28-3"];

test("核对表第 1～28 页 A 类共 113 行", () => {
  assert.equal(ROWS.length, 113, "核对表行数变了：先改本测试的口径再改表");
});

test("例外表每条都对得上核对表里真实的条目", () => {
  const byId = Object.fromEntries(ROWS.map((r) => [r.id, r]));
  for (const [id, names] of Object.entries(DATA)) for (const n of names) assert.ok(byId[id] && tokens(byId[id]).includes(n), `DATA 过期：${id} ${n}`);
  assert.deepEqual(ROWS.filter((r) => /图表/.test(r.kind)).map((r) => r.id), CHART, "CHART 与核对表图表行不一致");
});

test("第 1～28 页 A 类逐条文案在前端源码中存在", () => {
  const miss = [];
  let n = 0;
  for (const r of ROWS) {
    if (CHART.includes(r.id)) continue;
    for (const t of tokens(r)) {
      if (DATA[r.id]?.includes(t)) continue;
      n += 1;
      if (CORPUS.includes(t)) continue;
      const lack = parts(t).filter((p) => !CORPUS.includes(p));
      if (lack.length) miss.push(`${r.id} ${r.kind}：${t}（缺 ${lack.join("、")}）`);
    }
  }
  assert.ok(n >= 330, `扫描条数异常：${n}`);
  assert.deepEqual(miss, [], `核对表 A 类文案在源码中找不到：\n${miss.join("\n")}`);
});

test("去向行：v10 所指工序路由段与文字同处", () => {
  const rows = ROWS.filter((r) => /去向/.test(r.kind));
  assert.deepEqual(rows.map((r) => r.id), ["A-5-4", "A-15-7", "A-22-3"]);
  const miss = [];
  for (const r of rows) {
    for (const t of r.v10.split("；")) {
      const m = t.match(/^(.*?)\s*⟶\s*→\S+?（\/project\/C\/([\w-]+)）$/);
      assert.ok(m, `去向格式变了：${r.id} ${t}`);
      const label = m[1].replace(/\s*→$/, "").trim();
      const near = [...CORPUS.matchAll(new RegExp(m[2], "g"))].some((x) => CORPUS.slice(Math.max(0, x.index - 300), x.index + 300).includes(label));
      if (!near) miss.push(`${r.id}：${label} → ${m[2]}`);
    }
  }
  assert.deepEqual(miss, [], `去向与 v10 不一致：\n${miss.join("\n")}`);
});

test("图表行：源码里图表处数不少于 A 类要求的总数", () => {
  const need = ROWS.filter((r) => CHART.includes(r.id)).reduce((s, r) => s + Number(r.v10.match(/^(\d+) 个$/)[1]), 0);
  const have = (CORPUS.match(/<svg\b/g) || []).length;
  assert.ok(need >= 20 && have >= need, `图表处数 ${have} 少于要求 ${need}`);
});
