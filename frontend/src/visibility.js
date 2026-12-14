// 六期 A170（#987）：54-v4 可见性唯一一张表（docs/平台整体设计总成.md 2.2、第三节页面清单）。
// 左栏、路由守卫、页面里的“只读/隐藏”都查这里；后端接口权限另按 app/core/permissions.py 与各路由，
// 这张表只决定界面上出不出现入口，不放宽后端。不引 auth.jsx，便于单测直接跑。
const BUSINESS = ["consultant", "project_lead", "knowledge_expert", "knowledge_admin"];
const has = (user, role) => (user?.roles || []).includes(role);

// 页面键 → 谁能看到；返回 false 或访问方式："edit" 可改 / "read" 只读 / "mine" 只看与我相关 / "exceptions" 只有例外卡
const RULES = {
  tasks: (u, r) => (r.business ? "edit" : r.sysAdmin ? "exceptions" : false),           // 审计员无我的任务（无权限页）
  projects: (u, r) => (r.lead || r.consultant ? "edit" : false),
  portfolio: (u, r) => (r.lead ? "edit" : false),
  teamLoad: (u, r) => (r.lead ? "read" : false),                                        // 顾问、知识专家隐藏（54 拍板 12-07）
  deletions: (u, r) => (r.lead ? "edit" : r.auditor ? "read" : false),                  // 审计员只读
  panorama: (u, r) => (r.business ? "read" : false),                                    // 系统管理员、审计员不可见
  health: (u, r) => (r.business ? "read" : false),
  gaps: (u, r) => (r.lead || r.kbAdmin ? "edit" : r.expert ? "mine" : false),           // 专家默认“与我相关”
  linkPool: (u, r) => (r.kbAdmin ? "edit" : r.expert ? "mine" : false),                 // 待挂载池：专家只本专业
  intake: (u, r) => (r.business ? "edit" : false),
  rules: (u, r) => (r.lead ? "approve" : r.kbAdmin ? "propose" : r.pm ? "read" : false),  // 项目经理只读
  indicators: (u, r) => (r.lead ? "read" : false),
  quality: (u, r) => (r.lead ? "edit" : false),
  kbOps: (u, r) => (r.kbAdmin ? "edit" : false),                                       // 左栏“知识运营”入口
  // 六期 A189：知识运营各页签与知识卡片页也进这张表，路由守卫（auth.jsx RequirePage）与页签都查它
  kbSources: (u, r) => (r.kbAdmin || r.expert ? "edit" : false),
  kbBatches: (u, r) => (r.kbAdmin ? "edit" : false),
  kbPoison: (u, r) => (r.kbAdmin || r.lead ? "edit" : r.expert ? "report" : false),     // 专家只报告疑似投毒；顾问不可见
  kbMetrics: (u, r) => (r.kbAdmin ? "read" : false),
  kbReview: (u, r) => (r.kbAdmin || r.expert ? "edit" : false),                         // 单版本审阅、专家认可、槽位认可
  platform: (u, r) => (r.sysAdmin ? "edit" : false),
  audit: (u, r) => (r.auditor ? "read" : false),
};
export const PAGE_KEYS = Object.keys(RULES);

function flags(user) {
  return {
    business: (user?.roles || []).some((x) => BUSINESS.includes(x)),
    consultant: has(user, "consultant"), lead: has(user, "project_lead"),
    expert: has(user, "knowledge_expert"), kbAdmin: has(user, "knowledge_admin"),
    sysAdmin: has(user, "sys_admin"), auditor: has(user, "security_auditor"),
    pm: Boolean(user?.managesProjects),
  };
}

// 访问方式；看不到返回 false
export function access(user, key) {
  const rule = RULES[key];
  return rule ? rule(user, flags(user)) : false;
}

export function canSee(user, key) {
  return access(user, key) !== false;
}

// 本角色能看到的页面键（v4 自检：逐角色可见页清单）
export function visiblePages(user) {
  return PAGE_KEYS.filter((k) => canSee(user, k));
}
