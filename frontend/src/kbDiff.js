// 总成 6.0 第 5 条：差异视图（左旧右新，逐处标差异）。把后端 unified diff 行（review.diff_with_current）配成左右两栏：
// 连续的“-”块与紧随的“+”块逐行配对成“改”，多出的单边成“删”或“增”；“@@”成分隔。changes = 改动处数（连续改动算一处）。
export function sideBySide(lines) {
  const rows = [];
  let del = [];
  let add = [];
  let changes = 0;
  const flush = () => {
    if (!del.length && !add.length) return;
    changes += 1;
    for (let i = 0; i < Math.max(del.length, add.length); i += 1) {
      const o = del[i];
      const n = add[i];
      rows.push({ kind: o !== undefined && n !== undefined ? "chg" : o !== undefined ? "del" : "add", old: o ?? "", new: n ?? "" });
    }
    del = [];
    add = [];
  };
  for (const l of lines || []) {
    if (l.startsWith("---") || l.startsWith("+++")) continue;
    if (l.startsWith("-")) { if (add.length) flush(); del.push(l.slice(1)); continue; }
    if (l.startsWith("+")) { add.push(l.slice(1)); continue; }
    flush();
    if (l.startsWith("@@")) rows.push({ kind: "hunk", old: "", new: "" });
    else rows.push({ kind: "same", old: l.slice(1), new: l.slice(1) });
  }
  flush();
  return { rows, changes };
}
