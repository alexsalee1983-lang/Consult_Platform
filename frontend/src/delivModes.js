import { DELIV_STATUS } from "./api.js";

// 六期 #1888（总成 6.8 第 5 条）：严格保护项目签署前审阅只看摘要卡版本
export const STRICT_REVIEW_NOTE = "严格保护项目：只看摘要卡版本（占位符正文与摘要卡 S-xx），平台没有客户原文";

// 四期 A26 交付件页四个模式：① 起草 ② 评审与修订 ③ 定稿签署 ④ 客户确认。模式由状态推出，不单独存。

// d：交付件；so：签署状态（signoff）；rv：一键修订状态（revise，可缺）
export function modeOf(d, so, rv) {
  const status = so?.status || d?.status;
  if (status === "signed") return 3;
  if (status === "review") return 2;
  if (so?.latest_review || ["queued", "running"].includes(rv?.status)) return 1;
  return 0;
}

// 写签分离提示：起草人、最后修改人和当前用户能否签
export function separationNote(so) {
  if (!so) return "";
  if (so.separation_exempt) return "对内交付件，不要求写签分离";
  const who = [...new Set([...(so.drafters || []), ...(so.last_modifiers || [])])].join("、");
  return who ? `写签分离：${who} 写的章须另一位项目经理复核或签` : "";
}

export function reviseNote(rv) {
  if (!rv) return "";
  if (rv.status === "queued" || rv.status === "running") return "一键修订进行中，改完自动复查";
  if (rv.status === "failed") return `一键修订失败：${rv.error || "请稍后重试"}`;
  if (rv.handoff) return `已自动修 ${rv.max_rounds} 轮，仍有 ${rv.mechanical_open} 处机械问题，转人工处理`;
  if (rv.status === "done") return "一键修订已完成，复查通过的机械问题已清零";
  return "";
}

// 五期 A55 交付件页“一个状态”：只给一个状态标签，不再列模式条和签署流程步骤（docs/交付链人机分工与页面.md 第一节）
export function statusLabel(d, so) {
  const status = so?.status || d?.status;
  if (status === "signed" || status === "review") return DELIV_STATUS[status].label;   // A194：交付件状态唯一定义在 api.js
  return DELIV_STATUS[status === "drafting" || d?.sections?.length ? "drafting" : "not_started"].label;
}

