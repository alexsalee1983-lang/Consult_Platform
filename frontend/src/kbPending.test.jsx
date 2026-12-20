// 六期 #1586（总成 v3.5 6.0 第 1 条）：知识中心各页“待你处理（N）”。接口一律打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { pendingFor } from "./kbPending.js";

const stub = {};
vi.mock("./api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: KbPending } = await import("./components/KbPending.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; for (const k in stub) delete stub[k]; });

const t = (kind, i, extra = {}) => ({ kind, ref_id: i, title: `${kind} 卡 ${i}`, link: `/kb/card/x?v=${i}`, count: 1, ...extra });

test("缺口与补齐只列补经验、认可、需求定义，最多 5 张，多了写还有 N 张", () => {
  const tasks = [t("deliverable_review", 1), ...[2, 3, 4, 5, 6, 7].map((i) => t("extraction", i)), t("practice", 8)];
  const p = pendingFor("gaps", tasks);
  expect(p.total).toBe(7);
  expect(p.shown).toHaveLength(5);
  expect(p.more).toBe(2);
  expect(p.shown.every((x) => x.kind !== "deliverable_review")).toBe(true);
});

test("知识运营分三组计数：例外 · 下发包异常 · 投毒，只列前 3 张", () => {
  const tasks = [t("ingest_exception", 1), t("source_confirm", 2), t("kb_alarm", 3), t("poison", 4), t("kb_archive", 5)];
  const p = pendingFor("ops", tasks);
  expect(p.groups.map((g) => `${g.name} ${g.count}`)).toEqual(["例外 3", "下发包异常 1", "投毒 1"]);
  expect(p.shown).toHaveLength(3);
  expect(p.more).toBe(2);
});

test("没有本页待办写无事可做和下一步；未知页不出", async () => {
  expect(pendingFor("nope", [])).toBeNull();
  stub.myTasks = vi.fn(async () => ({ tasks: [t("deliverable_review", 1)] }));
  const c = await render(<KbPending page="intake" />);
  expect(stub.myTasks).toHaveBeenCalledWith({ brief: true });
  expect(c.textContent).toContain("待你处理（0）");
  expect(c.textContent).toContain("无事可做 · 下一步：");
});

test("有待办直接列卡，点开同我的任务；知识运营页签之上出三组计数", async () => {
  stub.myTasks = vi.fn(async () => ({ tasks: [t("poison", 9, { count: 2 }), t("kb_alarm", 10)] }));
  const c = await render(<KbPending page="ops" />);
  expect(c.textContent).toContain("待你处理（2）");
  expect(c.textContent).toContain("例外 0 · 下发包异常 1 · 投毒 1");
  const a = [...c.querySelectorAll("a")].find((x) => x.textContent === "poison 卡 9");
  expect(a.getAttribute("href")).toBe("/kb/card/x?v=9");
  expect(c.textContent).toContain("共 2 条");
});

test("取不到时一行提示加重试，重试再取", async () => {
  stub.myTasks = vi.fn(async () => { throw new Error("down"); });
  const c = await render(<KbPending page="gaps" />);
  expect(c.textContent).toContain("待你处理暂时取不到");
  stub.myTasks = vi.fn(async () => ({ tasks: [] }));
  const b = [...c.querySelectorAll("button")].find((x) => x.textContent === "重试");
  await act(async () => { b.click(); });
  expect(c.textContent).toContain("待你处理（0）");
});

// issue 1788（总成附录 F.10 AC-gap-01）：知识专家 7 张补经验卡 → 缺口与补齐“待你处理”只列 5 张 +“还有 2 张”；
// 只含本人由接口保证（/api/my-tasks 只返回本人的任务），这里只断言页面按本人待办渲染
test("AC-gap-01：7 张补经验卡只列 5 张 +“还有 2 张”，数字为 7", async () => {
  const calls = [];
  stub.myTasks = async (q) => { calls.push(q); return { tasks: [1, 2, 3, 4, 5, 6, 7].map((i) => t("extraction", i)) }; };
  const c = await render(<KbPending page="gaps" />);
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(calls).toEqual([{ brief: true }]);
  expect(c.textContent).toContain("待你处理（7）");
  expect(c.querySelectorAll("li").length).toBe(5);
  expect([...c.querySelectorAll("a")].some((a) => a.textContent === "→ 还有 2 张")).toBe(true);
});
