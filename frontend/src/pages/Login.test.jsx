// 六期 A179（设计稿 55-v3 B）：登录页品牌版——主标语、副标语、三个短标签、Logo 描画、节点网络；减少动效直接显示终态；表单不变
// 结构守卫（A196 #1440 核对）：theme.css 减少动效样式断言，其余用例是渲染断言；按源码文本断言是有意的，行为测试替代不了。
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = { health: async () => ({ status: "ok" }) };
vi.mock("../api.js", async (orig) => ({ ...(await orig()), api: { health: () => stub.health() } }));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ status: "anon", user: null, login: async () => {} }) }));
const { default: Login, buildNet } = await import("./Login.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(reduce = false) {
  vi.stubGlobal("matchMedia", (q) => ({ matches: reduce && q.includes("reduce"), media: q, addEventListener() {}, removeEventListener() {} }));
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><Login /></MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); vi.unstubAllGlobals(); });

test("A179 登录页：一句主标语、一行副标语、三个短标签、Logo 与字标", async () => {
  const c = await render();
  expect(c.querySelector("h1").textContent).toBe("让每一份咨询交付件都有据可依");
  expect(c.querySelector(".lg-sub").textContent).toBe("Agent 起草，顾问把关，判断回链条款原文。");
  expect([...c.querySelectorAll(".lg-tags li")].map((li) => li.textContent)).toEqual(["依据可追溯", "顾问把关", "资料不出内网"]);
  expect(c.querySelector(".lg-lock .wm").textContent).toBe("安全咨询Agent平台");
  expect(c.textContent).toContain("平台运行正常");
  expect(c.textContent).toContain("不构成任何资质结论");
  expect(c.textContent).not.toMatch(/测评结论|认证通过|密评结论/);
});

test("A179 默认播动效：Logo 逐笔描画、节点网络、焦点光晕所在的卡片", async () => {
  const c = await render(false);
  const main = c.querySelector("main.login-b");
  expect(main.classList.contains("still")).toBe(false);
  expect(c.querySelector(".lg-lock svg.mark-anim")).not.toBeNull();
  expect(c.querySelectorAll(".login-net circle").length).toBe(34);
  expect(c.querySelectorAll(".login-net line").length).toBeGreaterThan(0);
  expect(c.querySelector(".login-net").getAttribute("aria-hidden")).toBe("true");
  expect(c.querySelector("form.lg-card")).not.toBeNull();
});

test("A179 减少动效：不描画、加 still 类，Logo 直接是终态（两笔 + 信标点都在）", async () => {
  const c = await render(true);
  expect(c.querySelector("main.login-b").classList.contains("still")).toBe(true);
  const svg = c.querySelector(".lg-lock svg");
  expect(svg.classList.contains("mark-anim")).toBe(false);
  expect(svg.querySelectorAll("path")).toHaveLength(2);
  expect(svg.querySelector("circle.logo-dot")).not.toBeNull();
});

test("A179 theme.css：系统减少动效时登录页动画全部关闭", async () => {
  const css = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "..", "theme.css"), "utf8");
  expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\) \{ \.login-b, \.login-b \*, \.login-b::after \{ animation: none !important;/);
  expect(css).toMatch(/\.login-b\.still, \.login-b\.still \*/);
});

test("A179 表单不变：账号、口令、动态码三项都填才能点登录；接口未就绪时不显示运行正常", async () => {
  stub.health = () => new Promise(() => {});
  const c = await render();
  const labels = [...c.querySelectorAll("label.field > span")].map((s) => s.textContent);
  expect(labels).toEqual(["账号", "口令", "动态码（认证器中的 6 位数字）"]);
  const btn = c.querySelector("button[type=submit]");
  expect(btn.textContent).toBe("登录");
  expect(btn.disabled).toBe(true);
  expect(c.textContent).not.toContain("平台运行正常");
});

test("A179 节点网络固定种子，每次一样，只连近处节点", () => {
  const a = buildNet(), b = buildNet();
  expect(a).toEqual(b);
  expect(a.lines.every((l) => l.o > 0 && l.o <= 0.5)).toBe(true);
});
