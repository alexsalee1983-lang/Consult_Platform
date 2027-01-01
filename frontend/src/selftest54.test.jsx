// 六期 A172（#989）：54-v4 示意稿自检（overlay54v4.js st54 的 122 条断言）里适用于真实页面的部分转成前端测试。
// 结构守卫（A196 #1440 核对）：禁用词全仓扫描部分，其余用例是渲染断言；按源码文本断言是有意的，行为测试替代不了。
// 只转真实页面已有的：禁用词扫描、顾问界面不显示节点编号、各角色可见页 / 无权限页、一数一源、旧路由改道。
// 示意稿独有的演示数据断言（批次号、卡片时长、演示项目 MFG-C 等）不转。接口一律打桩，只用虚拟客户。
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, describe, expect, test, vi } from "vitest";
import { BANNED_TERMS } from "./v4Terms.js";

const stub = {};   // 未填的接口一直挂起（页面停在加载中，不影响断言）
vi.mock("./api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));

const { default: App } = await import("./App.jsx");
const { AuthProvider } = await import("./auth.jsx");
const { segTodos, cockpitTodos, boxTodos } = await import("./cockpit/view.js");
const { actionableCount, filterTasks } = await import("./tasks/view.js");
const { kbLineText, tradeoffText } = await import("./kbWritable.js");
const { CELL_STATES } = await import("./kbHealth.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);

const SRC = dirname(fileURLToPath(import.meta.url));
function sources(dir = SRC) {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) return sources(p);
    return /\.jsx?$/.test(f) && !/\.test\./.test(f) && f !== "v4Terms.js" ? [p] : [];
  });
}
// 去掉注释（块注释、JSX 注释、行注释；“http://”这类前面是冒号的不算），只留界面会显示的字符串与 JSX 文本
const code = (s) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`\\])\/\/.*$/gm, "$1");
const FILES = sources().map((p) => [relative(SRC, p).replace(/\\/g, "/"), code(readFileSync(p, "utf8"))]);

describe("F34 禁用词（清单 v4Terms.js，由线 2 维护）", () => {
  test("界面源码（注释除外）不出现 v4 禁用词", () => {
    const hits = FILES.flatMap(([f, s]) => s.split("\n").map((l, i) => [f, i + 1, l.match(BANNED_TERMS)?.[0]]).filter((x) => x[2]));
    expect(hits.map((x) => x.join(":"))).toEqual([]);
  });
  test("清单与示意稿 BAN54 一致", () => {
    for (const w of ["近期可写率", "商机", "⛔", "够写", "有短板", "把握不大", "够不够"]) expect(BANNED_TERMS.test(w), w).toBe(true);
    expect(BANNED_TERMS.test("可写率 62%")).toBe(false);
  });
  test("热力图三态与章节标识用 v4 口径：可写 / 勉强 / 不能写", () => {
    expect(CELL_STATES.blocked.label).toBe("不能写");
    for (const s of Object.values(CELL_STATES)) expect(s.short + s.label).not.toMatch(BANNED_TERMS);
    const t = tradeoffText({ writable_rate: 33, need_by: "2027-02-01", tradeoff: { blocked: 1, expected_by: null } });
    expect(t).toBe("可写率 33% · 1 章不能写 · 补齐日期未排");
  });
});

describe("顾问界面不显示节点编号", () => {
  test("页头小标题（cap）不带 ①～㉑ 节点编号", () => {
    const hits = FILES.flatMap(([f, s]) => [...s.matchAll(/\bcap=["{`]([^"}`]*)/g)].filter((m) => /[①-⑳㉑-㉟]/.test(m[1])).map((m) => `${f}: ${m[1]}`));
    expect(hits).toEqual([]);
  });
});

