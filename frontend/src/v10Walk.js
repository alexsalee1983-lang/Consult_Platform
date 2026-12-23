// 演示 v10 页 → 前端落点：walk60v10.test.jsx（可达断言）与 e2e/v10-diff.spec.js（逐页对照）共用。
// 演示页 id → 前端落点（/project/C/ 下为项目内页；查询参数是页签）
export const P = "/project/C";
export const WALK = {
  "p59-overview": `${P}/p0-facts`, "p59-sources": `${P}/p0-facts?view=sources`,
  "p59-kickoff-pack": `${P}/n1-mat`, "p59-kickoff-mtg": `${P}/n1-meet`,
  "p59-survey-prep": `${P}/n2-prep`, "p59-onsite": `${P}/n2-run`,
  "p59-mid-pack": `${P}/n3-report`, "p59-import": `${P}/n3-report?tab=import`, "p59-mid-mtg": `${P}/n3-meet`,
  "p59-plan-pack": `${P}/n4-plan`, "p59-plan-mtg": `${P}/n4-meet`,
  "p59-close-pack": `${P}/n5-slides`, "p59-close-mtg": `${P}/n5-meet`, "p59-wrapup": `${P}/n5-close`,
  "p59-monthly": `${P}/mm`,
  "p59-team": `${P}/settings?tab=team`, "settings-custom": `${P}/settings?tab=custom`, "settings-format": `${P}/settings?tab=fmt`,
  "p59-templates": "/settings/rules?tab=tpl", strict: `${P}/strict`,
  home: P, docs: `${P}/docs`, plan: `${P}/plan`, change: `${P}/change`, exc: `${P}/exc`,
  tasks: "/my-tasks", projects: "/projects", portfolio: "/projects?tab=overview", deletions: "/projects?tab=deletions",
  kpano: "/kb/panorama", kprod: "/kb/panorama?view=product&product=SOC&page=product", kdom: "/kb/panorama?domain=MON",
  health: "/kb/health", gap: "/kb/gaps", intake: "/kb/intake", kopsk: "/kb/batches",
  me: "/settings", "rules-prod": "/settings/rules?tab=prod", "rules-deliv": "/settings/rules?tab=dlv",
  "rules-kb": "/settings/rules?tab=kb", "rules-ver": "/settings/rules?tab=ver",
  padmin: "/admin/users", auditlog: "/audit", metrics: "/indicators", qevents: "/quality-incidents",
  403: "/indicators", 404: "/no-such-page",   // 403 = RequirePage 无权限页；404 = 兜底 NotFound
};

