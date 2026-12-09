// 我的任务的分组与筛选（四期试用反馈：工作台并入我的任务）。纯函数，界面和侧栏角标共用一套口径
// 五期 A84（负责人 12-04）：第一层按急缓（今天必须 / 本周 / 可以等），第二层按事情类型（四类）；
// 每张卡带“项目 / 知识”标签可一键筛选；层内顺序沿用后端排序值（紧迫度 ÷ 预估工时），这里不重排。
export const LAYERS = [["today", "今天必须", "var(--crim)"], ["week", "本周", "var(--amber)"], ["wait", "可以等", "var(--tx3)"]];
export const GROUPS = [["sign", "签署与确认"], ["approve", "审批与认可"], ["exception", "例外与处置"], ["material", "补资料"]];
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
export const fromTasks = (link) => (/\/deliverables\/[^/?#]+$/.test(link || "") ? `${link}?from=tasks` : link);
