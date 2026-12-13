// 我的任务的分组与筛选（四期试用反馈：工作台并入我的任务）。纯函数，界面和侧栏角标共用一套口径
// 五期 A84（负责人 12-04）：第一层按急缓（今天必须 / 本周 / 可以等），第二层按事情类型（四类）；
// 每张卡带“项目 / 知识”标签可一键筛选；层内顺序沿用后端排序值（紧迫度 ÷ 预估工时），这里不重排。
export const LAYERS = [["today", "今天必须", "var(--crim)"], ["week", "本周", "var(--amber)"], ["wait", "可以等", "var(--tx3)"]];
export const GROUPS = [["sign", "签署与确认"], ["approve", "审批认可"], ["exception", "例外与处置"], ["material", "补资料"]];
export const DOMAINS = [["", "全部"], ["project", "项目"], ["knowledge", "知识"]];

// 本人可处理数 = 侧栏角标
export function actionableCount(tasks) {
  return (tasks || []).filter((t) => !t.blocked).length;
}

// 六期 C3 通知：默认只推“今天必须”（含超时升级）的卡，其余进每日汇总；选“每张卡都推送”时全推
export function notifySplit(tasks, prefs) {
  const open = (tasks || []).filter((t) => !t.blocked);
  const all = prefs?.notify_mode === "all";
  const push = all ? open : open.filter((t) => t.layer === "today");
  return { push: push.length, digest: prefs?.notify_digest === false ? 0 : open.length - push.length };
}

// 点选一项只看该项，再点同一项取消
export function toggleFilter(current, key) {
  return current === key ? "" : key;
}

// 按“项目 / 知识”和事情类型筛选；别人的卡隐藏，不灰显（后端已不返回，这里再兜一层）
export function filterTasks(tasks, domain = "", group = "") {
  return (tasks || []).filter((t) => !t.blocked && (!domain || t.domain === domain) && (!group || t.group === group));
}

// 计数：domain 筛选下各事情类型的件数（类型条用），或各 domain 的件数（标签条用）
export function countBy(tasks, key) {
  const out = {};
  for (const t of filterTasks(tasks)) out[t[key]] = (out[t[key]] || 0) + 1;
  return out;
}

// 分层分类：[{key, name, color, minutes, count, groups: [{key, name, rows}]}]；空的类型不列，空的层保留（显示“这一层没有待办”）
export function layerSections(rows) {
  return LAYERS.map(([key, name, color]) => {
    const xs = rows.filter((t) => (t.layer || "week") === key);
    return {
      key, name, color, count: xs.length, minutes: xs.reduce((a, t) => a + (t.minutes || 0), 0),
      groups: GROUPS.map(([g, gname]) => ({ key: g, name: gname, rows: xs.filter((t) => t.group === g) })).filter((g) => g.rows.length),
    };
  });
}

