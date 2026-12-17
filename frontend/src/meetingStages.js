// 六期 A228（issue 1527）：会议页一页三段（会前 / 会上 / 会后）的纯函数。
// 依据：总成 v3.2 5.6、工序 v2 4.4 与八节 MeetingRecorder / ReflowPreview、v7 p59-*-mtg 与 p59-monthly。
// 去向由程序规则给出（Agent 只给建议，A222 接口返回的 dest 优先），每条都可改，一次提交。

import { bjDay } from "./localDate.js";

export const TAGS = ["客户意见", "决定", "行动项", "风险", "敏感措辞"];
export const DEST = ["项目全景", "回收台账", "我的任务", "变更登记册", "项目口径", "离线确认表", "只记入纪要"];
export const DISP = ["确认", "改为", "待定", "记为变更"];

const BY_TAG = { 客户意见: "项目口径", 敏感措辞: "项目口径", 决定: "项目全景", 行动项: "我的任务", 风险: "项目全景" };
const BY_DISP = { 确认: "项目全景", 改为: "项目全景", 待定: "离线确认表", 记为变更: "变更登记册" };
const RESULT = { confirm: "确认", accept: "确认", change: "改为", reword: "改为", pending: "待定", evidence: "待定",
  change_order: "记为变更" };

export const tagsOf = (it) => (Array.isArray(it.tags) ? it.tags : it.tag ? [it.tag] : []);
// 会上处置：记为变更优先（与 A～G 正交，A222 的 as_change），其余按点选结果
export const dispOf = (it) => (it.as_change ? "记为变更" : RESULT[it.result] || "");

export function destOf(row) {
  if (row.dest) return row.dest;
  if (row.disp === "记为变更") return BY_DISP[row.disp];
  return BY_TAG[row.tags?.[0]] || BY_DISP[row.disp] || "只记入纪要";
}

// 会上记的条目 → 回流行：点过处置或打了标签的议题 + 带标签的速记；追加更正（Z）不进回流；
// 去向：记为变更 → 变更登记册，其次按标签，再按处置（v7 destOf）
export function reflowRows(items = []) {
  return items.filter((i) => i.category !== "Z" && (dispOf(i) || tagsOf(i).length))
    .map((i) => {
      const note = i.category === "W";
      const row = { id: i.id, text: note ? i.value : i.label, value: !note && i.result !== "confirm" ? i.value : "",
        category: note ? "" : i.category, category_name: note ? "" : i.category_name,
        disp: note ? "" : dispOf(i), tags: tagsOf(i) };
      return { ...row, dest: i.dest || destOf(row) };
    });
}

export function countDest(rows = []) {
  const n = {};
  rows.forEach((r) => { n[r.dest] = (n[r.dest] || 0) + 1; });
  return n;
}

// 今天按北京日期（localDate.js），会期是纯日期原样
const day = (d) => (d instanceof Date ? bjDay(d) : String(d || "").slice(0, 10));
// 按会议时间自动切段：没开会、会期未到 → 会前；会期当天且未确认 → 会上；已确认或会期已过 → 会后。
// 月度例会（轻量）只有会前议题与会后回流。
export function phaseOf({ m, date, now = new Date(), light = false }) {
  const today = day(now);
  const when = day(date);
  let p;
  if (!m) p = "pre";
  else if (m.status && m.status !== "open") p = "post";
  else if (when && today < when) p = "pre";
  else if (when && today > when) p = "post";
  else p = "live";
  return light && p === "live" ? "pre" : p;
}

export const stagesOf = (light) => (light
  ? [["pre", "会前议题"], ["post", "会后回流"]]
  : [["pre", "会前"], ["live", "会上 · 记录台"], ["post", "会后 · 回流预览"]]);

// 会议计划（client-meetings）的会名与会议页标题对齐：“中期汇报”↔“中期汇报会”
export function planDate(plans = [], title = "") {
  const hit = plans.find((x) => x.name && title.startsWith(x.name.replace(/会$/, "")));
  return hit?.date || null;
}

const shown = (i) => (i.value && i.result !== "confirm" ? i.value : i.suggested) || "";
// 二次汇报修订对照：只列改过的地方（按条目键对齐）
export function revision(prev = [], cur = []) {
  const old = new Map(prev.filter((i) => i.category !== "W" && i.category !== "Z").map((i) => [i.key, i]));
  const out = [];
  cur.filter((i) => i.category !== "W" && i.category !== "Z").forEach((i) => {
    const o = old.get(i.key);
    if (!o) out.push({ key: i.key, label: i.label, before: "（第 1 次没有）", after: shown(i) });
    else if (shown(o) !== shown(i)) out.push({ key: i.key, label: i.label, before: shown(o), after: shown(i) });
  });
  return out;
}

export function noticeText({ code, title, when, agenda = [], pre = [] }) {
  return [`【${code} · ${title} · 会议通知】`, `时间地点：${when || "待定"}`,
    `议程：${agenda.join("、") || "待定"}`, pre.length ? `预读件：${pre.join("、")}，请提前阅读。` : ""].filter(Boolean).join("\n");
}
