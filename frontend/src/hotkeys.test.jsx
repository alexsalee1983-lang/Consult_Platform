// issue 1762（总成附录 F.5）：全局快捷键 ? / / / Esc / G→T·P·K，输入框内不触发；批量条 Shift 区间选、Ctrl+A、>50 二次确认、结果口径。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const confirm = vi.fn(async () => false);
vi.mock("./components/ConfirmDialog.jsx", async (orig) => ({ ...(await orig()), askConfirm: (...a) => confirm(...a) }));
const { default: GlobalKeys } = await import("./components/GlobalKeys.jsx");
const { BatchBar, confirmBig, PickOne, useSelection } = await import("./components/ListTools.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root;
let el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; confirm.mockClear(); });

function Where() { const l = useLocation(); return <i data-testid="where">{l.pathname}</i>; }
function mount(node) {
  el = document.createElement("div");
  document.body.appendChild(el);
  root = createRoot(el);
  act(() => root.render(<MemoryRouter initialEntries={["/x"]}>{node}<Where /></MemoryRouter>));
}
const press = (key, opts = {}, target = window) => act(() => {
  target.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...opts }));
});
const where = () => el.querySelector("[data-testid=where]").textContent;
const Page = () => <main><input className="gsrch" type="search" aria-label="全局搜索" /><input type="search" aria-label="本页搜索" /><input aria-label="随便填" /></main>;

test("issue 1762 ? 弹快捷键表，Esc 关闭", () => {
  mount(<><Page /><GlobalKeys /></>);
  press("?", { shiftKey: true });
  const dlg = el.querySelector('[aria-label="快捷键表"]');
  expect(dlg.textContent).toContain("G 然后 K");
  press("Escape", {}, dlg);
  expect(el.querySelector('[aria-label="快捷键表"]')).toBeNull();
});

test("issue 1762 / 聚焦本页搜索（不是顶栏全局搜索）", () => {
  mount(<><Page /><GlobalKeys /></>);
  press("/");
  expect(document.activeElement.getAttribute("aria-label")).toBe("本页搜索");
});

test("issue 1762 G 然后 T / P / K 跳我的任务 / 我的项目 / 知识全景；输入框内不触发", () => {
  mount(<><Page /><GlobalKeys /></>);
  for (const [k, to] of [["t", "/my-tasks"], ["p", "/projects"], ["k", "/kb/panorama"]]) {
    press("g"); press(k);
    expect(where()).toBe(to);
  }
  const box = el.querySelector('[aria-label="随便填"]');
  box.focus();
  press("g", {}, box); press("t", {}, box); press("?", {}, box);
  expect(where()).toBe("/kb/panorama");
  expect(el.querySelector('[aria-label="快捷键表"]')).toBeNull();
  press("t");   // 没有先按 G，不跳
  expect(where()).toBe("/kb/panorama");
});

const KEYS = ["r1", "r2", "r3", "r4", "r5"];
function List({ keys = KEYS, msg }) {
  const sel = useSelection(keys);
  return (
    <>
      <BatchBar sel={sel} msg={msg}><button type="button">归档</button></BatchBar>
      {keys.map((k) => <PickOne key={k} sel={sel} k={k} label={`选择 ${k}`} />)}
      <input aria-label="筛选" />
    </>
  );
}
const box = (k) => el.querySelector(`[aria-label="选择 ${k}"]`);
const shiftClick = (k) => act(() => { box(k).dispatchEvent(new MouseEvent("click", { bubbles: true, shiftKey: true })); });
const bar = () => el.querySelector('[aria-label="批量操作"]');

test("issue 1762 批量条：选中≥1 出“已选 N · 动作 · 取消选择”；Shift+点击区间选", () => {
  mount(<List />);
  expect(bar()).toBeNull();
  act(() => box("r2").click());
  expect(bar().textContent.replace(/\s/g, "")).toBe("已选1项·归档·取消选择");
  shiftClick("r4");
  expect(KEYS.map((k) => box(k).checked)).toEqual([false, true, true, true, false]);
  act(() => [...bar().querySelectorAll("button")].find((b) => b.textContent === "取消选择").click());
  expect(bar()).toBeNull();
});

test("issue 1762 批量条：Ctrl+A 选当前筛选结果，输入框里不抢", () => {
  mount(<List keys={["r1", "r3"]} />);
  const inp = el.querySelector('[aria-label="筛选"]');
  inp.focus();
  press("a", { ctrlKey: true }, inp);
  expect(bar()).toBeNull();
  press("a", { ctrlKey: true });
  expect(bar().textContent).toContain("已选 2 项");
});

test("issue 1762 批量：超过 50 条二次确认，标题问句、主按钮写动作名；50 条以内不问", async () => {
  expect(await confirmBig(50, "归档")).toBe(true);
  expect(confirm).not.toHaveBeenCalled();
  expect(await confirmBig(51, "归档")).toBe(false);
  const o = confirm.mock.calls[0][0];
  expect(o.title).toMatch(/？$/);
  expect(o.okText).toBe("归档");
});

test("issue 1762 批量结果：“成功 N · 失败 N（查看）”", () => {
  mount(<List msg={{ verb: "归档", ok: 3, fail: ["r4（已锁定）"] }} />);
  expect(bar().querySelector('[role="status"]').textContent).toContain("归档：成功 3 · 失败 1");
  expect(bar().querySelector("summary").textContent).toBe("查看");
  expect(bar().querySelector('[aria-label="失败明细"]').textContent).toBe("r4（已锁定）");
});

test("issue 1762 我的任务页的“/”留给顾问助手，不抢焦点", () => {
  el = document.createElement("div");
  document.body.appendChild(el);
  root = createRoot(el);
  act(() => root.render(<MemoryRouter initialEntries={["/my-tasks"]}><Page /><GlobalKeys /></MemoryRouter>));
  document.body.focus();
  press("/");
  expect(document.activeElement.getAttribute("aria-label")).not.toBe("本页搜索");
});
