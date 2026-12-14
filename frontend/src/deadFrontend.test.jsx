// 六期 去老代码①（#912，对应 #910 第 4 项）：无人调用的前端封装、死组件和“审批队列 / 两人审核”旧文案不得回来。
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "vitest";
import { api } from "./api.js";

const here = (p) => fileURLToPath(new URL(p, import.meta.url));

// #1432：kbItem 由知识全景条目详情重新调用，移出本清单
test("api.js 不再保留没人调用的封装（后端接口保留给 CLI、Agent）", () => {
  for (const k of ["runs", "chain", "startRun", "cards", "projectLandings", "handoff", "kbItems", "kbBasis", "reviews",
    "kbStats", "kbUsage", "kbDue"]) {
    expect(api[k], k).toBeUndefined();
  }
});

test("四期 A30 半成品 Customizations 组件已删", () => {
  expect(existsSync(here("./components/Customizations.jsx"))).toBe(false);
});

test("六期 A141：知识地图 KbMap、使用统计 KbUsage 由知识全景替代，页面已删", () => {
  expect(existsSync(here("./pages/KbMap.jsx"))).toBe(false);
  expect(existsSync(here("./pages/KbUsage.jsx"))).toBe(false);
});

// A193（L-09）：扫全部非测试源码（注释除外），界面不再出现“审批队列 / 两人审核 / 双人审核”
test("界面文案不再提审批队列和两人（双人）审核", () => {
  const bad = [];
  const walk = (dir) => {
    for (const e of readdirSync(dir, { withFileTypes: true })) {
      const p = join(dir, e.name);
      if (e.isDirectory()) walk(p);
      else if (/\.jsx?$/.test(e.name) && !/\.test\.jsx?$/.test(e.name)) {
        readFileSync(p, "utf8").split("\n").forEach((l, i) => {
          if (!/^\s*(\/\/|\*|\/\*)/.test(l) && /审批队列|两人审核|双人审核/.test(l.replace(/\/\/.*$/, ""))) bad.push(`${e.name}:${i + 1}`);
        });
      }
    }
  };
  walk(here("."));
  expect(bad).toEqual([]);
});

test("去老代码③：旧跳转路由（工作台、知识检索、知识地图、就绪度、使用情况）已删，旧地址落到兜底首页", () => {
  const s = readFileSync(here("./App.jsx"), "utf8");
  for (const p of ["/workbench", "/kb/search", "/kb/map", "/kb/readiness", "/kb/usage",
    // A193：旧地址兼容跳转全部下线
    "/portfolio", "/deletions", "/advisor", "/chat/:code", "/kb/review", "/kb/bench", "/kb/signoff", "/kb/rules", "/kb/ops",
    "/settings/templates", "/audit/chain", "/admin", "/admin/storage", "deliverables/:dcode"]) {
    expect(s, p).not.toContain(`path="${p}"`);
  }
});

test("去老代码⑥（issue 924）：四期交付链老栏的样式（环节链、状态点、项目卡、进度环、关口地铁线）已删", () => {
  const css = readFileSync(here("./theme.css"), "utf8");
  for (const sel of [".chain", ".sd-cur", ".pcard", ".ring", ".metro", ".stn", "@property --v"]) expect(css, sel).not.toContain(sel);
});

test("去老代码⑥第二批（issue 924）：四期需求页已删，启动会 › 会议挂会议四页签，待确认的要求与变更单在 交付管理 › 变更", async () => {
  const pages = await import("./pages/ProjectPages.jsx");
  expect(pages.RequirementsPage).toBeUndefined();
  expect(pages.reqStages).toBeUndefined();
  for (const k of ["contractCheck", "clarifyDocx", "importMinutes", "minutes"]) expect(api[k], k).toBeUndefined();
  const app = readFileSync(here("./App.jsx"), "utf8");
  expect(app).toMatch(/"n1-meet": Meeting,/);
  expect(readFileSync(here("./pages/Delivery.jsx"), "utf8")).toContain("<ScopeAsks");
  for (const f of ["./components/FieldMatrix.jsx", "./components/KeyPersons.jsx", "./pages/Delivery.jsx", "./cockpit/view.js"]) {
    expect(readFileSync(here(f), "utf8"), f).not.toMatch(/\/requirements`|n1-meet#stage-/);
  }
});

test("去老代码⑥第四批（issue 924）：四期输入页、分析页已由访谈准备（issue 1179）、事实清单工作台（issue 1180）替换，老页与分层样式已删", async () => {
  const pages = await import("./pages/ProjectPages.jsx");
  for (const k of ["InputPage", "AnalysisPage", "inputStages"]) expect(pages[k], k).toBeUndefined();
  const view = await import("./cockpit/view.js");
  expect(view.inputCounts).toBeUndefined();
  expect(readFileSync(here("./cockpit/view.js"), "utf8")).not.toContain("#stage-prep");   // 自评包催办落到 准备 › 问卷对齐
  const app = readFileSync(here("./App.jsx"), "utf8");
  expect(app).toMatch(/"n2-prep": Prep,/);
  expect(app).toMatch(/"n3-facts": Facts,/);
  const css = readFileSync(here("./theme.css"), "utf8");
  for (const sel of [".in-flow", ".in-stage"]) expect(css, sel).not.toContain(sel);
});
