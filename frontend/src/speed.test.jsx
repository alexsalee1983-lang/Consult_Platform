// 六期 A250（总成 2.7 0.1s 分层目标，做法 1、2、5、6）：先显示后刷新、悬停预取、乐观更新与回滚、长列表虚拟化、交互耗时埋点
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, createElement as h } from "react";
import { createRoot } from "react-dom/client";

let mod, api, speed, calls, etag, body, status;
beforeEach(async () => {
  vi.resetModules();
  mod = await import("./api.js");
  ({ api } = mod);
  speed = await import("./speed.js");
  calls = [];
  etag = "";
  body = { items: [1, 2] };
  status = 200;
  vi.useFakeTimers();
  vi.stubGlobal("fetch", vi.fn(async (path, opts) => {
    calls.push({ path, method: opts.method, inm: opts.headers?.["If-None-Match"] || "" });
    if (status === 500) return { ok: false, status: 500, headers: new Headers(), json: async () => ({ detail: "库忙" }) };
    if (etag && opts.headers?.["If-None-Match"] === etag) return { ok: false, status: 304, headers: new Headers({ ETag: etag }), json: async () => null };
    return { ok: true, status: 200, headers: new Headers(etag ? { ETag: etag } : {}), json: async () => structuredClone(body) };
  }));
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("缓存：取过的 GET 记下上次响应，peek 同步拿到；退出登录清空", async () => {
  expect(mod.peek("/api/projects")).toBeUndefined();
  const r = await api.projects();
  expect(mod.peek("/api/projects")).toEqual(r);
  mod.clearCache();
  expect(mod.peek("/api/projects")).toBeUndefined();
});

test("ETag：再取带 If-None-Match，304 返回上次那份对象（同一引用，不重渲染）", async () => {
  etag = 'W/"v1"';
  const a = await api.projects();
  vi.advanceTimersByTime(mod.GET_SHARE_MS + 1);
  const b = await api.projects();
  expect(calls[1].inm).toBe('W/"v1"');
  expect(b).toBe(a);
});

test("内容未变（无 ETag）也返回上次那份对象；变了才换新对象", async () => {
  const a = await api.projects();
  vi.advanceTimersByTime(mod.GET_SHARE_MS + 1);
  expect(await api.projects()).toBe(a);
  body = { items: [1, 2, 3] };
  vi.advanceTimersByTime(mod.GET_SHARE_MS + 1);
  const c = await api.projects();
  expect(c).not.toBe(a);
  expect(c.items).toHaveLength(3);
});

test("useCached：有缓存先渲染缓存，后台刷新后换新数据", async () => {
  vi.useRealTimers();
  await api.projects();
  mod.dropShared();   // 过了共用时长：下次真取
  body = { items: [9] };
  const seen = [];
  function P() {
    const [d, err] = speed.useCached("/api/projects", () => api.projects());
    seen.push({ d: d?.items?.length, err: !!err });
    return null;
  }
  const el = document.createElement("div");
  const root = createRoot(el);
  await act(async () => { root.render(h(P)); });
  // 第一帧就有缓存（2 条），后台刷新后是 1 条
  expect(seen[0].d).toBe(2);
  expect(seen.at(-1).d).toBe(1);
  await act(async () => { root.unmount(); });
});

test("悬停预取：停留约 150ms 才预取页面代码块和该页取数；移开即取消", async () => {
  const load = vi.fn(async () => ({}));
  speed.registerPrefetch("/x-page", { load, data: ["/api/projects"] });
  const hp = speed.hoverPrefetch("/x-page");
  hp.onMouseEnter();
  vi.advanceTimersByTime(100);
  hp.onMouseLeave();
  vi.advanceTimersByTime(200);
  expect(load).not.toHaveBeenCalled();
  hp.onMouseEnter();
  vi.advanceTimersByTime(speed.HOVER_MS);
  expect(load).toHaveBeenCalledTimes(1);
  expect(calls.map((c) => c.path)).toEqual(["/api/projects"]);
  // 再悬停不重复取（共用表与代码块缓存）
  hp.onMouseEnter();
  vi.advanceTimersByTime(speed.HOVER_MS);
  expect(load).toHaveBeenCalledTimes(1);
});

test("左栏页面登记了预取：我的任务、我的项目", () => {
  expect(speed.prefetchFor("/my-tasks")?.data).toContain("/api/my-tasks");
  expect(speed.prefetchFor("/projects")?.data).toContain("/api/projects");
  expect(speed.prefetchFor("/nowhere")).toBeNull();
});

test("乐观更新：本地先变，提交失败回滚并给出“没保存上 · 原因”", async () => {
  vi.useRealTimers();
  let state = { na: false };
  const set = (v) => { state = v; };
  const ok = await speed.optimistic({ prev: state, set, apply: (s) => ({ ...s, na: true }), commit: async () => ({ na: true, saved: 1 }) });
  expect(ok.ok).toBe(true);
  expect(state).toEqual({ na: true, saved: 1 });
  state = { na: false };
  let mid;
  const bad = await speed.optimistic({
    prev: state, set, apply: (s) => ({ ...s, na: true }),
    commit: async () => { mid = state.na; throw new mod.ApiError(409, "别人刚改过"); },
  });
  expect(mid).toBe(true);           // 提交期间本地已变
  expect(state).toEqual({ na: false });   // 失败回滚
  expect(bad.ok).toBe(false);
  expect(bad.message).toBe("没保存上 · 别人刚改过");
});

test("虚拟化：100 行以内全渲染；超过只算可见窗口和上下占位", () => {
  expect(speed.windowRange({ count: 80, rowH: 30, top: 0, height: 300 })).toEqual({ start: 0, end: 80, padTop: 0, padBottom: 0 });
  const w = speed.windowRange({ count: 1000, rowH: 30, top: 3000, height: 300, overscan: 5 });
  expect(w).toEqual({ start: 95, end: 115, padTop: 95 * 30, padBottom: (1000 - 115) * 30 });
  expect(speed.windowRange({ count: 1000, rowH: 30, top: 99999, height: 300, overscan: 5 }).end).toBe(1000);
});

test("useVirtual 组件里只渲染可见行", async () => {
  vi.useRealTimers();
  const items = Array.from({ length: 500 }, (_, i) => i);
  let rendered = 0;
  function L() {
    const v = speed.useVirtual(items.length, { rowH: 30, height: 300 });
    rendered = v.end - v.start;
    return h("div", v.box, items.slice(v.start, v.end).map((i) => h("div", { key: i }, i)));
  }
  const el = document.createElement("div");
  const root = createRoot(el);
  await act(async () => { root.render(h(L)); });
  expect(rendered).toBeLessThan(40);
  expect(el.firstChild.children.length).toBe(rendered);
  await act(async () => { root.unmount(); });
});

test("耗时埋点：只记页面、动作、耗时；项目编号归一，不记内容；慢于 100ms 计数", () => {
  speed.resetPerf();
  speed.track("/project/BANK-A/prep?q=客户原文", "click", 42.4);
  speed.track("/projects", "navigate", 180);
  const b = speed.perfBuffer();
  expect(b).toEqual([
    { page: "/project/:code/prep", action: "click", ms: 42 },
    { page: "/projects", action: "navigate", ms: 180 },
  ]);
  expect(speed.slowCount()).toBe(1);
  expect(JSON.stringify(b)).not.toContain("BANK-A");
  // 动作只收短标识，带内容的丢弃
  speed.track("/projects", "输入了 口令 abc", 10);
  expect(speed.perfBuffer()).toHaveLength(2);
});

test("timed：包住一次交互，量从点击到完成的耗时", async () => {
  vi.useRealTimers();
  speed.resetPerf();
  const r = await speed.timed("/projects", "save", async () => 7);
  expect(r).toBe(7);
  expect(speed.perfBuffer()[0]).toMatchObject({ page: "/projects", action: "save" });
});

test("埋点送出：有送出函数时攒批送，送出内容只有三个字段", () => {
  speed.resetPerf();
  const sent = [];
  speed.setPerfSender((rows) => sent.push(rows));
  speed.track("/projects", "click", 5);
  speed.flushPerf();
  expect(sent).toEqual([[{ page: "/projects", action: "click", ms: 5 }]]);
  expect(speed.perfBuffer()).toHaveLength(0);
  speed.setPerfSender(null);
});

test("F.11 1844：送到后端前把动作归成 click / nav / main，路由不合规的丢弃", () => {
  expect(speed.perfRows([
    { page: "/projects", action: "navigate", ms: 50 },
    { page: "/project/:code/onsite", action: "main", ms: 30000 },
    { page: "/projects", action: "optimistic", ms: 120 },
    { page: "bad page", action: "click", ms: 1 },
  ])).toEqual([
    { route: "/projects", action: "nav", ms: 50 },
    { route: "/project/:code/onsite", action: "main", ms: 30000 },
    { route: "/projects", action: "click", ms: 120 },
  ]);
});