// ---------- 各角色可见页 / 无权限页（F32、P16、P20、P21、P23） ----------
const ROLES = {
  gw: ["consultant"], ld: ["project_lead"], ex: ["knowledge_expert"], km: ["knowledge_admin"],
  sa: ["sys_admin"], au: ["security_auditor"],
};
let where = "";
function Probe() { where = useLocation().pathname + useLocation().search; return null; }
let root, el;
async function open(role, path) {
  stub.me = async () => ({ username: `u-${role}`, display_name: "虚拟用户", roles: ROLES[role], csrf_token: "t" });
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /><Probe /></AuthProvider></MemoryRouter>);
  });
  await act(async () => {});
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = null; for (const k in stub) delete stub[k]; });
const denied = (c) => !!c.querySelector('main [aria-label="无权限"], main [aria-label="无业务权限"]');

// [角色, 地址, 能否看]：业务页只给业务角色（系统管理员例外：我的任务只出系统例外卡，54-v4 P20）；负责人页只给业务负责人；知识审核只给知识专家、知识管理员
const MATRIX = [
  ["gw", "/my-tasks", true], ["gw", "/projects", true], ["gw", "/kb/health", true], ["gw", "/kb/intake", true],
  ["gw", "/indicators", false], ["gw", "/quality-incidents", false],
  ["gw", "/settings/rules", false], ["gw", "/kb/card/version", false], ["gw", "/audit", false], ["gw", "/admin/users", false],
  ["ld", "/indicators", true], ["ld", "/quality-incidents", true],
  ["ld", "/settings/rules", true], ["ld", "/kb/health", true], ["ld", "/audit", false], ["ld", "/admin/users", false],
  ["ex", "/kb/card/version", true], ["ex", "/kb/sources", true], ["ex", "/kb/health", true],
  ["km", "/kb/card/version", true], ["km", "/kb/card/signoff", true],
  // 六期 A189：投毒页按 visibility.js kbPoison——顾问后端列表与报告都 403，不给入口；专家只报告
  ["gw", "/kb/poison", false], ["ex", "/kb/poison", true], ["ld", "/kb/poison", true], ["au", "/kb/poison", false], ["sa", "/kb/poison", false],
  ["ex", "/kb/ops/metrics", false], ["km", "/kb/ops/metrics", true], ["ex", "/kb/batches", false], ["gw", "/kb/sources", false],
  ["sa", "/my-tasks", true], ["sa", "/kb/health", false], ["sa", "/projects", false], ["sa", "/admin/users", true], ["sa", "/audit", false],
  ["au", "/my-tasks", false], ["au", "/kb/health", false], ["au", "/projects", false], ["au", "/audit", true], ["au", "/admin/users", false],
];
describe("各角色可见页 / 无权限页", () => {
  test.each(MATRIX)("%s 打开 %s：能看 %s", async (role, path, ok) => {
    const c = await open(role, path);
    expect(where).toBe(path);
    // 按需加载的页（如 /kb/card/:kind）等它出来再判
    // 全量并行跑时按需加载可能慢于 1s：最多等 10s，用例超时放到 15s
    for (let i = 0; !ok && i < 500 && !denied(c); i++) await act(() => new Promise((r) => setTimeout(r, 20)));
    expect(denied(c)).toBe(!ok);
  }, 15000);
  test.each([["gw", "/my-tasks"], ["ld", "/my-tasks"], ["ex", "/my-tasks"], ["sa", "/my-tasks"], ["au", "/audit"]])(
    "%s 登录首页去 %s", async (role, home) => {
      await open(role, "/");
      expect(where).toBe(home);
    });
});

// 六期 A186（issue 1428）：54-v4 P08 顶部全局图标条（自检“P08 pm 顶部图标条”“P08 ld 顶部图标条含系统菜单”）
describe("P08 顶部全局图标条", () => {
  const groups = (c) => [...c.querySelectorAll('nav[aria-label="全局图标条"] .tb-g')].map((g) => g.dataset.tb);
  test("gw（项目经理）≥2 组且无系统", async () => {
    const c = await open("gw", "/my-tasks");
    expect(groups(c).length).toBeGreaterThanOrEqual(2);
    expect(groups(c)).not.toContain("系统");
  });
  test("ld 含系统菜单", async () => {
    const c = await open("ld", "/my-tasks");
    expect(c.querySelectorAll('nav[aria-label="全局图标条"] [data-tb="系统"] [role="menuitem"]').length).toBeGreaterThan(0);
  });
});

