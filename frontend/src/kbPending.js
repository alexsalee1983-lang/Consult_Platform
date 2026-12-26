// 六期 #1586（总成 v3.5 6.0 第 1 条）：知识中心各页第二层“待你处理（N）”——只给本人，取“我的任务”同一份待办
// （/api/my-tasks?brief=true，与左栏角标共用一次请求），按页挑与本页相关的卡；点开同我的任务（卡上的 link）。
// 无待办写“无事可做 · 下一步：…”。缺口与补齐最多列 5 张、知识运营列例外前 3 张，多了写“还有 N 张”。

// 知识运营的三组（页签之上一行：例外 N · 下发包异常 N · 投毒 N）
export const OPS_GROUPS = [
  { key: "exception", name: "例外", kinds: ["ingest_exception", "source_confirm", "kb_purchase", "kb_archive"] },
  { key: "package", name: "下发包异常", kinds: ["kb_alarm", "kb_pack"] },
  { key: "poison", name: "投毒", kinds: ["poison"] },
];

export const PAGES = {
  gaps: {
    kinds: ["extraction", "ask_now", "interview", "kb_gap", "practice", "benchmark", "golden_nominate",
      "slot_proposal", "slot_change", "link_pool", "ontology_change", "ontology_check"],
    max: 5, label: "我的缺口：补经验、认可、需求定义", next: "看下方缺口流向，或到投料箱补“现在最缺”",
  },
  ops: { kinds: OPS_GROUPS.flatMap((g) => g.kinds), max: 3, label: "例外清单前 3 条", next: "看入库批次的发布结果", groups: OPS_GROUPS },
  health: { kinds: ["rule_calibration", "rule_change", "kb_tradeoff", "kb_overdue"], max: 5, next: "点热力图的格子看缺口与补齐" },
  panorama: { kinds: ["sample", "recheck", "kb_content", "kb_compliance"], max: 5, next: "点领域行看本域缺口" },
  intake: { kinds: ["intake_fields", "deid"], max: 5, next: "拖资料进来，或补“现在最缺”" },
  // issue 2188：产品页放本产品基线的槽位认可、统一域复核；版本与审批放待我审 / 批 / 认可的模板与规则变更
  product: { kinds: ["slot_signoff", "domain_review"], max: 5, next: "看下方页签的范围与选题" },
  ver: { kinds: ["template_approval", "template_layout", "approval", "rule_change"], max: 5, next: "看下方版本记录" },
};

// 待办 → 本页的卡（保持“我的任务”的排序）、总数、多出的张数、分组计数
export function pendingFor(page, tasks) {
  const cfg = PAGES[page];
  if (!cfg) return null;
  const mine = (tasks || []).filter((t) => cfg.kinds.includes(t.kind));
  const shown = mine.slice(0, cfg.max);
  const groups = (cfg.groups || []).map((g) => ({ ...g, count: mine.filter((t) => g.kinds.includes(t.kind)).length }));
  return { total: mine.length, shown, more: mine.length - shown.length, groups, label: cfg.label || "", next: cfg.next };
}
