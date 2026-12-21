// 六期 issue 1952：issue 1949 对账发现的 404 出口不一致——启动材料、三个材料页、严格保护页走统一出口
// “项目不存在或你不是成员 · 回我的项目”；工序页头（工序状态与分工、待你处理）在项目 404 时不显示失败卡；
// 左栏首屏预取驾驶舱聚合 404 时不留未处理的 Promise 拒绝。全部取数 404 的桩，虚拟项目 BANK-A。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterAll, afterEach, beforeAll, expect, test, vi } from "vitest";

vi.mock("./api.js", async (orig) => {
  const o = await orig();
  // 驾驶舱聚合不预挂 catch：用来钉住左栏预取自己处理了拒绝；其余预挂空 catch，调用方 await 照样拿到 404
  const gone = (k) => () => { const r = Promise.reject(new o.ApiError(404, "项目不存在")); if (k !== "cockpit") r.catch(() => {}); return r; };
  const me = async () => ({ username: "u-out", display_name: "虚拟用户", roles: ["consultant"], csrf_token: "t" });
  return { ...o, api: new Proxy({}, { get: (_, k) => (k === "me" ? me : gone(k)) }) };
});
const { default: App } = await import("./App.jsx");
const { AuthProvider } = await import("./auth.jsx");
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);

const unhandled = [];
const onUnhandled = (e) => unhandled.push(e);
beforeAll(() => process.on("unhandledRejection", onUnhandled));
afterAll(() => process.off("unhandledRejection", onUnhandled));
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = null; });
async function open(seg) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[`/project/BANK-A/${seg}`]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
  });
  return el;
}
const GONE = '[aria-label="项目不存在"]';
const flat = (c) => c.textContent.replace(/\s+/g, " ");

test.each(["n1-mat", "n3-slides", "n4-slides", "n5-slides", "strict", "n1-meet", "p0-facts"])("非成员打开 /%s：统一 404 出口，页头不叠失败卡", async (seg) => {
  const c = await open(seg);
  await vi.waitFor(() => expect(c.querySelector(GONE)).not.toBeNull(), { timeout: 4000, interval: 20 });
  await new Promise((r) => setTimeout(r, 100));   // 让页头三路取数与待办都落定
  expect(c.querySelectorAll(GONE)).toHaveLength(1);
  expect(flat(c.querySelector(GONE)).trim()).toBe("项目不存在或你不是成员 · 回我的项目");
  expect(flat(c)).not.toContain("没取到");
  expect(flat(c)).not.toContain("加载失败");
  expect(c.querySelector('[aria-label="页头三格"]')).toBeNull();
});

test("非成员打开驾驶舱首页：左栏预取驾驶舱聚合 404 不留未处理拒绝", async () => {
  const c = await open("");
  await vi.waitFor(() => expect(c.querySelector(GONE)).not.toBeNull(), { timeout: 4000, interval: 20 });
  await new Promise((r) => setTimeout(r, 50));
  expect(unhandled.filter((e) => e?.status === 404)).toHaveLength(0);
});