// 五期 A55“现在要你做”：一行一件，做完消失。程序核对没过、该提交、该签署都变成这里的一行；
// 核对通过的不显示，生成方式、评审过程、来源标注一律不上页面。act 是这一行上的按钮动作，由页面接上接口。
// 返回 [{ key, text, hint, act, wait }]；wait = 灰色序号（等别人或提醒性的一行）。
// 五期 A54：recommended = 带推荐项的待确认卡数（可一键全部按推荐处理）；卡片分“影响正文”（拦提交签署）与“提示”（so.notes，只提醒）
export function nowTodos({ d, so, cards = 0, isManager = false, edit = "doc", form = null, ask = 0, recommended = 0 }) {
  const out = [];
  // 五期 A56：只有你知道的缺必填项（已签署不再问）
  const askRow = { key: "ask", text: `补 ${ask} 项只有你知道的`, hint: "在下方“只有你知道的”；项目画像填过的已自动带入" };
  const status = so?.status || d?.status;
  const sections = d?.sections || [];
  if (!sections.length && status !== "review" && status !== "signed" && !so?.merged) {
    const can = edit === "doc" && form?.writable;
    if (ask > 0) out.push(askRow);
    out.push({ key: "draft", wait: !can, text: can ? "按表单成稿、按合同生成，或写大纲" : "等待起草",
      hint: can ? "在左侧目录旁边" : "起草完会通知你；页面上只会出现要你处理的事" });
    return out;
  }
  if (status === "signed") {
    // 六期 #1308：标准深度签署后按比例抽中，知识专家事后审阅
    if (so?.can_sample_review) out.push({ key: "sample", act: "sample", text: "知识专家事后抽检",
      hint: "标准深度签署后被抽中：看一遍正文，没问题点通过；发现问题写说明、选类别，登记进质量事件台账" });
    const kbs = sections.filter((x) => x.knowledge_updates?.length).map((x) => x.seq);
    if (kbs.length) out.push({ key: "kb", text: `引用的知识有变化，复核第 ${kbs.join("、")} 章`, hint: "见下方“签署依据”，可一键生成更正版" });
    return out;
  }
  if (cards > 0) out.push({ key: "cards", text: `处理 ${cards} 张待确认卡`, act: recommended > 0 ? "accept-all" : undefined, n: recommended,
    hint: recommended > 0 ? `在右边；其中 ${recommended} 张有推荐，可全部按推荐处理（正文按默认写法，签署时项目经理会看到处数）` : "在右边" });
  if (ask > 0) out.push(askRow);
  const kbs = sections.filter((x) => x.knowledge_updates?.length).map((x) => x.seq);
  if (kbs.length) out.push({ key: "kb", text: `引用的知识有变化，复核第 ${kbs.join("、")} 章`, hint: "改写该章后这一行自动消失" });
  const bad = sections.filter((x) => x.unresolved?.length).map((x) => x.seq);
  if (bad.length) out.push({ key: "refs", text: `第 ${bad.join("、")} 章有引用核对不上`, hint: "改正或删去该处引用" });
  // 五期 A83 写签分离按章复核：只给相关的项目经理看——等你复核的章、你写过要别人复核的章
  if (isManager) {
    for (const r of so?.reviewable || []) {
      out.push({ key: `sr-${r.seq}`, act: "section-review", seq: r.seq, version: r.version,
        text: `复核第 ${r.seq} 章（${r.author} 写的第 ${r.version} 版）`,
        hint: `${(r.waiting || []).join("、")} 起草或改过这一章，你看过修订痕迹、复核通过后才能签` });
    }
    const mine = so?.sign_conflicts || [];
    if (mine.length && status !== "review") {
      out.push({ key: "sep", wait: true, text: `你起草或改过第 ${mine.join("、")} 章，需另一位项目经理复核后才能签`, hint: so?.sign_block || "" });
    }
  }
  if (status === "review") {
    // 六期 #1133：深度交付签署链 起草 → 项目经理复核 → 知识专家审阅 → 签署
    if (so?.can_expert_review) out.push({ key: "expert", act: "expert", text: "知识专家审阅",
      hint: (so.review_basis === "summary_cards" ? `${STRICT_REVIEW_NOTE}；` : "") + "深度交付：审阅通过后项目经理才能签；驳回回到起草" });
    const dflt = so?.defaulted > 0
      ? `其中 ${so.defaulted} 处按默认写法${so.defaulted_sections?.length ? `（第 ${so.defaulted_sections.join("、")} 章）` : ""}；` : "";
    if (isManager) out.push({ key: "sign", act: "sign", text: "签署", hint: dflt + (so?.sign_block || so?.expert_block || separationNote(so) || "签署后正文只读") });
    else if (so?.expert_block && !so?.can_expert_review) out.push({ key: "sign", wait: true, text: "等知识专家审阅", hint: "深度交付：审阅通过后由项目经理签署" });
    else out.push({ key: "sign", wait: true, text: "等项目经理签署", hint: separationNote(so) || "写签分离：另一位项目经理签" });
    return out;
  }
  if (edit === "doc") out.push({ key: "read", wait: true, text: "审一遍正文", hint: "要改就点“修改本章”；改过的章标“人工定稿”，刷新时跳过" });
  const reasons = so?.gate ? [] : (so?.reasons || []);
  for (const r of reasons) {
    if (cards > 0 && /影响正文的待确认卡/.test(r)) continue;   // A54：已有“处理待确认卡”一行
    // issue 2301（#2263-6）：只读交付件（D3）评审有“重要”项，人改不了正文也不能带着签，只能由项目经理重新生成
    if (/须重新生成/.test(r)) {
      out.push({ key: `gate-${r}`, act: isManager ? "regenerate" : undefined, wait: !isManager, text: r,
        hint: isManager ? "按现有调研资料重新生成，生成后自动重新评审；“重要”清零才能签" : "等项目经理重新生成" });
      continue;
    }
    const act = /阻断问题未处理/.test(r) ? "blocking" : /还没有完成的质量评审|重新评审/.test(r) ? "review" : undefined;
    out.push({ key: `gate-${r}`, act, text: r, hint: act === "blocking" ? "逐条改正，或由项目经理写理由驳回" : "" });
  }
  for (const n of so?.notes || []) out.push({ key: `note-${n}`, wait: true, text: n, hint: "提示卡只提醒，不拦提交签署" });
  // 四期 A26：门禁 0 问题（merged_ready）才合并核对与签署；有问题（如平台规则“重要”项不能驳回）回到逐条核对，即走提交签署（issue 1962 r15：灰按钮死路）
  if (so?.merged && so.merged_ready && isManager) out.push({ key: "merged", act: "merged", text: "核对并签署", hint: separationNote(so) });
  else out.push({ key: "submit", act: "submit", wait: !so?.gate, text: so?.gate ? "提交项目经理签署" : `提交签署（还差 ${reasons.length} 项）`,
    hint: separationNote(so) || "写签分离：另一位项目经理签" });
  return out;
}

// 六期 A150（#965 LD4）：签署、核对并签署、全部按推荐处理是人担责的事，提交前先确认；其余动作返回 null 不弹
export const SIGN_PLEDGE = "我已核对，确认以项目经理身份签署，对签署内容负责。";
export function signConfirm(a, name, n = 0) {
  if (a === "sign" || a === "merged") {
    return { title: `签署「${name}」？`, risk: `阻断问题 0。${SIGN_PLEDGE}`, okText: "签署" };
  }
  // issue 2479（总成附录 C 交付管理行）：补签限签署人，走同一签署弹框（责任声明 + 补签说明）
  if (a === "resign") {
    return { title: `补签「${name}」？`, okText: "补签", reason: "补签说明（上游变更为何不影响本件结论）",
      risk: `原签署版本不动；补签记入签署记录并清除“需更新”。签署不可代理。${SIGN_PLEDGE}` };
  }
  if (a === "accept-all") {
    return { title: `「${name}」的 ${n} 条待确认卡全部按推荐处理？`, risk: "正文按推荐写法写入，签署时项目经理会看到处数。", okText: "全部按推荐处理" };
  }
  return null;
}
