// #1874（总成附录 F.10 续第五批）：6.8 与项目交付的对接里前端可判的用例（AC-kdeliv）。只用虚拟客户 BANK-A。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: () => () => new Promise(() => {}) }),
}));
const { default: KbReadiness } = await import("../components/KbReadiness.jsx");
const { default: UpdateBadge } = await import("../components/UpdateBadge.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function mount(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = null; });

// BANK-A 制度包第 4 章（6.8 第 7 条同一缺口）：实践层勉强 · 不可信（待认可）
const PRE = {
  defined: true, product: "SOC", need_by: "2027-01-20",
  chapters: [{ chapter: "SOC.D4.ch4", status: "weak" }, { chapter: "SOC.D4.ch1", status: "writable" }],
  gaps: [{ id: 41, key: "g41", chapters: ["SOC.D4.ch4"], pushed: true, route: "extract", state: "open",
    status: "weak", reason: "untrusted", need_by: "2027-01-20" }],
};
const fillHref = (c) => c.querySelector('[aria-label="需要你动手的补齐"] a')?.getAttribute("href");

test("AC-kdeliv-01：准备度卡“去补齐”按角色分流——项目成员去投料箱预填缺口，知识专家 / 知识管理员去缺口与补齐那一条", async () => {
  let c = await mount(<KbReadiness code="BANK-A" pre={PRE} user={{ roles: ["consultant"] }} />);
  expect(fillHref(c)).toBe("/kb/intake?gap=41");
  for (const role of ["knowledge_expert", "knowledge_admin"]) {
    act(() => root.unmount()); el.remove();
    c = await mount(<KbReadiness code="BANK-A" pre={PRE} user={{ roles: [role] }} />);
    expect(fillHref(c)).toBe("/kb/gaps?gap=41&scope=all");
  }
  expect(c.textContent).not.toMatch(/undefined|NaN|null/);
});

test("AC-kdeliv-04：工作台“知识有更新 · 重写本章”与“有新版”“依据已换版”共用一个角标（琥珀点 + 文字按钮），点了才动作", async () => {
  const onClick = vi.fn();
  const c = await mount(<UpdateBadge label="知识有更新 · 重写本章" title="写本章时知识不能写或勉强，现在已补齐为可写" onClick={onClick} />);
  const b = c.querySelector("button");
  expect(b.textContent.trim()).toBe("知识有更新 · 重写本章");
  expect(b.querySelector(".dot.a")).not.toBeNull();
  expect(b.getAttribute("style")).toBeNull();                 // 颜色只走主题令牌类名，不写行内色
  expect(onClick).not.toHaveBeenCalled();
  await act(async () => { b.click(); });
  expect(onClick).toHaveBeenCalledTimes(1);
});

test("AC-kdeliv-03：依据换版（6.7）在工作台走同一个角标组件“依据已换版 · 看勘误”", async () => {
  const onClick = vi.fn();
  const c = await mount(<UpdateBadge label="依据已换版 · 看勘误" title="引用的依据已换版" onClick={onClick} />);
  const b = c.querySelector("button");
  expect(b.textContent.trim()).toBe("依据已换版 · 看勘误");
  expect(b.querySelector(".dot.a")).not.toBeNull();
  await act(async () => { b.click(); });
  expect(onClick).toHaveBeenCalledTimes(1);
});
