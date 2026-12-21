// 六期 issue 1898（总成附录 C 动作表“各工序页 · 让 Agent 起草”前置 = 依据齐；F.10 AC-draft-basis-01～03）：
// 依据不齐（本交付件有“无知识”章节、业务负责人未选“不等，按勉强写”）→ 按钮置灰、悬停写缺什么、旁边“→ 去补齐”按角色分流；依据齐照常。
// 依据取后端 kb-precheck（唯一数据源 2.12），前端只按交付件筛章节。接口打桩，只用虚拟客户 BANK-A。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
let me = { roles: ["consultant"] };
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: me }) }));
const { AgentButton } = await import("./ModelDown.jsx");
const { draftBasis, useDraftBasis } = await import("./draftBasis.js");
const { SlidesQa } = await import("./SlidesPage.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) { act(() => root.unmount()); el.remove(); root = null; } for (const k in stub) delete stub[k]; me = { roles: ["consultant"] }; });
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  await tick();
  return el;
}
const PRE = (over = {}) => ({
  defined: true, product: "dsg", need_by: "2027-01-10",
  chapters: [{ chapter: "dsg.D4.ch3", status: "blocked" }, { chapter: "dsg.D4.ch5", status: "weak" }, { chapter: "dsg.D5.ch1", status: "writable" }],
  gaps: [{ id: 41, chapters: ["dsg.D4.ch3"], pushed: true, route: "solicit", state: "open", layer: "实践层" }],
  ...over,
});
const up = () => { stub.modelStatus = () => Promise.resolve({ unavailable: false, queued: 0 }); };
const btn = (t) => [...el.querySelectorAll("button")].find((b) => b.textContent.includes(t));
function Probe({ dcode }) {
  const basis = useDraftBasis("BANK-A", dcode);
  return <AgentButton className="u-btn" basis={basis}>让 Agent 起草</AgentButton>;
}

test("draftBasis：只看本交付件的无知识章节；短板不拦；业务负责人选“不等”即放行；未定义不拦", () => {
  const b = draftBasis(PRE(), "D4");
  expect(b.ok).toBe(false);
  expect(b.missing).toEqual(["差距分析报告 · 第 3 章"]);
  expect(b.card.gapId).toBe(41);
  expect(draftBasis(PRE(), "D5").ok).toBe(true);
  expect(draftBasis(PRE({ decision: { state: "decided", choice: "go" } }), "D4").ok).toBe(true);
  expect(draftBasis(PRE({ decision: { state: "decided", choice: "wait" } }), "D4").ok).toBe(false);
  expect(draftBasis({ defined: false }, "D4").ok).toBe(true);
  expect(draftBasis(null, "D4").ok).toBe(true);
});

test("AC-draft-basis-01 依据不齐：置灰，悬停写缺什么，顾问的“→ 去补齐”去投料箱预填缺口", async () => {
  up(); stub.kbPrecheck = () => Promise.resolve(PRE());
  await render(<Probe dcode="D4" />);
  const b = btn("让 Agent 起草");
  expect(b.disabled).toBe(true);
  expect(b.title).toBe("依据不齐：缺 差距分析报告 · 第 3 章 的知识，补齐后再起草");
  const a = el.querySelector('[aria-label="去补齐"] a');
  expect(a.textContent).toBe("→ 去补齐");
  expect(a.getAttribute("href")).toBe("/kb/intake?gap=41");
});

test("AC-draft-basis-02 知识专家看同一缺口：“→ 去补齐”去缺口与补齐那一条", async () => {
  me = { roles: ["knowledge_expert"] };
  up(); stub.kbPrecheck = () => Promise.resolve(PRE());
  await render(<Probe dcode="D4" />);
  expect(el.querySelector('[aria-label="去补齐"] a').getAttribute("href")).toBe("/kb/gaps?gap=41&scope=all");
});

test("AC-draft-basis-03 依据齐 / 预检取不到：照常可点，不出“去补齐”", async () => {
  up(); stub.kbPrecheck = () => Promise.resolve(PRE());
  await render(<Probe dcode="D5" />);
  expect(btn("让 Agent 起草").disabled).toBe(false);
  expect(el.querySelector('[aria-label="去补齐"] a')).toBeNull();
  act(() => root.unmount()); el.remove(); root = null;
  stub.kbPrecheck = () => Promise.reject(new Error("x"));
  await render(<Probe dcode="D4" />);
  expect(btn("让 Agent 起草").disabled).toBe(false);
});

test("工序页接入：方案评审预判问答按 D5 判依据，D5 有无知识章节时置灰", async () => {
  up(); stub.kbPrecheck = () => Promise.resolve(PRE({ chapters: [{ chapter: "dsg.D5.ch2", status: "blocked" }], gaps: [] }));
  await render(<SlidesQa code="BANK-A" stage="review" title="方案评审材料" />);
  const b = btn("Agent 起草预判问答");
  expect(b.disabled).toBe(true);
  expect(b.title).toContain("目标方案");
  expect(el.querySelector('[aria-label="去补齐"] a').getAttribute("href")).toContain("/kb/intake?topic=");
});
