// 六期 A240（总成 v3.5 5.13.4）全屏陪填的纯规则：键位、跳题、进度、本地草稿。程序，不调模型。
export const UNCLEAR = "X";
export const NA = "NA";
export const EXTRA = [[UNCLEAR, "不清楚", "5"], [NA, "不适用", "6"]];

const keyOf = (code, mid) => `cofill:${code}:${mid}`;

function store() {
  try { return globalThis.localStorage || null; } catch { return null; }
}

// 草稿：{ answers: {qid: {value, evidence}}, i, pending }；断网时留本机，联网提交成功后清除
export function loadDraft(code, mid) {
  try { return JSON.parse(store()?.getItem(keyOf(code, mid)) || "null") || null; } catch { return null; }
}
export function saveDraft(code, mid, draft) {
  try { store()?.setItem(keyOf(code, mid), JSON.stringify(draft)); } catch { /* 本机存不下就只留在内存 */ }
}
export function clearDraft(code, mid) {
  try { store()?.removeItem(keyOf(code, mid)); } catch { /* 同上 */ }
}

// 键盘：1～4 选项，5 不清楚，6 不适用（总成 5.13.4 / 附录键位表）；其他键返回空
export function valueForKey(q, key) {
  if (/^[1-4]$/.test(key)) return q.options[+key - 1]?.key || "";
  if (key === "5") return UNCLEAR;
  if (key === "6") return NA;
  return "";
}

// 按已答选项的跳题条件得出被跳过的题号
export function skipped(questions, answers) {
  const out = new Set();
  for (const q of questions) {
    const v = answers[q.qid]?.value;
    for (const s of (v && q.skip?.[v]) || []) out.add(s);
  }
  return out;
}

// 从 i 往后（step=1）或往前（step=-1）找下一道不被跳过的题；没有返回 -1
export function step(questions, answers, i, dir = 1) {
  const sk = skipped(questions, answers);
  for (let k = i + dir; k >= 0 && k < questions.length; k += dir) if (!sk.has(questions[k].qid)) return k;
  return -1;
}

export function progress(questions, answers) {
  const sk = skipped(questions, answers);
  const live = questions.filter((q) => !sk.has(q.qid));
  return { done: live.filter((q) => answers[q.qid]?.value).length, total: live.length };
}

// 服务端已答 + 本机草稿合并成作答表（草稿优先）
export function initial(questions, draft) {
  const a = {};
  for (const q of questions) if (q.answered) a[q.qid] = { value: q.answered, evidence: false, saved: true };
  return { ...a, ...(draft?.answers || {}) };
}

export function firstOpen(questions, answers) {
  const sk = skipped(questions, answers);
  const k = questions.findIndex((q) => !sk.has(q.qid) && !answers[q.qid]?.value);
  return k < 0 ? 0 : k;
}

// 提交体：只交本次新答或改过的题；被跳过的不交
export function payload(questions, answers) {
  const sk = skipped(questions, answers);
  return questions.filter((q) => !sk.has(q.qid) && answers[q.qid]?.value && !answers[q.qid].saved)
    .map((q) => ({ qid: q.qid, value: answers[q.qid].value, evidence: !!answers[q.qid].evidence }));
}

export function label(q, v) {
  if (v === UNCLEAR) return "不清楚";
  if (v === NA) return "不适用";
  return q.options.find((o) => o.key === v)?.label || "";
}
