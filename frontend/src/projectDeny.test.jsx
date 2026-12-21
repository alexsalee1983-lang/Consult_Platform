// 六期 issue 1949：路由权限三方对账的前端一侧（红线 6：非项目成员看不到项目，返回 404）。
// 非成员打开项目栏、驾驶舱、交付管理 / 交付设置、各工序页（全部取数 404 的桩），都必须落到同一个出口
// “项目不存在或你不是成员 · 回我的项目”，左栏收起项目栏（不展示该代号的工序树）。新加的工序段自动纳入（STEP_SEGS）。
// 后端一侧（438 条项目接口对“存在 / 不存在”的项目响应一致）见 backend/tests/test_route_reconcile.py。只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.mock("./api.js", async (orig) => {
  const o = await orig();
  // 拒绝先挂一个空 catch：只为不让个别页的“只发不等”预取报未处理拒绝（ProjectRail 的那处记在 issue 1952），调用方 await 照样拿到 404
  const gone = () => { const r = Promise.reject(new o.ApiError(404, "项目不存在")); r.catch(() => {}); return r; };
  const me = async () => ({ username: "u-out", display_name: "虚拟用户", roles: ["consultant"], csrf_token: "t" });
  return { ...o, api: new Proxy({}, { get: (_, k) => (k === "me" ? me : gone) }) };
});
const { default: App, STEP_SEGS } = await import("./App.jsx");
const { AuthProvider } = await import("./auth.jsx");
const { LEGACY_SEGS } = await import("./onsiteLegacy.js");
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);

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
const GONE_TEXT = "项目不存在或你不是成员 · 回我的项目";
const settled = (c) => vi.waitFor(() => expect(c.querySelector(GONE)).not.toBeNull(), { timeout: 4000, interval: 20 });

// 对账发现的不一致（issue 1952）：修好后这里的 test.fails 会变红，提醒把该段从清单删掉
const KNOWN_GAPS = ["n1-mat", "n3-slides", "n4-slides", "n5-slides", "strict"];
// 旧调研地址只做兼容跳转（落到现场调研，已在下面覆盖），不单列
const SEGS = ["", "deliverables", ...STEP_SEGS.filter((s) => !LEGACY_SEGS.includes(s))];

test("对账清单覆盖驾驶舱、交付件入口、交付管理四页签、交付设置、严格保护与工序页", () => {
  for (const s of ["", "deliverables", "docs", "plan", "change", "exc", "settings", "strict", "p0-facts", "n2-run", "n5-close"]) expect(SEGS).toContain(s);
  expect(KNOWN_GAPS.every((s) => SEGS.includes(s))).toBe(true);
});

test.each(SEGS.filter((s) => !KNOWN_GAPS.includes(s)))("非成员打开项目页 /%s：统一 404 出口，左栏不出项目栏", async (seg) => {
  const c = await open(seg);
  await settled(c);
  const box = c.querySelector(GONE);
  expect(box.textContent.replace(/\s+/g, " ").trim()).toBe(GONE_TEXT);
  expect(box.querySelector("a").getAttribute("href")).toBe("/projects");
  await vi.waitFor(() => expect(c.querySelector('[aria-label="项目导航"]')).toBeNull(), { timeout: 2000 });
  expect(c.querySelector('[aria-label="严格保护提示"]')).toBeNull();   // 取不到项目不显示严格档提示条
  expect(c.querySelectorAll(GONE)).toHaveLength(1);
});

test.fails.each(KNOWN_GAPS)("issue 1952 待修：/%s 未走统一 404 出口", async (seg) => {
  await settled(await open(seg));
});
