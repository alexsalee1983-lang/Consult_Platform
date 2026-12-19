// 六期 A232（issue 1532）：演示 v10 全量点击走查转前端测试。
// 1. 演示 v10 每个 data-page 都在走查表里有前端落点，且落点能对上真实路由、页签或工序页（每页一条可达断言）；
// 2. 走查记录 docs/acceptance/六期-v10全量点击走查.md 随 PR 提交：列全每个页、每个弹框，占位弹框数为 0。
// 结构守卫：按源码与演示稿文本断言是有意的——演示稿加页或加弹框时这里先红，逼着走查表和记录跟上。
import { readFileSync } from "node:fs";
import { describe, expect, test, vi } from "vitest";

vi.mock("./api.js", async (orig) => (await import("./testUtils.jsx")).apiStub(orig, () => ({})));
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);

const { STEP_PAGES } = await import("./App.jsx");
const { DM_TABS } = await import("./cockpit/navTree.js");
const { SETTING_TABS } = await import("./delivery.js");

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const DEMO = read("../../design/screens/60-全平台规划设计演示-v10.html");
const RECORD = (() => { try { return read("../../docs/acceptance/六期-v10全量点击走查.md"); } catch { return ""; } })();
const APP = read("./App.jsx");
const keysOf = (src, re) => [...(re.exec(src)?.[1] || "").matchAll(/\["([a-z]+)"/g)].map((m) => m[1]);
const RULE_TABS = keysOf(read("./pages/SettingsRules.jsx"), /const TABS = \[(.*)\];/);
const ROUTES = [...APP.matchAll(/path="(\/[^"]*)"/g)].map((m) => m[1]);

// 演示页 id → 前端落点（/project/C/ 下为项目内页；查询参数是页签）
const P = "/project/C";
const WALK = {
  "p59-overview": `${P}/p0-facts`, "p59-sources": `${P}/p0-facts`,
  "p59-kickoff-pack": `${P}/n1-mat`, "p59-kickoff-mtg": `${P}/n1-meet`,
  "p59-survey-prep": `${P}/n2-prep`, "p59-onsite": `${P}/n2-run`,
  "p59-mid-pack": `${P}/n3-report`, "p59-import": `${P}/n3-report?tab=wb`, "p59-mid-mtg": `${P}/n3-meet`,
  "p59-plan-pack": `${P}/n4-plan`, "p59-plan-mtg": `${P}/n4-meet`,
  "p59-close-pack": `${P}/n5-slides`, "p59-close-mtg": `${P}/n5-meet`, "p59-wrapup": `${P}/n5-close`,
  "p59-monthly": `${P}/mm`,
  "p59-team": `${P}/settings?tab=team`, "settings-custom": `${P}/settings?tab=custom`, "settings-format": `${P}/settings?tab=fmt`,
  "p59-templates": "/settings/rules?tab=tpl", strict: `${P}/strict`,
  home: P, docs: `${P}/docs`, plan: `${P}/plan`, change: `${P}/change`, exc: `${P}/exc`,
  tasks: "/my-tasks", projects: "/projects", portfolio: "/projects?tab=overview", deletions: "/projects?tab=deletions",
  kpano: "/kb/panorama", kprod: "/kb/panorama?view=product", kdom: "/kb/panorama?domain=d09",
  health: "/kb/health", gap: "/kb/gaps", intake: "/kb/intake", kopsk: "/kb/batches",
  me: "/settings", "rules-prod": "/settings/rules?tab=prod", "rules-deliv": "/settings/rules?tab=dlv",
  "rules-kb": "/settings/rules?tab=kb", "rules-ver": "/settings/rules?tab=ver",
  padmin: "/admin/users", auditlog: "/audit", metrics: "/indicators", qevents: "/quality-incidents",
  403: "/indicators", 404: "/no-such-page",   // 403 = RequirePage 无权限页；404 = 兜底 NotFound
};

const PAGES = [...new Set([...DEMO.matchAll(/<section class="page[^"]*" data-page="([a-z0-9-]+)"/g)].map((m) => m[1]))];

// 一个地址能落到什么：项目内段 → 工序页（不落“待上线”）；其余 → App 里的顶层路由；页签参数要在对应页签表里
function reach(to) {
  const [path, query = ""] = to.split("?");
  const q = new URLSearchParams(query);
  if (path === P) return "驾驶舱";
  if (path.startsWith(`${P}/`)) {
    const seg = path.slice(P.length + 1);
    if (seg === "settings" && !SETTING_TABS.some(([k]) => k === q.get("tab"))) return null;
    return STEP_PAGES[seg] || DM_TABS.some(([k]) => k === seg) ? seg : null;
  }
  if (path === "/no-such-page") return /path="\*" element=\{<NotFound/.test(APP) ? "NotFound" : null;
  if (!ROUTES.includes(path)) return null;
  if (path === "/settings/rules" && !RULE_TABS.includes(q.get("tab"))) return null;
  if (path === "/projects" && q.get("tab") && !/q === "overview" \|\| q === "deletions"/.test(read("./pages/Projects.jsx"))) return null;
  return path;
}

describe("演示 v10 页面全部可达", () => {
  test("演示稿的页都在走查表里（演示加页先补表）", () => {
    expect(PAGES.length).toBeGreaterThanOrEqual(47);
    expect(PAGES.filter((p) => !WALK[p])).toEqual([]);
    expect(Object.keys(WALK).filter((p) => !PAGES.includes(p))).toEqual([]);
  });
  test.each(PAGES)("%s 有前端落点", (p) => {
    expect(reach(WALK[p]), WALK[p]).toBeTruthy();
  });
});

// 弹框标题取到第一个变量拼接处为止（如“缺口 · ” + 名称 → “缺口”）
const DIALOGS = [...new Set([...DEMO.matchAll(/(?:p59Modal|\bmodal)\("([^"]+)"/g)]
  .map((m) => m[1].replace(/[\s·：:]+$/, "").trim()).filter(Boolean))];

describe("走查记录随 PR 提交", () => {
  test("列全演示 v10 每个页", () => {
    expect(PAGES.filter((p) => !RECORD.includes(`\`${p}\``))).toEqual([]);
  });
  test("列全演示 v10 每个弹框", () => {
    expect(DIALOGS.length).toBeGreaterThan(19);
    expect(DIALOGS.filter((t) => !RECORD.includes(t))).toEqual([]);
  });
  test("占位弹框数为 0", () => {
    expect(RECORD).toMatch(/占位弹框：0/);
    expect(RECORD).not.toMatch(/\|\s*占位\s*\|/);
  });
});
