// #1403：试用机“我的任务”同页请求两次、每次 30 秒。同页多个组件取 api.myTasks() 只发一次请求，修改类请求后重取。
import { afterEach, beforeEach, expect, test, vi } from "vitest";
let calls, api, MY_TASKS_SHARE_MS;
beforeEach(async () => {
  vi.resetModules();                               // 每个用例一份新的 api 模块，共用状态不跨用例
  ({ api, MY_TASKS_SHARE_MS } = await import("./api.js"));
  calls = [];
  vi.useFakeTimers();
  vi.stubGlobal("fetch", vi.fn(async (path, opts) => {
    calls.push(`${opts.method} ${path}`);
    return { ok: true, status: 200, json: async () => ({ tasks: [], n: calls.length }) };
  }));
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const gets = () => calls.filter((c) => c === "GET /api/my-tasks").length;

test("侧栏、页面、驾驶舱同时取，只发一次请求、拿到同一份结果", async () => {
  const [a, b, c] = await Promise.all([api.myTasks(), api.myTasks(), api.myTasks()]);
  expect(gets()).toBe(1);
  expect(a).toBe(b);
  expect(b).toBe(c);
  await api.myTasks();                              // 返回后短时间内再取也复用
  expect(gets()).toBe(1);
});

test("超过共用时长再取会重新请求", async () => {
  await api.myTasks();
  vi.advanceTimersByTime(MY_TASKS_SHARE_MS + 1);
  await api.myTasks();
  expect(gets()).toBe(2);
});

test("退回等修改类请求之后重新取，不用旧结果", async () => {
  await api.myTasks();
  await api.returnTask("confirmation", 1, "不归我");
  await api.myTasks();
  expect(gets()).toBe(2);
});

const briefs = () => calls.filter((c) => c === "GET /api/my-tasks?brief=true").length;

test("左栏、抽屉只要计数：取精简版，多处同时取只发一次", async () => {
  const [a, b] = await Promise.all([api.myTasks({ brief: true }), api.myTasks({ brief: true })]);
  expect(briefs()).toBe(1);
  expect(gets()).toBe(0);
  expect(a).toBe(b);
});

test("同一轮里有完整版请求（我的任务页）时，精简版共用它，不另发", async () => {
  const brief = api.myTasks({ brief: true });      // 侧栏 effect 先执行
  const full = api.myTasks();                       // 页面 effect 同一轮执行
  expect(await brief).toBe(await full);
  expect(gets()).toBe(1);
  expect(briefs()).toBe(0);
});

test("修改类请求之后精简版也重取", async () => {
  await api.myTasks({ brief: true });
  await api.returnTask("confirmation", 1, "不归我");
  await api.myTasks({ brief: true });
  expect(briefs()).toBe(2);
});