// 六期 #919（#910 A8）：从任务卡进交付件时带上标记，交付件页据此加“我的任务 / 签署与确认”面包屑，签完回我的任务
// #1236：交付件链接改为工序页 ?d=（后端出 docs?d=Dx，前端转到所属工序页），从任务卡进来同样带 from=tasks；旧 /deliverables/Dx 照旧
export const fromTasks = (link) => (/\/deliverables\/[^/?#]+$/.test(link || "") ? `${link}?from=tasks`
  : /[?&]d=[^&#]+$/.test(link || "") ? `${link}&from=tasks` : link);

// 六期 F2（走查 14 条）：任务卡深链与回到我的任务。卡键 = 类别:引用号（拆份卡另带 #份号）
export const taskKey = (t) => `${t.kind}:${t.ref_id}${t.part ? `#${t.part}` : ""}`;

// 驾驶舱“本项目待办 N · 逾期 M →”与“我的任务?project=”同一口径（拍板 10、P09/P10）
export function byProject(tasks, code) {
  return filterTasks(tasks).filter((t) => !code || t.project_code === code);
}
export function projectTally(tasks, code) {
  const xs = byProject(tasks, code);
  return { n: xs.length, overdue: xs.filter((t) => t.overdue).length };
}

// ?focus=类别:引用号 定位到哪张卡（拆份卡取第一份）
export function findFocus(tasks, focus) {
  if (!focus) return null;
  return filterTasks(tasks).find((t) => taskKey(t) === focus || `${t.kind}:${t.ref_id}` === focus) || null;
}

// 从“去处理”出去时记下是哪张卡；办完（这张卡从清单里消失）自动回我的任务。只存在本标签页的会话存储里，不含正文
const BACK = "cp.taskBack";
export function startTask(t, store = globalThis.sessionStorage) {
  try { store?.setItem(BACK, JSON.stringify({ key: taskKey(t), kind: t.kind, ref_id: t.ref_id })); } catch { /* 存不了就不回 */ }
}
export function taskBack(store = globalThis.sessionStorage) {
  try { return JSON.parse(store?.getItem(BACK) || "null"); } catch { return null; }
}
export function clearTaskBack(store = globalThis.sessionStorage) {
  try { store?.removeItem(BACK); } catch { /* 忽略 */ }
}
export const stillOpen = (tasks, back) => (tasks || []).some((t) => t.kind === back.kind && t.ref_id === back.ref_id);

// F2（LD16）：选定后的落实入口（借调与改计划在组合看板，放弃该章到项目里标注）
export const TRADE_GO = { add: "去组合看板借调专家", delay: "去组合看板改项目计划", drop: "去我的项目标注该章" };
export function tradeFollowup(choice) {
  return choice === "drop" ? "/projects" : "/projects?tab=overview";
}

// 六期 A180（55-v3 首页 C 页签）：首页一行问候 + 今天 / 本周 / 可以等计数 + 本周完成环 + 右侧窄栏（下次会议、按项目的待我确认）
export function greeting(hour) {
  return hour < 5 ? "夜深了" : hour < 12 ? "早上好" : hour < 18 ? "下午好" : "晚上好";
}
const WD = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
export const dayLabel = (d) => `${d.getMonth() + 1} 月 ${d.getDate()} 日 ${WD[d.getDay()]}`;
const pad = (n) => String(n).padStart(2, "0");
export const isoDay = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
// 本周一的日期作周键
export function weekKey(d) {
  const m = new Date(d.getFullYear(), d.getMonth(), d.getDate() - ((d.getDay() + 6) % 7));
  return isoDay(m);
}

export function layerCount(tasks) {
  const out = { today: 0, week: 0, wait: 0 };
  for (const t of filterTasks(tasks)) out[t.layer || "week"] = (out[t.layer || "week"] || 0) + 1;
  return out;
}

// 本周完成环：现有接口不给“本人本周已办完”计数（不加后端），前端按周记下本周在本页出现过的卡键，
// 现已不在清单里的算办完。只存卡键（类别:引用号），不存标题正文；换周清零。
export function weekTally(prev, tasks, key) {
  const now = filterTasks(tasks).map((t) => `${t.kind}:${t.ref_id}`);
  const seen = prev?.week === key ? [...prev.seen] : [];
  for (const k of now) if (!seen.includes(k)) seen.push(k);
  const kept = seen.slice(-500);
  const open = new Set(now);
  return { week: key, seen: kept, done: kept.filter((k) => !open.has(k)).length, total: kept.length };
}
const TALLY = "cp.weekTally";
export function loadTally(store = globalThis.localStorage) {
  try { return JSON.parse(store?.getItem(TALLY) || "null"); } catch { return null; }
}
export function saveTally(t, store = globalThis.localStorage) {
  try { store?.setItem(TALLY, JSON.stringify({ week: t.week, seen: t.seen })); } catch { /* 存不了就只显示本次 */ }
}

// 按项目的待我确认：签署与确认类、带项目代号的卡，按项目归并；标题去重，最多列 3 个
export function confirmByProject(tasks) {
  const by = new Map();
  for (const t of filterTasks(tasks, "project", "sign")) {
    if (!t.project_code) continue;
    const g = by.get(t.project_code) || { code: t.project_code, n: 0, titles: [] };
    g.n += 1;
    if (!g.titles.includes(t.title) && g.titles.length < 3) g.titles.push(t.title);
    by.set(t.project_code, g);
  }
  return [...by.values()].sort((a, b) => b.n - a.n || a.code.localeCompare(b.code));
}

// 下次会议：今天及以后的会，按日期；今天的标“临近”
export function nextMeetings(items, today) {
  return (items || []).filter((m) => m.date >= today).sort((a, b) => a.date.localeCompare(b.date))
    .map((m) => ({ ...m, soon: m.date === today }));
}
