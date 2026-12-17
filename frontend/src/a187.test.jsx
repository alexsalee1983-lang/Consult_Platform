// 六期 A187：状态进地址——登录前的完整地址（?query#hash）登录后还原、#锚点滚动生效、面包屑认深度档专有段、
// 结构守卫（A196 #1440 核对）：末条约定断言（push/replace 写法与模块约定文档），其余用例是渲染断言；按源码文本断言是有意的，行为测试替代不了。
// 页签切换 push / 筛选 replace 的约定。接口打桩，只用虚拟数据。
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.mock("./api.js", async (orig) => ({
  ...(await orig()),
  api: {
    me: async () => { throw new Error("401"); },
    health: async () => ({ status: "ok", login_totp_disabled: true }),
    login: async () => ({ username: "u1", display_name: "顾问甲", roles: ["consultant"], csrf_token: "t" }),
  },
}));
const { AuthProvider, RequireAuth, useAuth } = await import("./auth.jsx");
const { default: Login } = await import("./pages/Login.jsx");
const { useHashScroll, anchorId } = await import("./hashScroll.js");
const { crumbs } = await import("./nav.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const here = dirname(fileURLToPath(import.meta.url));
let root, el, auth;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = auth = undefined; vi.useRealTimers(); vi.restoreAllMocks(); });
const mount = async (ui) => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(ui); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
};
function Where() { const l = useLocation(); return <div data-testid="where">{l.pathname + l.search + l.hash}</div>; }
function Grab() { auth = useAuth(); return null; }

test("未登录打开深链：登录后回到原地址，?query 与 #hash 都在", async () => {
  vi.stubGlobal("matchMedia", (q) => ({ matches: q.includes("reduce"), media: q, addEventListener() {}, removeEventListener() {} }));
  const deep = "/kb/panorama?view=product&product=SOC&mode=asof&as_of=2026-12-01#client-requests";
  await mount(
    <MemoryRouter initialEntries={[deep]}>
      <AuthProvider><Grab />
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="*" element={<RequireAuth><Where /></RequireAuth>} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
  expect(el.querySelector("[data-testid=where]")).toBeNull();   // 先到登录页
  await act(async () => { await auth.login("u1", "x", ""); });
  expect(el.querySelector("[data-testid=where]").textContent).toBe(deep);
  vi.unstubAllGlobals();
});

test("#锚点：目标区块晚渲染也能滚到；无 hash 不滚；hash 解码", async () => {
  vi.useFakeTimers();
  const spy = vi.fn();
  Element.prototype.scrollIntoView = spy;
  function Page() {
    useHashScroll();
    return null;
  }
  el = document.body.appendChild(document.createElement("div"));
  act(() => { root = createRoot(el); root.render(<MemoryRouter initialEntries={["/project/BANK-A/exc#client-requests"]}><Page /></MemoryRouter>); });
  expect(spy).not.toHaveBeenCalled();
  const late = document.body.appendChild(document.createElement("section"));
  late.id = "client-requests";
  act(() => { vi.advanceTimersByTime(150); });
  expect(spy).toHaveBeenCalledTimes(1);
  expect(spy.mock.instances[0]).toBe(late);
  late.remove();
  expect(anchorId("")).toBe("");
  expect(anchorId("#%E5%AE%A2%E6%88%B7")).toBe("客户");
});

test("面包屑：深度档专有段（月度例会）显示节点名，不回落成驾驶舱；A237 技术验证是现场调研页签", () => {
  expect(crumbs("/project/BANK-A/n2-run").at(-1)).toEqual({ label: "调研 › 现场调研", to: "/project/BANK-A/n2-run" });
  expect(crumbs("/project/BANK-A/mm").at(-1)).toEqual({ label: "月度例会 › 例会", to: "/project/BANK-A/mm" });
});

test("约定：切页签 push、改筛选 replace（useTab、规则与阈值页签、缺口类别不再 replace）；模块约定写明", () => {
  const src = (p) => readFileSync(join(here, p), "utf-8");
  const useTab = src("pages/StepPages2.jsx").match(/export function useTab[\s\S]*?\n}\n/)[0];
  expect(useTab).not.toContain("replace: true");
  expect(src("pages/SettingsRules.jsx")).not.toMatch(/q\.set\("tab", k\); setParams\(q, \{ replace: true \}\)/);
  expect(src("pages/KbGaps.jsx")).toContain('update("kind", k.id, true)');
  expect(src("pages/KbPanorama.jsx")).not.toMatch(/useState\("(now|ontology)"\)/);
  // 知识全景下钻链接（域、控制项、条目）保留视图与筛选：经 useHref 合并当前地址，不再用只拼下钻键的模块级 href
  expect(src("pages/KbPanorama.jsx")).toMatch(/function useHref\(\)/);
  expect(src("pages/KbPanorama.jsx")).not.toMatch(/^const href = /m);
  expect(readFileSync(join(here, "../../docs/模块约定.md"), "utf-8")).toMatch(/切页签.*push.*改筛选.*replace/);
});
