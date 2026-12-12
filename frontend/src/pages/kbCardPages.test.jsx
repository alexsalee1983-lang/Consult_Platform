// 六期 #1234 K2 ④：单版本审阅、专家认可、槽位认可三处单卡页搬到 /kb/card/version|practice|signoff，
// 旧地址 /kb/review?version=、/kb/bench、/kb/signoff 改跳转（带原查询串）。页面本身打桩，只验路由与权限。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

let roles = ["knowledge_expert"];
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "u1", roles } }),
  RequireKnowledge: ({ children }) => (roles.includes("knowledge_expert") ? children : <div>只有知识专家、知识管理员能使用这个页面</div>) }));
const Fake = (name) => function FakePage() { const l = useLocation(); return <div>{name} {l.pathname}{l.search}</div>; };
vi.mock("./KbReview.jsx", async (orig) => ({ ...(await orig()), default: Fake("单版本审阅页") }));
vi.mock("./ExpertBench.jsx", () => ({ default: Fake("认可页") }));
vi.mock("./KbSignoff.jsx", () => ({ default: Fake("槽位认可页") }));
const { default: KbCard, LegacyKbPage } = await import("./KbCard.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[path]}><Routes>
      <Route path="/kb/review" element={<LegacyKbPage to="version" />} />
      <Route path="/kb/bench" element={<LegacyKbPage to="practice" />} />
      <Route path="/kb/signoff" element={<LegacyKbPage to="signoff" />} />
      <Route path="/kb/card/:kind" element={<KbCard />} />
    </Routes></MemoryRouter>);
  });
  await tick();
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); roles = ["knowledge_expert"]; });

test.each([
  ["/kb/card/version?version=7&tab=recheck", "单版本审阅页 /kb/card/version?version=7&tab=recheck"],
  ["/kb/card/practice?v=8", "认可页 /kb/card/practice?v=8"],
  ["/kb/card/signoff?card=11", "槽位认可页 /kb/card/signoff?card=11"],
])("单卡处理页 %s 直接渲染对应处理视图", async (path, text) => {
  expect((await render(path)).textContent).toContain(text);
});

test.each([
  ["/kb/review?version=7&tab=sample", "单版本审阅页 /kb/card/version?version=7&tab=sample"],
  ["/kb/bench?v=8", "认可页 /kb/card/practice?v=8"],
  ["/kb/bench?view=groups", "认可页 /kb/card/practice?view=groups"],
  ["/kb/signoff?domains=1", "槽位认可页 /kb/card/signoff?domains=1"],
])("旧地址 %s 跳到单卡处理页并带上查询串", async (path, text) => {
  expect((await render(path)).textContent).toContain(text);
});

test("旧审批队列不带 version 也跳到 /kb/card/version（旧页下线）", async () => {
  expect((await render("/kb/review")).textContent).toContain("单版本审阅页 /kb/card/version");
});

test("非知识角色打开单卡处理页看到无权限说明", async () => {
  roles = ["consultant"];
  const c = await render("/kb/card/version?version=7");
  expect(c.textContent).not.toContain("单版本审阅页");
  expect(c.textContent).toContain("只有知识专家、知识管理员能使用这个页面");
});
