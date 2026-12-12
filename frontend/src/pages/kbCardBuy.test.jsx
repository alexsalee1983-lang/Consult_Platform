// #1234 K2 ②：决定采购卡（54-v4 K_MD.buy）——负责人卡内同意采购 / 暂不采购，办完回我的任务；非负责人只读。
// 接口一律打桩，只用虚拟编号。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["project_lead"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "u1", roles } }) }));
const { default: KbCard } = await import("./KbCard.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const Tasks = () => <div>我的任务页 {useLocation().state?.notice}</div>;
async function render(path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[path]}><Routes>
      <Route path="/my-tasks" element={<Tasks />} />
      <Route path="/kb/card/:kind" element={<KbCard />} />
    </Routes></MemoryRouter>);
  });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["project_lead"]; });
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent === text);
const CARDS = { cards: [
  { ref_id: 7, title: "决定采购 · GB/T 99901-2091 原件", gap_key: "GB/T 99901-2091", attempts: 3, demand: 2,
    need_by: "2091-01-20", impact: "不买：依据层该条款只能引用摘录；买：上传原件后自动审核发布" },
  { ref_id: 8, title: "决定采购 · GB/T 99903-2091 原件", gap_key: "GB/T 99903-2091", attempts: 3, demand: 0, need_by: null, impact: "x" }] };

test("决定采购：只显示这一张，写明买与不买的影响，同意采购后回我的任务", async () => {
  stub.kbPurchase = vi.fn(async () => CARDS);
  stub.kbDecidePurchase = vi.fn(async () => ({}));
  const c = await render("/kb/card/buy?ref=7");
  expect(c.textContent).toContain("GB/T 99901-2091");
  expect(c.textContent).not.toContain("GB/T 99903-2091");
  expect(c.textContent).toContain("采集机已试 3 次拿不到原件");
  expect(c.textContent).toContain("只能引用摘录");
  expect(c.textContent).toContain("2 个项目要用");
  await act(async () => btn(c, "同意采购").click());
  expect(stub.kbDecidePurchase).toHaveBeenCalledWith(7, "buy");
  expect(c.textContent).toContain("我的任务页 已收 1 张");
});

test("决定采购：暂不采购也记决定", async () => {
  stub.kbPurchase = vi.fn(async () => CARDS);
  stub.kbDecidePurchase = vi.fn(async () => ({}));
  const c = await render("/kb/card/buy?ref=8");
  await act(async () => btn(c, "暂不采购").click());
  expect(stub.kbDecidePurchase).toHaveBeenCalledWith(8, "skip");
});

test("决定采购：非负责人只读", async () => {
  roles = ["knowledge_admin"];
  stub.kbPurchase = vi.fn(async () => CARDS);
  const c = await render("/kb/card/buy?ref=7");
  expect(btn(c, "同意采购")).toBeUndefined();
  expect(c.textContent).toContain("由咨询业务负责人处理");
});
