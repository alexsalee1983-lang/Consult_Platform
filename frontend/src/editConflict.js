// 六期 A199（#1443）：并发编辑冲突（后端 409 detail.conflict）后的合并提示
export const isConflict = (e) => e?.status === 409 && Boolean(e?.detail?.conflict);

// 他人改过、且与我手上的值不同的字段：labels 为 { key: 中文名 }
export function conflictFields(mine, latest, labels) {
  return Object.keys(labels).filter((k) => (latest?.[k] ?? "") !== (mine?.[k] ?? "")).map((k) => labels[k]);
}

export function conflictHint(fields) {
  return fields.length
    ? `他人已改过：${fields.join("、")}。你的修改仍在表单里，请对照最新稿合并后，点“以最新稿为基础保存”。`
    : "他人保存的内容与你的一致，可直接以最新稿为基础保存。";
}
