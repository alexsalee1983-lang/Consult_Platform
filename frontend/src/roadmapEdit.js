// 六期 A245：路线图表格编辑的本地草稿规则（与后端 app/project/roadmap_table.py 同口径）。
// 季度 = 月份按 3 个月折算，共 12 个季度；阶段与起始季度一致：短期 1～2、中期 3～6、长期 7～12。
export const QUARTERS = 12;
export const PHASES = [["短期", 1, 2], ["中期", 3, 6], ["长期", 7, 12]];

export function phaseOf(q) {
  return (PHASES.find(([, lo, hi]) => lo <= q && q <= hi) || PHASES[2])[0];
}

// 改一行：改起始季度时阶段随之归段；改阶段时起始季度移到该阶段第一个季度（已在段内则不动）。
export function applyEdit(row, field, value) {
  const r = { ...row };
  if (field === "start_q") {
    r.start_q = value;
    r.phase = phaseOf(value);
  } else if (field === "phase") {
    const [, lo, hi] = PHASES.find(([n]) => n === value);
    r.phase = value;
    if (r.start_q < lo || r.start_q > hi) r.start_q = lo;
  } else {
    r[field] = value;
  }
  r.end_q = r.start_q + r.quarters - 1;
  return r;
}

// 勾选行整体平移 delta 个季度；越界的行不动，返回不动的编号。
export function shiftRows(rows, ids, delta) {
  const stuck = [];
  const out = rows.map((r) => {
    if (!ids.includes(r.id)) return r;
    const q = r.start_q + delta;
    if (q < 1 || q > QUARTERS) { stuck.push(r.id); return r; }
    return applyEdit(r, "start_q", q);
  });
  return { rows: out, stuck };
}

// 每行的冲突（标红）：依赖不存在、依赖开始得更晚、超出第 12 季度、阶段与起始季度不一致。
export function conflicts(rows) {
  const by = Object.fromEntries(rows.map((r) => [r.id, r]));
  const out = {};
  for (const r of rows) {
    const bad = [];
    for (const d of r.depends) {
      if (!by[d]) bad.push(`依赖的 ${d} 不存在`);
      else if (by[d].start_q > r.start_q) bad.push(`依赖的 ${d} 第 ${by[d].start_q} 季度才开始，晚于本项`);
    }
    if (r.start_q + r.quarters - 1 > QUARTERS) bad.push(`结束超出第 ${QUARTERS} 季度`);
    const [, lo, hi] = PHASES.find(([n]) => n === r.phase) || [r.phase, 1, QUARTERS];
    if (r.start_q < lo || r.start_q > hi) bad.push(`标为${r.phase}，起始季度应在第 ${lo}～${hi} 季度`);
    if (bad.length) out[r.id] = bad;
  }
  return out;
}

const FIELDS = ["phase", "start_q", "quarters", "depends", "owner", "gaps", "tradeoff", "priority"];

// 草稿与原表的差异 → 保存接口的 edits（只带改过的字段）。
export function diffEdits(orig, rows) {
  const by = Object.fromEntries(orig.map((r) => [r.id, r]));
  const edits = [];
  for (const r of rows) {
    const o = by[r.id];
    if (!o) continue;
    const e = {};
    for (const f of FIELDS) if (JSON.stringify(o[f]) !== JSON.stringify(r[f])) e[f] = r[f];
    if (Object.keys(e).length) edits.push({ id: r.id, ...e });
  }
  return edits;
}