// 六期 A140 → issue 2071（负责人 12-23，60-v10 左栏三项入口）：项目总览 /portfolio、资料删除 /deletions 各一页，只给业务负责人；
// 旧书签 /projects?tab=overview|deletions 跳新页
describe("项目总览与资料删除（60-v10 左栏三项入口）", () => {
  test.each([["/portfolio", "项目总览"], ["/deletions", "资料删除"]])("负责人 %s 打开即 %s（issue 2556：没有页签，以左栏为准）", async (path, name) => {
    const c = await open("ld", path);
    expect(where).toBe(path);
    for (let i = 0; i < 200 && c.querySelector("main h1")?.textContent !== name; i++) await act(() => new Promise((r) => setTimeout(r, 10)));
    expect(c.querySelector("main h1").textContent).toBe(name);
    expect(c.querySelector('main [role="tab"]')).toBeNull();
  });
  test.each([["/projects?tab=overview", "/portfolio"], ["/projects?tab=deletions&id=3", "/deletions?id=3"], ["/projects?tab=overview&focus=early:BANK-A", "/my-tasks"]])("旧书签 %s 跳 %s", async (path, to) => {
    await open("ld", path);
    for (let i = 0; i < 200 && where === path; i++) await act(() => new Promise((r) => setTimeout(r, 10)));
    expect(where).toBe(to);
  });
  test.each([["gw", "/portfolio"], ["gw", "/deletions"], ["ex", "/portfolio"], ["km", "/deletions"]])("%s 打开 %s：没有权限", async (role, path) => {
    const c = await open(role, path);
    for (let i = 0; i < 200 && !c.querySelector("main")?.textContent; i++) await act(() => new Promise((r) => setTimeout(r, 10)));
    expect([...c.querySelectorAll('[role="tab"]')].map((b) => b.textContent)).not.toContain("项目总览");
  });
});

// A193：旧地址兼容跳转全部下线（站内链接已改新址，后端待办链接实时生成、不落库），旧书签出 404 带回首页
describe("旧地址下线（A193）", () => {
  test.each([
    "/workbench", "/kb/search", "/kb/map", "/kb/readiness", "/kb/usage", "/advisor", "/chat/BANK-A",
    "/kb/review", "/kb/bench", "/kb/signoff", "/kb/rules", "/kb/ops", "/settings/templates", "/audit/chain", "/admin/storage",
    "/project/BANK-A/output", "/project/BANK-A/input", "/project/BANK-A/deliverables/D3",
  ])("%s 出 404", async (path) => {
    const c = await open("ld", path);
    expect(where).toBe(path);
    for (let i = 0; i < 500 && !c.querySelector('main [aria-label="找不到页面"]'); i++) await act(() => new Promise((r) => setTimeout(r, 20)));
    expect(c.querySelector('main [aria-label="找不到页面"]')).not.toBeNull();
  }, 15000);
});

