// issue 1528（A229，总成 v3.2 5.4、工序 v2 4.3 与第八节 Workbench / ReviewPane / Pager）：工作台外壳的纯逻辑。
// 组件在 components/Workbench.jsx；这里只放可单测的规则：定稿链、重开四种、超 20 条分页与逐条过、只看待我处理。

export const PAGE_SIZE = 20;

// 编辑区四形态（工序 v2 4.3）
export const FORMS = { doc: "文档", slides: "幻灯", table: "表格", calendar: "日历" };

// 重开四种（58 稿沿用；v7 “重开 ·” 弹框）
export const REOPEN = {
  always: { name: "一直可改", use: "台账、日程、记录类，随时改，留修订" },
  correction: { name: "单条更正", use: "只改一处，不动版本号，留更正记录" },
  version: { name: "版本重开", use: "版本 +1，重走评审签署链；已外发的要重新外发" },
  never: { name: "不可重开", use: "已签回件、处置确认书；只能走变更登记册" },
};

// 某份文件允许的重开方式：范围基线只能经变更重开（总成 5.4）；不可重开的同样只能走变更登记册
export function reopenChoices(mode, { baseline = false } = {}) {
  if (baseline || mode === "never") return [];
  if (mode === "always") return ["always"];
  if (mode === "correction") return ["correction"];
  return ["correction", "version"];
}

// 定稿链（总成 5.4）：顾问起草 → 项目经理复核 → [深度交付：知识专家审阅] → 签署人签署。
// 签署人从团队表取（signer 标记）；标准深度没指定时项目经理兼任；深度交付必须另指定，缺了返回 missing。
export function signChain(members = [], { depth = "standard", drafter = "" } = {}) {
  const name = (m) => m?.display_name || m?.username || "";
  const pm = members.find((m) => m.project_role === "manager");
  const signer = members.find((m) => m.signer) || (depth === "standard" ? pm : null);
  const steps = [
    { role: "起草", who: drafter || "顾问" },
    { role: "复核", who: name(pm) || "（未指定项目经理）", missing: !pm },
  ];
  if (depth === "deep") steps.push({ role: "知识专家审阅", who: "知识专家" });
  steps.push({ role: "签署", who: name(signer) || "（团队表未指定签署人）", missing: !signer, concurrent: !!signer && signer === pm });
  return { steps, ok: steps.every((s) => !s.missing) };
}

// 只看待我处理：待我处理、需更新的条目留下，标题行随所属条目保留
export function mineOnly(items = []) {
  const out = [];
  let head = null;
  for (const it of items) {
    if (it.kind === "h") { head = it; continue; }
    if (it.mine || it.stale) {
      if (head) { out.push(head); head = null; }
      out.push(it);
    }
  }
  return out;
}

// 超 20 条分页；返回当前页与“第几项 / 共几项”
export function paginate(items = [], page = 0, size = PAGE_SIZE) {
  const pages = Math.max(1, Math.ceil(items.length / size));
  const p = Math.min(Math.max(0, page), pages - 1);
  return { rows: items.slice(p * size, p * size + size), page: p, pages, total: items.length, paged: items.length > size };
}

// 页签角标：待处理数、需更新
export function tabMarks(tab) {
  const items = tab?.items || [];
  return {
    pend: tab?.pend ?? items.filter((i) => i.mine).length,
    stale: items.some((i) => i.stale),
  };
}

// issue 1606（A249；总成 v3.5 2.10 动作表“定稿”、2.11 第 7 条；v10 “定稿 · 按审阅级分级”弹框）：定稿按审阅分级。
// 签 → 进定稿链；审 → 项目经理审核，全部通过即定稿；看 → 已阅即定稿；免 → 程序产出，无定稿按钮。
export const TIERS = {
  sign: { name: "签", chip: "v", rule: "签：进定稿链（顾问起草 → 项目经理复核 → 签署人签署），签前锁定版本；页脚资质边界声明锁定" },
  review: { name: "审", chip: "a", rule: "审：项目经理逐处通过或退回，全部通过即定稿；与产品基线一致的段可批量通过" },
  glance: { name: "看", chip: "", rule: "看：已阅即定稿，不需签字；相关人进展汇总出“新产出”" },
  exempt: { name: "免", chip: "", rule: "免：程序产出，直接留痕，无定稿按钮" },
};

// issue 2477：定稿前置“草稿通过自检”（总成附录 C）；没给自检结果（取不到审阅级）返回空串不拦，后端定稿仍按级把关
export function selfCheckWhy(sc) {
  if (!sc || sc.passed) return "";
  return `草稿未通过自检：${(sc.missing || []).join("；") || "原因未给出"}`;
}

// 定稿弹框能否确认：签级要定稿链齐、输入项目代号二次确认；审级要无未通过段；看级要勾“已阅”；免级不出弹框
export function finalCheck(level, { chain = { ok: true }, pending = 0, code = "", typed = "", seen = false } = {}) {
  if (level === "exempt") return { ok: false, why: "免级材料程序产出，无定稿按钮" };
  if (level === "review") return pending > 0 ? { ok: false, why: `还有 ${pending} 段没审核通过：先在审阅栏批量通过与基线一致的段，差异段逐条通过` } : { ok: true, why: "" };
  if (level === "glance") return seen ? { ok: true, why: "" } : { ok: false, why: "勾选“已阅”后定稿" };
  if (!chain.ok) return { ok: false, why: "团队表缺少复核人或签署人，先到团队表指定" };
  if (code && typed.trim() !== code) return { ok: false, why: `输入项目代号 ${code} 确认进定稿链` };
  return { ok: true, why: "" };
}
