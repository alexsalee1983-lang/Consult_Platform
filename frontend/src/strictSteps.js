// 六期 A220（issue 1516）：严格保护五步进度，口径按总成 5.11（负责人 12-17 拍板）：
// ① 现场用离线工具记录（对照表只留现场加密文件）② 客户书面同意、对接人逐份审签摘要卡 ③ 上传去标识摘要卡（先过机密级检测）
// ④ Agent 按摘要卡用占位符写稿（审阅、关口、签署照常）⑤ 导出后回现场换回真名（真名版不回平台）。
// 只用平台已有数据推算：项目详情（交付件状态、保留期）、客户同意记录、摘要卡清单；平台看不到现场的对照表和真名版。
// 状态：done 已完成 / mine 当前该做 / wait 等前一步。前一步没完成，后面一律 wait（未审签的卡进不了后续步骤）。
export const STEP_STATE = {
  done: { label: "已完成", cls: "c-g" },
  mine: { label: "当前", cls: "c-a" },
  wait: { label: "等前一步", cls: "c-n" },
};

const live = (cards) => (cards || []).filter((c) => !c.withdrawn);
const signedCard = (c) => Boolean(c.client_reviewed_on && c.client_sign_ref);

export function strictSteps(project, consents, cards) {
  const consent = (consents || []).find((c) => !c.revoked) || null;
  const up = live(cards);
  const signed = up.filter(signedCard);
  const docs = (project?.deliverables || []).filter((d) => !d.dropped);
  const started = docs.filter((d) => d.status && d.status !== "not_started");
  const signedDocs = docs.filter((d) => d.status === "signed");
  const sheets = new Set(signed.map((c) => c.client_sign_ref)).size;
  const raw = [
    { key: "record", name: "① 现场记录", done: up.length > 0,
      note: "现场用离线工具记录；对照表只留现场加密文件" },
    { key: "consent", name: "② 客户同意与逐份审签", done: Boolean(consent) && up.length > 0 && signed.length === up.length,
      note: consent ? `书面同意 ${consent.signed_on} · 审签单 ${sheets} 份` : "还没有登记客户书面同意" },
    { key: "upload", name: "③ 上传摘要卡", done: signed.length > 0 && Boolean(consent),
      note: `已上传 ${signed.length} 张 · 上传先过机密级检测` },
    { key: "draft", name: "④ 占位符写稿", done: docs.length > 0 && signedDocs.length === docs.length,
      note: docs.length ? `已签署 ${signedDocs.length}/${docs.length} 份 · 审阅、关口、签署照常` : "审阅、关口、签署照常" },
    { key: "restore", name: "⑤ 现场换回真名", done: false,
      note: "导出占位符版回现场换回；真名版不回平台" },
  ];
  let blocked = false;
  return raw.map((s, i) => {
    let state;
    if (blocked) state = "wait";
    else if (s.done) state = "done";
    else { state = "mine"; blocked = true; }
    // ④ 写稿已开始但未全签：仍算当前；⑤ 平台看不到现场换回，到这一步一直是“当前”
    if (i === 3 && state === "mine" && !started.length) s = { ...s, note: `还没有交付件开始起草 · ${s.note}` };
    return { ...s, state };
  });
}

// 保留期提示：结项（客户验收）后按项目保留期删除，严格保护与标准保护相同（总成 5.11 不回流表）
export function retentionNote(project) {
  const m = project?.retention_months || 6;
  if (project?.deletion_due_on) return `资料保留至 ${project.deletion_due_on}（结项后 ${m} 个月删除，与标准保护相同）`;
  return `结项后 ${m} 个月删除，与标准保护相同`;
}

// 不回流（总成 5.11）：严格保护项目结项后不进知识库
export const NO_BACKFLOW = [
  ["结项经验萃取", "不做"],
  ["黄金样例", "不进"],
  ["模板与产品基线候选", "不产生"],
  ["被其他项目内容预填", "不被预填"],
  ["方法层例外回流", "暂不开"],
];
