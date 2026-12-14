// 六期 A186（issue 1428）：顶部全局图标条（54-v4 P08）与“来自… ｜处理完回到… ←”统一回跳。接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const me = { username: "u1", roles: ["consultant"], managesProjects: true };
vi.mock("../api.js", async (orig) => ({ ...(await orig()), api: new Proxy({}, { get: () => () => new Promise(() => {}) }) }));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ status: "ok", user: me }) }));
const { default: FromBack, useDoneBack } = await import("./FromBack.jsx");
const { default: TopIcons } = await import("./TopIcons.jsx");
const { default: RelLink } = await import("./RelLink.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el, nav;
function Where() { const l = useLocation(); nav = useNavigate(); return <i data-testid="where">{l.pathname + l.search}</i>; }
function Done() { const done = useDoneBack(); return <button type="button" onClick={() => done({ notice: "已收 1 张" })}>办完</button>; }
function Notice() { return <p>{useLocation().state?.notice || ""}</p>; }
async function render(entries, index = entries.length - 1) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={entries} initialIndex={index}><TopIcons /><FromBack /><Where /><Routes>
      <Route path="/my-tasks" element={<Notice />} />
      <Route path="/project/:code" element={<RelLink to="/kb/gaps">缺口与补齐</RelLink>} />
      <Route path="/kb/*" element={<Done />} />
    </Routes></MemoryRouter>);
  });
  return el;
}
const where = () => el.querySelector('[data-testid="where"]').textContent;
afterEach(() => { act(() => root.unmount()); el.remove(); sessionStorage.clear(); me.roles = ["consultant"]; });

test("54-v4 P08：项目经理顶部图标条有任务 / 项目 / 知识，无系统；点组名去第一项，悬停菜单列该组入口", async () => {
  const c = await render(["/my-tasks"]);
  const bar = c.querySelector('nav[aria-label="全局图标条"]');
  expect([...bar.querySelectorAll(".tb-g")].map((g) => g.dataset.tb)).toEqual(["任务", "项目", "知识"]);
  expect(bar.querySelector('[data-tb="系统"]')).toBeNull();
  expect(bar.querySelector('[data-tb="知识"] > a').getAttribute("href")).toBe("/kb/panorama");
  expect([...bar.querySelectorAll('[data-tb="知识"] [role="menuitem"]')].map((a) => a.textContent)).toEqual(["知识全景", "健康总览", "投料箱"]);
});

test("54-v4 P08：业务负责人顶部图标条含系统菜单", async () => {
  me.roles = ["project_lead"];
  const c = await render(["/my-tasks"]);
  expect([...c.querySelectorAll('[data-tb="系统"] [role="menuitem"]')].map((a) => a.textContent)).toEqual(["指标看板", "质量事件"]);
});

test("跨页关联链接自动带来源，目标页显示“来自… ｜处理完回到… ←”", async () => {
  const c = await render(["/project/BANK-A"]);
  const a = c.querySelector("a.rel");
  expect(a.getAttribute("href")).toBe("/kb/gaps");   // 链接地址不变，来源经路由 state 带
  await act(async () => { a.click(); });
  const bar = c.querySelector('[aria-label="来源回跳"]');
  expect(bar.textContent).toContain("来自：BANK-A › 驾驶舱｜处理完回到");
  expect(bar.querySelector("a").getAttribute("href")).toBe("/project/BANK-A");
});

test("办完 replace 回来源并带提示；后退不回已办页", async () => {
  const c = await render(["/my-tasks", "/kb/card/signoff?card=1&from=tasks"]);
  expect(c.querySelector('[aria-label="来源回跳"]').textContent).toContain("来自：我的任务");
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "办完").click(); });
  expect(where()).toBe("/my-tasks");
  expect(c.textContent).toContain("已收 1 张");
  await act(async () => { nav(-1); });
  expect(where()).not.toContain("/kb/card/signoff");
});

test("来源是站外地址不认，不显示回跳", async () => {
  const c = await render(["/kb/gaps?from=%2F%2Fevil.invalid"]);
  expect(c.querySelector('[aria-label="来源回跳"]')).toBeNull();
});
