// 六期 D36 团队负载面板：负责人在项目总览页签看到（issue 2007 按 60-v10 从项目列表挪过去）；顾问看不到也不请求接口。只用虚拟人员。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

let auth;
const teamLoad = vi.fn(async () => ({
  normal: { projects: 3, reviews: 3 },
  rows: [
    { name: "专家甲", projects: 0, managing: 0, reviews: 5, pct: 100, over: true },
    { name: "顾问乙", projects: 2, managing: 1, reviews: 0, pct: 67, over: false },
  ],
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => auth }));
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    projects: async () => [],
    teamLoad,
    portfolio: async () => [{ code: "BANK-A", product_name: "差距分析", tier: "standard", retention_state: "active", deleted: false, is_member: true, radar: [] }],
    earlyStarts: async () => [],
    kbTradeoffs: async () => [],
    kbLine: () => new Promise(() => {}),
  },
}));
const { default: Projects, PortfolioPage } = await import("../pages/Projects.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; teamLoad.mockClear(); });
const render = async (url = "/projects", Page = Projects) => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[url]}><Page /></MemoryRouter>); });
};

test("负责人在项目总览页签看到团队负载：估算口径、超常值标红并给分派建议；项目列表不再显示", async () => {
  auth = { user: { username: "lead1", roles: ["consultant", "project_lead"] } };
  await render();
  expect(el.querySelector('[aria-label="团队负载"]')).toBeNull();
  act(() => root.unmount()); el.remove();
  await render("/portfolio", PortfolioPage);   // issue 2071：项目总览单独一页
  const panel = el.querySelector('[aria-label="团队负载"]');
  expect(panel).not.toBeNull();
  expect(panel.textContent).toContain("按平台内记录估算，以本人确认数为准");
  expect(panel.textContent).toContain("本周审阅 5 份（超常值）");
  expect(panel.textContent).toContain("项目 2（任项目经理 1）");
  expect(panel.textContent).toContain("专家甲超过常值");
  const bars = [...panel.querySelectorAll('[role="meter"] > i')];
  expect(bars.map((b) => b.style.getPropertyValue("--w"))).toEqual(["100", "67"]);
  expect(bars[0].className).toContain("bg-r");
  expect(panel.querySelector("h3").textContent).toBe("团队负载（本周）");   // issue 2583：v10.2 版面签名
  expect(panel.querySelectorAll('[data-ch="hbar"] [role="meter"]')).toHaveLength(2);
});

test("顾问看不到团队负载，也不请求接口", async () => {
  auth = { user: { username: "c1", roles: ["consultant"] } };
  await render();
  expect(el.querySelector('[aria-label="团队负载"]')).toBeNull();
  expect(teamLoad).not.toHaveBeenCalled();
});
