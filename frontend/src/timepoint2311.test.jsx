// 六期 issue 2311（总成 2.12 第 1 条 全局时点）：平台以服务器北京时间为“今天”，页头标“时点 MM-DD”；
// 逾期、今日场次、本周、截止都由同一来源（localDate.js serverNow）算，不各页手写 new Date() / Date.now()。只用虚拟客户。
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { request } from "./api.js";
import TimePoint from "./components/TimePoint.jsx";
import { dueInfo } from "./fmt.js";
import { bjDayAfter, bjToday, noteServerDate, resetServerClock, serverNow, timepoint } from "./localDate.js";
import { phaseOf } from "./meetingStages.js";
import { ganttSpan, weekOf } from "./pages/portfolioView.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
// 本机钟停在 2026-12-27 18:00 北京时间；服务器说现在是 2027-01-08 10:00 北京时间（演示稿时点）
const LOCAL = Date.parse("2026-12-27T10:00:00Z");
const SERVER = "Fri, 08 Jan 2027 02:00:00 GMT";
beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(LOCAL); resetServerClock(); });
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); resetServerClock(); });

test("没收到服务器时间前用本机时间；收到响应头 Date 后“今天”按服务器北京时间", () => {
  expect(bjToday()).toBe("2026-12-27");
  noteServerDate(SERVER);
  expect(bjToday()).toBe("2027-01-08");
  expect(bjDayAfter(1)).toBe("2027-01-09");
  expect(timepoint()).toBe("01-08");
  expect(Math.abs(serverNow() - Date.parse(SERVER))).toBeLessThan(10);
  noteServerDate("坏值");   // 坏的 Date 头不动钟
  expect(timepoint()).toBe("01-08");
});

test("api.js 每次响应都用 Date 头校钟", async () => {
  vi.stubGlobal("fetch", async () => ({ ok: true, status: 200, headers: new Headers({ Date: SERVER }), json: async () => ({}) }));
  await request("/api/timepoint-2311-probe");
  expect(bjToday()).toBe("2027-01-08");
});

test("服务器时间与本机不同时，逾期、今日场次、本周、甘特今天线都按服务器时间", () => {
  noteServerDate(SERVER);
  expect(dueInfo("2027-01-07")).toMatchObject({ late: true, text: "01-07（逾期 1 天）" });
  expect(dueInfo("2027-01-08").text).toBe("01-08（今天到期）");
  expect(dueInfo("2026-12-30").late).toBe(true);   // 按本机算还没到期
  expect(phaseOf({ m: { status: "open" }, date: "2027-01-08" })).toBe("live");   // 今日场次
  expect(phaseOf({ m: { status: "open" }, date: "2026-12-28" })).toBe("post");
  expect(weekOf()).toEqual(["2027-01-04", "2027-01-10"]);
  expect(ganttSpan([])[0] <= "2027-01-08").toBe(true);
});

test("页头显示“时点 MM-DD”，校钟后刷新", async () => {
  const el = document.body.appendChild(document.createElement("div"));
  let root;
  await act(async () => { root = createRoot(el); root.render(<TimePoint />); });
  expect(el.textContent).toBe("时点 12-27");
  await act(async () => { noteServerDate(SERVER); });
  expect(el.textContent).toBe("时点 01-08");
  expect(el.querySelector("[aria-label='时点']").title).toContain("北京时间");
  act(() => root.unmount());
  el.remove();
});

test("项目栏与项目列表页头都挂时点", () => {
  const dir = dirname(fileURLToPath(import.meta.url));
  for (const f of ["components/ProjectRail.jsx", "pages/Projects.jsx"]) expect(readFileSync(join(dir, f), "utf8")).toMatch(/<TimePoint\b/);
});

// 允许直接取本机钟的地方：只量耗时、节流、本地草稿，或不在项目交付界面范围（各附理由）
const ALLOW = {
  "localDate.js": "时钟来源本身",
  "api.js": "请求共用表的节流计时",
  "speed.js": "性能计时",
  "resilience.js": "本地草稿过期",
  "quiet.js": "通知勿扰按本机钟",
  "bench/ExpertUx.jsx": "作答耗时",
  "pages/ExpertBench.jsx": "作答耗时",
  "components/OnsiteResearch.jsx": "现场填写耗时",
  "components/DeliverableForm.jsx": "轮询最长等待",
  "components/EditBars.jsx": "编辑锁倒数（服务器给剩余毫秒）",
  "components/GlobalKeys.jsx": "组合键间隔",
  "components/Survey.jsx": "导出提醒计时与本地草稿",
  "pages/Deliverable.jsx": "写稿助手请求序号",
  "pages/Audit.jsx": "审计页（系统管理，不在项目交付界面）",
  "indicatorsBoard.js": "指标看板（线 3）",
  "qualityIncidents.js": "质量事件（线 3）",
};

test("项目交付页面不再直接用 new Date() / Date.now() 判业务日期", () => {
  const root = dirname(fileURLToPath(import.meta.url));
  const hits = [];
  const walk = (d) => readdirSync(d).forEach((f) => {
    const p = join(d, f);
    if (statSync(p).isDirectory()) return walk(p);
    if (!/\.(jsx?)$/.test(f) || /\.test\./.test(f)) return;
    const rel = relative(root, p).replaceAll("\\", "/");
    if (!(rel in ALLOW) && /new Date\(\)|Date\.now\(\)/.test(readFileSync(p, "utf8"))) hits.push(rel);
  });
  walk(root);
  expect(hits).toEqual([]);
});