// ---------- 一数一源（P09、P13、P18） ----------
describe("一数一源", () => {
  const tasks = [
    { id: 1, kind: "confirmation", ref_id: 7, project_code: "BANK-A", title: "确认卡 访谈纪要" },
    { id: 2, kind: "selfeval", ref_id: 3, project_code: "BANK-A", title: "自评包催办" },
    { id: 3, kind: "deliverable_review", project_code: "BANK-A", title: "D4 待签署", link: "/project/BANK-A/deliverables/D4" },
    { id: 4, kind: "confirmation", ref_id: 9, project_code: "GRID-B", title: "确认卡 其他项目" },
    { id: 5, kind: "kb_review", project_code: null, title: "知识认可", blocked: true },
  ];
  const cust = [{ id: 1, code: "C1", text: "加一章", status: "proposed" }, { id: 2, code: "C2", text: "已定", status: "accepted" }];

  test("P09 驾驶舱左栏各环节待办数之和 = 驾驶舱待办条数，且含任务箱里本项目的全部可办条目", () => {
    const items = cockpitTodos({ pano: null, cust, tasks, code: "BANK-A", base: "/project/BANK-A" });
    expect(["input", "requirements", "analysis", "output"].reduce((a, s) => a + segTodos(items, s).length, 0)).toBe(items.length);
    const box = boxTodos(tasks, "BANK-A");
    expect(box).toHaveLength(3);
    for (const b of box) expect(items.some((t) => t.id === b.id)).toBe(true);
    expect(items.some((t) => /其他项目/.test(t.title))).toBe(false);   // P10 只按本项目
  });
  test("侧栏我的任务角标 = 我的任务“全部”筛选下的条数", () => {
    expect(actionableCount(tasks)).toBe(filterTasks(tasks).length);
  });
  test("P18 可写率只显示后端同一个数，前端不另算", () => {
    expect(tradeoffText({ writable_rate: 54, tradeoff: { blocked: 2, expected_by: null } })).toMatch(/^可写率 54% · /);
    expect(kbLineText({ defined: true, knowledge_blocked: 2, client_missing: 3 })).toBe("知识：2 章不能写 · 客户资料：3 项未到");
    const rateCalc = FILES.filter(([, s]) => /writable_rate\s*=(?!=)|writable_rate:\s*Math\./.test(s)).map(([f]) => f);
    expect(rateCalc.filter((f) => f !== "kbHealth.js")).toEqual([]);   // A191 起 kbHealth.js 也不带示意数据
  });
});

// ---------- 六期 A189：404 页、统一无权限、/audit/chain ----------
describe("A189 404 与无权限出口", () => {
  test.each([["ld", "/no-such-page"], ["ld", "/project/BANK-A/no-such-step"], ["au", "/kb/nope"]])("%s 打开未知地址 %s：出 404 带回首页", async (role, path) => {
    const c = await open(role, path);
    expect(where).toBe(path);
    // 项目框架是按需加载的，等它出来
    for (let i = 0; i < 50 && !c.querySelector('main [aria-label="找不到页面"]'); i++) await act(() => new Promise((r) => setTimeout(r, 20)));
    const nf = c.querySelector('main [aria-label="找不到页面"]');
    expect(nf).not.toBeNull();
    expect(nf.querySelector("a").getAttribute("href")).toBe(role === "au" ? "/audit" : "/my-tasks");
  });
  test.each([["gw", "/indicators", "/my-tasks"], ["ex", "/kb/batches", "/my-tasks"], ["ld", "/audit", "/my-tasks"], ["au", "/admin/users", "/audit"], ["sa", "/audit", "/my-tasks"]])(
    "%s 打开 %s：统一无权限面板带回首页 %s", async (role, path, home) => {
      const c = await open(role, path);
      const box = c.querySelector('main [aria-label="无权限"]');
      expect(box).not.toBeNull();
      expect([...box.querySelectorAll("a")].map((a) => a.getAttribute("href"))).toContain(home);
    });
  test("界面源码只有 NoPermission 一处写“无权限”面板", () => {
    const hits = FILES.filter(([f, s]) => f !== "auth.jsx" && /aria-label="无(业务)?权限"/.test(s)).map(([f]) => f);
    expect(hits).toEqual([]);
  });
  test("站内链接不再用已下线旧址 /audit/chain（/portfolio、/deletions 由 issue 2071 按 60-v10 重新启用）", () => {
    const hits = FILES.filter(([f]) => f !== "App.jsx").filter(([, s]) => /["'`]\/(audit\/chain)["'`?]/.test(s)).map(([f]) => f);
    expect(hits).toEqual([]);
  });
});
