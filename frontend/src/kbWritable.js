// 六期 A90、A91：交付件章节与项目页的知识可写标识（后端 app/project/kb_writable.py，B70 对账三态）。
// 章节：可写不标；把握不大 = 琥珀提示；⛔不能写 = 猩红，质量门禁要求项目经理写理由驳回；需求未定义（灰）不标。

export const SECTION_CHIP = { weak: ["c-a", "知识把握不大"], blocked: ["c-r", "知识⛔不能写"] };

export function sectionMark(view, seq) {
  const s = view?.sections?.find((x) => x.seq === seq);
  if (!s) return null;
  const chip = SECTION_CHIP[s.status];
  const slots = (s.slots || []).map((x) => `${x.slot}（${x.layer} · ${(x.reasons || []).join("、") || x.state}）`);
  return {
    chip,
    title: chip ? (s.status === "blocked" ? "必填或依据槽位缺，质量评审会出阻断，补齐知识或由项目经理写理由驳回" : "有槽位只达勉强，评审只提示不阻断") + (slots.length ? `：${slots.join("；")}` : "") : "",
    weakRefs: s.weak_refs || [],
  };
}

// 项目页一行：知识与客户资料分开显示；产品还没定义新格式槽位时只说需求未定义
export function kbLineText(line) {
  if (!line) return "";
  const kb = line.defined ? `知识：${line.knowledge_blocked} 章不能写` : "知识：需求未定义";
  return `${kb} · 客户资料：${line.client_missing} 项未到`;
}

export function kbLineLink(line) {
  const q = new URLSearchParams({ product: line.product });
  if (line.industry) q.set("industry", line.industry);
  return `/kb/health?${q}`;
}
