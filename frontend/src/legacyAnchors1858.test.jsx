// issue 1858（总成 F.12）：旧锚点 p59-onsite、场次“会后”段跳转，命中记一次埋点，表外旧地址落 404。只用虚拟客户
import { Route, Routes, useLocation } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const SESS = { sessions: [{ id: 3, seq: 3, points_pending: 2 }, { id: 4, seq: 4, points_pending: 0 }] };
vi.mock("./api.js", async (orig) => ({ ...(await orig()), api: new Proxy({ research: { sessions: async () => SESS } }, { get: (t, k) => t[k] || (() => new Promise(() => {})) }) }));
const { StepRoute } = await import("./App.jsx");
const { NotFound } = await import("./auth.jsx");
const { perfBuffer, resetPerf } = await import("./speed.js");
const { mount, unmount } = await import("./testUtils.jsx");
beforeEach(resetPerf);
afterEach(unmount);

function Where() {
  const l = useLocation();
  return <p data-page="where">{l.pathname}{l.search}</p>;
}
async function jump(old) {
  const seg = old.split("?")[0];
  const c = await mount(<Routes><Route path={`/project/:code/${seg}`} element={<StepRoute seg={seg} />} /><Route path="/project/:code/:to" element={<Where />} /></Routes>,
    { path: `/project/BANK-A/${old}` });
  await vi.waitFor(() => expect(c.querySelector('[data-page="where"]')).not.toBeNull(), { timeout: 5000 });
  return c.querySelector('[data-page="where"]').textContent;
}

test("p59-onsite 无页签 → 现场调研总览，命中记一次埋点（页面归一成 :code）", async () => {
  expect(await jump("p59-onsite")).toBe("/project/BANK-A/n2-run?tab=ov");
  expect(perfBuffer()).toEqual([{ page: "/project/:code/p59-onsite", action: "legacy.p59-onsite", ms: 0 }]);
});

test("会后段：有待确认要点 → 收工确认；没有 → 回收按本场来源；场次不在 → 回收", async () => {
  expect(await jump("p59-onsite?tab=sess&s=3&seg=after")).toBe("/project/BANK-A/n2-run?tab=sess&s=3&view=points");
  unmount();
  expect(await jump("p59-onsite?tab=sess&s=4&seg=after")).toBe("/project/BANK-A/n2-run?tab=collect&src=S-04");
  unmount();
  expect(await jump("p59-onsite?tab=sess&s=9&seg=after")).toBe("/project/BANK-A/n2-run?tab=collect");
  expect(perfBuffer().map((r) => r.action)).toEqual(["legacy.seg-after", "legacy.seg-after", "legacy.seg-after"]);
});

test("旧回收地址 n2-back 也只记一次", async () => {
  expect(await jump("n2-back")).toBe("/project/BANK-A/n2-run?tab=collect");
  expect(perfBuffer().filter((r) => r.action.startsWith("legacy.")).map((r) => r.action)).toEqual(["legacy.n2-back"]);
});

test("表外旧地址统一 404，带回首页链接", async () => {
  const c = await mount(<Routes><Route path="/project/:code/p59-onsite" element={<StepRoute seg="p59-onsite" />} /><Route path="*" element={<NotFound />} /></Routes>,
    { path: "/project/BANK-A/p59-board" });
  expect(c.textContent).toContain("找不到这个页面");
  expect([...c.querySelectorAll("a")].some((a) => a.textContent === "回首页")).toBe(true);
  expect(perfBuffer()).toEqual([]);
});
