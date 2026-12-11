// 六期 #1234 K2 ②：确认低置信标签（待挂载池汇总卡）在单卡处理页里逐条挂，挂完回我的任务。接口一律打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "u1", roles: ["knowledge_admin"] } }) }));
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
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const btns = (c, text) => [...c.querySelectorAll("button")].filter((b) => b.textContent.startsWith(text));

const entry = (id, cands) => ({ version_id: id, doc_id: `KB-SOC-${id}`, product: "SOC", title: `值班交接示范${id}`, candidates: cands });

test("确认低置信标签：卡里列出 Agent 候选控制项，逐条挂上，挂完回我的任务", async () => {
  let left = [entry(11, ["SOC.IR.03", "SOC.OPS.01"]), entry(12, ["SOC.OPS.02"])];
  stub.kbLinkPool = vi.fn(async () => ({ pool: { count: left.length, oldest: "2026-12-01T00:00:00" }, cards: [], entries: left }));
  stub.kbLinkPoolItem = vi.fn(async (id) => { left = left.filter((e) => e.version_id !== id); return {}; });
  const c = await render("/kb/card/low");
  expect(c.textContent).toContain("确认低置信标签");
  expect(c.textContent).toContain("KB-SOC-11");
  expect([...c.querySelectorAll("select option")].map((o) => o.textContent)).toContain("SOC.OPS.01");
  expect(c.querySelector("a[href^='/kb/gaps']")).toBeNull();
  await act(async () => btns(c, "挂上")[0].click());
  await tick();
  expect(stub.kbLinkPoolItem).toHaveBeenCalledWith(11, ["SOC.IR.03"]);
  expect(c.textContent).not.toContain("KB-SOC-11");
  await act(async () => btns(c, "挂上")[0].click());
  await tick();
  expect(c.textContent).toContain("已收 1 张");
});

test("确认低置信标签：池已空时说明已处理", async () => {
  stub.kbLinkPool = vi.fn(async () => ({ pool: { count: 0, oldest: null }, cards: [], entries: [] }));
  const c = await render("/kb/card/low");
  expect(c.textContent).toContain("已处理");
});
