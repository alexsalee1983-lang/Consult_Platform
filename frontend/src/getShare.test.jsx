// A183（issue 1424）：取数在通用层共用——同页同一 GET 只发一次；项目数据换页签不重拉；修改类请求后重取
import { afterEach, beforeEach, expect, test, vi } from "vitest";
let calls, api, mod, fail;
beforeEach(async () => {
  vi.resetModules();
  mod = await import("./api.js");
  ({ api } = mod);
  calls = [];
  fail = false;
  vi.useFakeTimers();
  vi.stubGlobal("fetch", vi.fn(async (path, opts) => {
    calls.push(`${opts.method} ${path}`);
    if (fail) return { ok: false, status: 500, json: async () => ({ detail: "出错" }) };
    return { ok: true, status: 200, json: async () => ({ n: calls.length, items: [] }) };
  }));
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const n = (p) => calls.filter((c) => c === `GET ${p}`).length;

test("同页同 GET 只发一次：驾驶舱、项目栏、工序头同时取项目与全景", async () => {
  const rs = await Promise.all([api.project("BANK-A"), api.project("BANK-A"), api.project("BANK-A"),
    api.panorama("BANK-A"), api.panorama("BANK-A")]);
  expect(n("/api/projects/BANK-A")).toBe(1);
  expect(n("/api/projects/BANK-A/panorama")).toBe(1);
  expect(rs[0]).toBe(rs[2]);
  expect(calls.length).toBe(2);
});

test("项目数据换页签不重拉；其他取数过了共用时长重取", async () => {
  await Promise.all([api.project("BANK-A"), api.members("BANK-A"), api.pm("BANK-A"), api.projectHealth("BANK-A"), api.projects()]);
  vi.advanceTimersByTime(mod.GET_SHARE_MS + 1);
  await Promise.all([api.project("BANK-A"), api.members("BANK-A"), api.pm("BANK-A"), api.projectHealth("BANK-A"), api.projects()]);
  expect(n("/api/projects/BANK-A")).toBe(1);
  expect(n("/api/projects/BANK-A/members")).toBe(1);
  expect(n("/api/projects/BANK-A/pm")).toBe(1);
  expect(n("/api/projects/BANK-A/health")).toBe(1);
  expect(n("/api/projects")).toBe(2);
  vi.advanceTimersByTime(mod.PROJECT_SHARE_MS);
  await api.project("BANK-A");
  expect(n("/api/projects/BANK-A")).toBe(2);
});

test("3 秒一次的轮询每次都真取", async () => {
  await api.projects();
  vi.advanceTimersByTime(3000);
  await api.projects();
  expect(n("/api/projects")).toBe(2);
});

test("任何修改类请求之后重取，不用旧结果", async () => {
  await api.project("BANK-A");
  await api.resolve(1, { choice: "a" });
  await api.project("BANK-A");
  expect(n("/api/projects/BANK-A")).toBe(2);
});

test("取数失败不留，重试时真取", async () => {
  fail = true;
  await expect(api.project("BANK-A")).rejects.toThrow();
  fail = false;
  await api.project("BANK-A");
  expect(n("/api/projects/BANK-A")).toBe(2);
});

test("一个调用方卸载取消，只取消它自己，其他调用方照常拿到结果", async () => {
  const ctl = new AbortController();
  const a = mod.withSignal(ctl.signal, () => api.project("BANK-A"));
  const b = api.project("BANK-A");
  ctl.abort();
  await expect(a).rejects.toMatchObject({ cancelled: true });
  expect((await b).n).toBe(1);
  expect(n("/api/projects/BANK-A")).toBe(1);
});

test("驾驶舱、左栏、抽屉取待办只发一次精简版，不拉全量", async () => {
  await Promise.all([api.myTasks({ brief: true }), api.myTasks({ brief: true }), api.myTasks({ brief: true })]);
  expect(n("/api/my-tasks?brief=true")).toBe(1);
  expect(n("/api/my-tasks")).toBe(0);
});

test("所有等待方都卸载取消、请求还没返回时，真取消这次请求，下次重取", async () => {
  let sig;
  globalThis.fetch = vi.fn((path, opts) => {
    calls.push(`${opts.method} ${path}`);
    sig = opts.signal;
    return new Promise((_, rej) => opts.signal.addEventListener("abort", () => rej(new DOMException("aborted", "AbortError"))));
  });
  const c1 = new AbortController();
  const c2 = new AbortController();
  const a = mod.withSignal(c1.signal, () => api.project("BANK-A"));
  const b = mod.withSignal(c2.signal, () => api.project("BANK-A"));
  c1.abort();
  expect(sig.aborted).toBe(false);
  c2.abort();
  expect(sig.aborted).toBe(true);
  await expect(a).rejects.toMatchObject({ cancelled: true });
  await expect(b).rejects.toMatchObject({ cancelled: true });
  globalThis.fetch = vi.fn(async (path, opts) => { calls.push(`${opts.method} ${path}`); return { ok: true, status: 200, json: async () => ({}) }; });
  await api.project("BANK-A");
  expect(n("/api/projects/BANK-A")).toBe(2);
});

// issue 1462：驾驶舱首屏聚合
const SUBS = ["", "/members", "/pm", "/health", "/panorama", "/customizations", "/analysis-desk", "/change-orders",
  "/revision-instructions", "/kb-line", "/kb-precheck", "/gap-judgement?all=true", "/key-persons"];
const firstScreen = () => Promise.allSettled([api.project("BANK-A"), api.members("BANK-A"), api.pm("BANK-A"),
  api.projectHealth("BANK-A"), api.panorama("BANK-A"), api.customizations("BANK-A"), api.analysisDesk("BANK-A"),
  api.changeOrders("BANK-A"), api.revisionInstructions("BANK-A"), api.kbLine("BANK-A"), api.kbPrecheck("BANK-A"),
  api.gapJudgement("BANK-A", true), api.keyPersons("BANK-A")]);
const cockpitFetch = (body) => vi.fn(async (path, opts) => {
  calls.push(`${opts.method} ${path}`);
  if (path.endsWith("/cockpit")) return body ? { ok: true, status: 200, json: async () => body } : { ok: false, status: 500, json: async () => ({ detail: "出错" }) };
  return { ok: true, status: 200, json: async () => ({ single: path }) };
});

test("驾驶舱首屏一次取齐：预取聚合后，项目、成员、主计划等十三段都不再单独请求", async () => {
  const sections = Object.fromEntries(["project", "members", "pm", "health", "panorama", "customizations", "analysis_desk",
    "change_orders", "revision_instructions", "kb_line", "kb_precheck", "gap_judgement", "key_persons"].map((k) => [k, { part: k }]));
  globalThis.fetch = cockpitFetch({ sections, errors: {} });
  api.cockpit("BANK-A");
  api.cockpit("BANK-A");   // 左栏、驾驶舱各发一次也只取一次
  const rs = await firstScreen();
  expect(calls).toEqual(["GET /api/projects/BANK-A/cockpit"]);
  expect(rs[0].value).toEqual({ part: "project" });
  expect(rs[11].value).toEqual({ part: "gap_judgement" });
});

test("某段出错只改取那一段原接口；已在共用表里的段不覆盖", async () => {
  await api.project("BANK-A");
  calls.length = 0;
  globalThis.fetch = cockpitFetch({ sections: { members: [] }, errors: { pm: { status: 409, detail: "x" } } });
  api.cockpit("BANK-A");
  const rs = await firstScreen();
  expect(n("/api/projects/BANK-A/cockpit")).toBe(1);
  expect(n("/api/projects/BANK-A")).toBe(0);
  expect(n("/api/projects/BANK-A/members")).toBe(0);
  expect(n("/api/projects/BANK-A/pm")).toBe(1);
  expect(rs[2].value).toEqual({ single: "/api/projects/BANK-A/pm" });
});

test("聚合整个失败：各段照常取原接口，结果不受影响", async () => {
  globalThis.fetch = cockpitFetch(null);
  api.cockpit("BANK-A");
  const rs = await firstScreen();
  expect(rs.every((r) => r.status === "fulfilled")).toBe(true);
  for (const s of SUBS) expect(n(`/api/projects/BANK-A${s}`)).toBe(1);
});
