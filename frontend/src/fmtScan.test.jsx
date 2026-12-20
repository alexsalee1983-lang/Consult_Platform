// 六期 issue 1755（总成附录 F.9）：渲染后的界面文本不得出现 N/A、null、undefined、NaN；源码也不写死 N/A。只用虚拟客户。
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("./api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("./auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["consultant"] } }),
}));
const { default: PageTodo } = await import("./components/PageTodo.jsx");
const { default: Projects } = await import("./pages/Projects.jsx");
const { default: Time } = await import("./components/Time.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
async function render(node, path = "/project/BANK-A/n3-report") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><Routes><Route path="*" element={node} /></Routes></MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); for (const k of Object.keys(stub)) delete stub[k]; });

const BAD = /\b(N\/A|null|undefined|NaN)\b/;
const clean = (c) => {
  const text = c.textContent + [...c.querySelectorAll("[title]")].map((x) => x.title).join(" ");
  expect(text).not.toMatch(BAD);
};

test("时间组件：空、坏值写“—”，不出现 null / undefined / NaN", async () => {
  const c = await render(<div><Time at={null} /><Time at={undefined} /><Time at="undefined" /><Time at="2026-12-14T02:00:00Z" /></div>);
  clean(c);
  expect(c.textContent).toContain("—");
  expect(c.querySelector("time[title]").title).toBe("2026-12-14 10:00 北京时间");
});

test("待你处理卡片：截止日缺省、字段为空时不出现坏词；有截止日写“MM-DD（…）”", async () => {
  stub.myTasks = () => Promise.resolve({ tasks: [
    { kind: "selfeval", ref_id: 1, title: "自检 现状评估报告", link: "/project/BANK-A/n3-report", project_code: "BANK-A", group: "material", action: "去处理", due: null, overdue: false },
    { kind: "selfeval", ref_id: 2, title: "补访谈记录", link: "/project/BANK-A/n3-report", project_code: "BANK-A", group: "material", action: "去处理", due: "2026-01-02", overdue: true },
  ] });
  const c = await render(<PageTodo code="BANK-A" seg="n3-report" />);
  clean(c);
  expect(c.textContent).toMatch(/01-02（逾期 \d+ 天）/);
});

test("我的项目：字段为空的虚拟项目不出现坏词", async () => {
  stub.projects = async () => [{ code: "BANK-A", service: "安全运营中心建设", industry: null, tier: "standard", phase: null, phase_name: null,
    week: null, total_weeks: null, next_milestone: null, posture_score: null, open_confirmations: 0, retention_state: "active", deliverables: [], confirmations: [] }];
  const c = await render(<Projects />, "/projects");
  clean(c);
});

test("源码不写死 N/A（空值一律走 fmt.js 的“—”）", () => {
  const root = dirname(fileURLToPath(import.meta.url));
  const hits = [];
  const walk = (d) => readdirSync(d).forEach((f) => {
    const p = join(d, f);
    if (statSync(p).isDirectory()) return walk(p);
    if (/\.(jsx?|tsx?)$/.test(f) && !/\.test\./.test(f) && f !== "fmt.js" && /["'`>]\s*N\/A\s*["'`<]/.test(readFileSync(p, "utf8"))) hits.push(p);
  });
  walk(root);
  expect(hits).toEqual([]);
});
