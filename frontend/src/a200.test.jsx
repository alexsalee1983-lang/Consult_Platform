// 六期 A200（issue 1444）：列表页保存视图、批量操作、密度切换；抽屉焦点管理；1366×768 无横向滚动；打印浅色版。
// 结构守卫（A196 #1440 核对）：theme.css 样式断言，其余用例是渲染断言；按源码文本断言是有意的，行为测试替代不了。
// 接口打桩，只用虚拟账号。
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("./api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("./auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "admin1", roles: ["sys_admin"] } }),
}));
const confirm = vi.fn(async () => true);
vi.mock("./components/ConfirmDialog.jsx", async (orig) => ({ ...(await orig()), askConfirm: (...a) => confirm(...a) }));

const { ListBar } = await import("./components/ListTools.jsx");
const { default: Drawer } = await import("./components/Drawer.jsx");
const { default: Users } = await import("./pages/Users.jsx");
const { default: Audit } = await import("./pages/Audit.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);   // Node 自带的 localStorage 未启用，用 jsdom 的
const here = dirname(fileURLToPath(import.meta.url));
let root, el;
beforeEach(() => { localStorage.clear(); delete document.documentElement.dataset.density; });
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; for (const k in stub) delete stub[k]; confirm.mockClear(); });
async function mount(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
function Where() { const l = useLocation(); return <div data-testid="where">{l.search}</div>; }
const where = () => decodeURIComponent(el.querySelector("[data-testid=where]").textContent);
const btn = (text) => [...el.querySelectorAll("button")].find((b) => b.textContent === text);
const change = (node, value) => {
  const proto = node.tagName === "SELECT" ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value").set.call(node, value);
  node.dispatchEvent(new Event(node.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
};

test("保存视图：把地址里的筛选存成命名视图，换筛选后选回视图即恢复；按账号与页面分开存", async () => {
  await mount(<><ListBar page="demo" keys={["role", "status"]} /><Where /></>, "/x?role=consultant&focus=7");
  await act(async () => { btn("保存当前视图").click(); });
  await act(async () => { change(el.querySelector('[aria-label="视图名称"]'), "只看顾问"); });
  await act(async () => { btn("保存").click(); });
  const sel = el.querySelector('[aria-label="已存视图"]');
  expect(sel.value).toBe("只看顾问");
  expect(JSON.parse(localStorage.getItem("cp.views.admin1.demo"))).toEqual([{ name: "只看顾问", q: "role=consultant" }]);
  await act(async () => { change(sel, ""); });          // 默认：清掉本页筛选，其他参数保留
  expect(where()).toBe("?focus=7");
  await act(async () => { change(el.querySelector('[aria-label="已存视图"]'), "只看顾问"); });
  expect(where()).toContain("role=consultant");
  await act(async () => { btn("删除视图").click(); });
  expect(JSON.parse(localStorage.getItem("cp.views.admin1.demo"))).toEqual([]);
});

test("密度切换：全平台一个开关，写 <html data-density> 并记住", async () => {
  await mount(<ListBar page="demo" keys={["q"]} />);
  expect(document.documentElement.dataset.density).toBe("cozy");
  await act(async () => { btn("紧凑").click(); });
  expect(document.documentElement.dataset.density).toBe("compact");
  expect(localStorage.getItem("cp.density")).toBe("compact");
  expect(btn("紧凑").getAttribute("aria-pressed")).toBe("true");
});

test("抽屉焦点：打开聚焦正文第一个控件，Tab 在抽屉内循环，Esc 关闭，关闭后焦点回到打开按钮", async () => {
  const onClose = vi.fn();
  function Host() {
    const [open, setOpen] = useState(false);
    return (
      <>
        <button type="button" onClick={() => setOpen(true)}>打开</button>
        {open && <Drawer title="抽检" onClose={() => { onClose(); setOpen(false); }}>
          <input aria-label="意见" /><button type="button">提交</button>
        </Drawer>}
      </>
    );
  }
  await mount(<Host />);
  const opener = btn("打开");
  opener.focus();
  await act(async () => { opener.click(); });
  expect(document.activeElement.getAttribute("aria-label")).toBe("意见");
  btn("提交").focus();
  const tab = new KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true });
  document.dispatchEvent(tab);
  expect(tab.defaultPrevented).toBe(true);
  expect(document.activeElement.getAttribute("aria-label")).toBe("关闭");   // 最后一个往后 → 回到第一个（✕）
  const back = new KeyboardEvent("keydown", { key: "Tab", shiftKey: true, bubbles: true, cancelable: true });
  document.dispatchEvent(back);
  expect(document.activeElement.textContent).toBe("提交");
  await act(async () => { document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
  expect(onClose).toHaveBeenCalledTimes(1);
  expect(el.querySelector("dialog")).toBeNull();
  expect(document.activeElement).toBe(opener);
});

const USERS = [
  { username: "admin1", display_name: "管理员", roles: ["sys_admin"], is_active: true, locked: false },
  { username: "vx_a", display_name: "顾问甲", roles: ["consultant"], is_active: true, locked: false },
  { username: "vx_b", display_name: "顾问乙", roles: ["consultant"], is_active: false, locked: false },
  { username: "vx_c", display_name: "顾问丙", roles: ["consultant"], is_active: true, locked: false },
  { username: "aud1", display_name: "审计员", roles: ["security_auditor"], is_active: true, locked: false },
];

test("用户与权限：批量停用只对已勾选且仍启用的账号逐个调用，一次确认；自己和审计员不可勾；失败单列", async () => {
  const action = vi.fn(async (u) => { if (u === "vx_c") throw new Error("网络中断"); return {}; });
  Object.assign(stub, { adminUsers: async () => USERS, userAction: action });
  await mount(<><Users /><Where /></>, "/admin/users?role=consultant");
  expect(el.querySelector('[aria-label="按角色筛选"]').value).toBe("consultant");   // 筛选来自地址
  expect(el.querySelector('[aria-label="选择 admin1"]')).toBeNull();
  expect(el.querySelector('[aria-label="选择 aud1"]')).toBeNull();
  await act(async () => { el.querySelector('[aria-label="全选可操作的账号"]').click(); });
  expect(el.querySelector('[aria-label="批量操作"]').textContent).toContain("已选 3 项");
  await act(async () => { btn("批量停用").click(); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(confirm).toHaveBeenCalledTimes(1);
  expect(action.mock.calls.map((c) => c.join(":"))).toEqual(["vx_a:disable", "vx_c:disable"]);   // vx_b 本来已停用
  expect(el.querySelector('[aria-label="批量操作"]').textContent).toContain("停用：成功 1 · 失败 1");
  expect(el.querySelector('[aria-label="失败明细"]').textContent).toContain("vx_c（网络中断）");   // issue 1762：失败点“查看”展开
  await act(async () => { change(el.querySelector('[aria-label="按状态筛选"]'), "disabled"); });
  expect(where()).toContain("status=disabled");
});

test("审计日志：筛选写进地址，可存视图；地址里的条件直接生效", async () => {
  const audit = vi.fn(async () => []);
  Object.assign(stub, { audit, auditMeta: async () => ({ names: {}, detail_keys: {}, prefixes: [], results: [] }), auditStatus: async () => null, auditTrend: async () => null });
  await mount(<><Audit /><Where /></>, "/audit?actor=vx_a&from=2026-12-01&to=2026-12-07");
  expect(audit.mock.calls.at(-1)[0]).toMatchObject({ actor: "vx_a" });
  expect(el.querySelector('[aria-label="保存视图"]')).not.toBeNull();
  await act(async () => { change(el.querySelector('input[type="date"]'), "2026-12-02"); });
  expect(where()).toContain("from=2026-12-02");
});

// —— 样式静态检查：1366×768 无横向滚动、打印浅色版、紧凑密度 ——
const CSS = readFileSync(join(here, "theme.css"), "utf8");

test("1366×768：正文列可收缩、窄于 1440 时左栏收窄；固定宽度与固定栅格都放得进正文宽", () => {
  expect(CSS).toMatch(/\.layout \{[^}]*grid-template-columns: 248px minmax\(0, 1fr\)/);
  expect(CSS).toMatch(/@media \(min-width: 761px\) and \(max-width: 1440px\) \{ \.layout \{ grid-template-columns: 220px minmax\(0, 1fr\); \} \}/);
  const main = 1366 - 220 - 14 * 3;    // 左栏 220 + 三道间距
  const outside = CSS.replace(/@media[^{]*\{(?:[^{}]*\{[^}]*\})*[^{}]*\}/g, "");   // 媒体查询外的常驻规则
  for (const m of outside.matchAll(/(?<![-\w])(?:min-)?width:\s*(\d+)px/g)) expect(Number(m[1]), m[0]).toBeLessThanOrEqual(main);
  for (const m of outside.matchAll(/grid-template-columns:\s*([^;]+);/g)) {
    const fixed = [...m[1].matchAll(/(\d+)px/g)].reduce((a, x) => a + Number(x[1]), 0);
    expect(fixed, m[0]).toBeLessThanOrEqual(main - 320);   // 给弹性列至少留 320px
  }
});

test("打印浅色版：没有纸面时整页换纸面令牌、去导航与按钮；有纸面时只印纸面；不写色值", () => {
  const blocks = [...CSS.matchAll(/@media print \{([\s\S]*?)\n\}/g)].map((m) => m[1]);
  const all = blocks.join("\n");
  expect(all).toMatch(/body:has\(\.paper\) \* \{ visibility: hidden; \}/);
  expect(all).toMatch(/--obs: var\(--paper\)/);
  expect(all).toMatch(/--tx: var\(--paper-tx\)/);
  expect(all).toMatch(/color-scheme: light/);
  expect(all).toMatch(/\.side, \.topline, \.drawer, \.list-bar, \.batch-bar, \.no-print, \.content \.u-btn/);
  expect(all).not.toMatch(/#[0-9a-f]{3,8}\b/i);
});

test("紧凑密度只收表格与清单的行距", () => {
  expect(CSS).toMatch(/\[data-density="compact"\] \.tbl th, \[data-density="compact"\] \.tbl td \{ padding: 3px var\(--sp-2\); \}/);
});
