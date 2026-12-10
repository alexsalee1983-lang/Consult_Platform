// #1127：作业指导书验证清单（docs/作业指导书/作业指导书.md 附录 C）解析。
// 每行：编号 | 路由 / 页面锚点 | 操作 | 预期 | 需模型 | 适合自动化。只取“适合自动化”列为“是”（或 ✓）的行；用例与清单编号一一对应，src/sopChecklist.test.js 对账（清单改了能看出哪些用例过时）。
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

export const CHECKLIST = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "docs", "作业指导书", "作业指导书.md");

// 返回 { 编号: { route, op, expect, auto, reachOnly } }，只含表格数据行
// 书里有附录 C 标题时只读它之后的表（附录 B 的缺陷表也是“| D07 |”这种行）
export const SECTION = /^#+\s*附录 C 验证清单/m;
export function parseChecklist(text) {
  const rows = {};
  const at = text.search(SECTION);
  for (const line of (at >= 0 ? text.slice(at) : text).split(/\r?\n/)) {
    const m = line.match(/^\|\s*([A-Z]+\d+)\s*\|(.*)\|\s*$/);
    if (!m) continue;
    const cols = m[2].split("|").map((c) => c.trim());
    const auto = cols[cols.length - 1] || "";
    rows[m[1]] = { route: cols[0], op: cols[1], expect: cols[2], auto: auto.startsWith("是") || auto.includes("✓"), reachOnly: auto.includes("只验可达") };
  }
  return rows;
}

export function loadChecklist(path = CHECKLIST) {
  return existsSync(path) ? parseChecklist(readFileSync(path, "utf8")) : null;
}

// 对账：未覆盖 = 清单标 ✓ 但没有用例；过时 = 用例编号在清单里不存在、不再标 ✓，或用例路由不在该行锚点里
export function reconcile(rows, cases) {
  const ids = new Set(cases.map((c) => c.id));
  const missing = Object.keys(rows).filter((id) => rows[id].auto && !ids.has(id));
  const stale = [];
  for (const c of cases) {
    const r = rows[c.id];
    if (!r) stale.push(`${c.id}：清单里已没有这一行`);
    else if (!r.auto) stale.push(`${c.id}：清单不再标“适合自动化”`);
    else for (const p of c.anchors) if (!r.route.includes(p)) stale.push(`${c.id}：清单锚点不含 ${p}`);
  }
  return { missing, stale };
}
