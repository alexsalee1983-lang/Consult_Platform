// 六期 E7（issue 1530）：今日场次链接落对场次与模式；驾驶舱只看本项目；没有场次不占位。只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: TodaySessions, todayRows } = await import("./TodaySessions.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><Routes><Route path="*" element={node} /></Routes></MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const ITEMS = [
  { project: "BANK-A", id: 7, mode: "interview", mode_name: "访谈", dept: "信息科技部", status_name: "未开始",
    href: "/project/BANK-A/n2-run?tab=sess&session=7&mode=interview" },
  { project: "BANK-A", id: 8, mode: "observe", mode_name: "观察", dept: "运营管理部", status_name: "进行中",
    href: "/project/BANK-A/n2-run?tab=sess&session=8&mode=observe" },
  { project: "GRID-B", id: 9, mode: "tech", mode_name: "技术验证", dept: "调度中心", status_name: "未开始",
    href: "/project/GRID-B/n2-run?tab=sess&session=9&mode=tech" },
];

test("驾驶舱只出本项目今日场次，链接落对场次与模式", async () => {
  stub.todaySessions = () => Promise.resolve({ items: ITEMS });
  const box = await render(<TodaySessions project="BANK-A" />);
  const links = [...box.querySelectorAll("a")];
  expect(links.map((a) => a.getAttribute("href"))).toEqual([ITEMS[0].href, ITEMS[1].href]);
  expect(box.textContent).toContain("访谈");
  expect(box.textContent).toContain("观察");
  expect(box.textContent).not.toContain("GRID-B");
});

test("我的任务出全部项目的今日场次", async () => {
  stub.todaySessions = () => Promise.resolve({ items: ITEMS });
  const box = await render(<TodaySessions />);
  expect(box.querySelectorAll("li")).toHaveLength(3);
  expect(box.textContent).toContain("GRID-B");
});

test("没有今日场次不占位", async () => {
  stub.todaySessions = () => Promise.resolve({ items: [] });
  const box = await render(<TodaySessions project="BANK-A" />);
  expect(box.querySelector("section")).toBeNull();
  expect(todayRows(ITEMS, "GRID-B")).toHaveLength(1);
});
