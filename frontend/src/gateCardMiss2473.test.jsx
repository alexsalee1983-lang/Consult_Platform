// issue 2473（总成 2.11、附录 C 驾驶舱“放行”行）：前置不满足的按钮置灰，悬停说明缺什么、去哪补，并带链接。
// 驾驶舱关口卡：项目经理看到的“放行”置灰时，缺项逐条列出并带“去处理”链接（指向该条件的补齐处）；非项目经理不渲染“放行”。只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};
vi.mock("./api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => (stub[k] || (() => new Promise(() => {})))(...a) }),
}));
const { default: GateCard } = await import("./components/GateCard.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function mount(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  await flush();
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = null; for (const k in stub) delete stub[k]; });

const G0 = {
  released: null,
  checks: [
    { key: "facts", label: "项目事实已确认", met: true },
    { key: "members", label: "关键人员已登记", met: false, to: "p0-facts?tab=people", to_label: "去登记" },
    { key: "plan", label: "计划已排", met: false, to: "p0-plan" },
  ],
};
const setup = (actions) => {
  stub.gate0 = () => Promise.resolve(G0);
  stub.gates = () => Promise.resolve({ gates: [], allowed_actions: actions });
};

test("项目经理：放行置灰，悬停写缺什么与去哪补，缺项逐条带链接", async () => {
  setup(["edit_map"]);
  const c = await mount(<GateCard code="BANK-A" />);
  const btn = [...c.querySelectorAll("button")].find((b) => b.textContent === "放行");
  expect(btn.disabled).toBe(true);
  expect(btn.title).toContain("关键人员已登记");
  expect(btn.title).toContain("去哪补");
  const box = c.querySelector("[aria-label=放行缺项]");
  const links = [...box.querySelectorAll("a")];
  expect(links.map((a) => a.textContent)).toEqual(["→ 去登记", "→ 去处理"]);
  expect(links[0].getAttribute("href")).toBe("/project/BANK-A/p0-facts?tab=people");
  expect(links[1].getAttribute("href")).toBe("/project/BANK-A/p0-plan");
  expect(box.textContent).not.toContain("项目事实已确认");
});

test("非项目经理：不渲染放行，也不列放行缺项", async () => {
  setup([]);
  const c = await mount(<GateCard code="BANK-A" />);
  expect([...c.querySelectorAll("button")].some((b) => b.textContent.includes("放行"))).toBe(false);
  expect(c.querySelector("[aria-label=放行缺项]")).toBe(null);
});
