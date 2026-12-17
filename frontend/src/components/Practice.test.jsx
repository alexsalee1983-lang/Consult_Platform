// 六期 issue 1251：练习项目块（54-v4 PRACTICE）。接口一律打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);   // Node 25+ 自带的 localStorage 会盖住 jsdom 的
const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: Practice } = await import("./Practice.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><Practice /></MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; localStorage.clear(); });

const NAMES = ["看主页", "改访谈提纲", "导入现场观察表", "定案访谈后待确认", "合并客户批注", "处理一次关口迟签", "导出看自动检查", "写复盘"];
const PAGES = ["", "n2-prep", "n2-run", "n2-run?tab=collect&sub=follow", "n3-report", "exc", "n3-report", "n5-close"];
const STATE = (code) => ({ code, label: "练习项目 · BANK-A（虚拟客户副本）", preset: "中期汇报前",
  steps: NAMES.map((name, i) => ({ n: i + 1, name, page: PAGES[i] })) });

test("自检：标题、不计入组合人日指标、重置与进入练习、8 步引导直达项目页", async () => {
  stub.practice = () => Promise.resolve(STATE("PRACTICE-7"));
  const n = await render();
  const box = n.querySelector('[aria-label="练习项目"]');
  expect(box.textContent).toContain("练习项目 · BANK-A（虚拟客户副本）");
  expect(box.textContent).toContain("不计入组合、人日、指标");
  expect([...box.querySelectorAll("button")].map((b) => b.textContent)).toContain("重置");
  const enter = [...box.querySelectorAll("a")].find((a) => a.textContent === "进入练习");
  expect(enter.getAttribute("href")).toBe("/project/PRACTICE-7");
  const steps = [...box.querySelectorAll('[aria-label="8 步引导"] li')];
  expect(steps.map((li) => li.querySelector("a").textContent)).toEqual(NAMES);
  expect(steps[1].querySelector("a").getAttribute("href")).toBe("/project/PRACTICE-7/n2-prep");
  expect(steps[0].querySelector("a").getAttribute("href")).toBe("/project/PRACTICE-7");
  expect(box.textContent).toContain("只用虚拟客户");
});

test("勾选进度存在本地，重置后回到初始数据并清空勾选", async () => {
  stub.practice = () => Promise.resolve(STATE("PRACTICE-7"));
  const reset = vi.fn(() => Promise.resolve(STATE("PRACTICE-7")));
  stub.resetPractice = reset;
  const n = await render();
  const box = () => n.querySelector('[aria-label="8 步引导"]');
  await act(async () => box().querySelector("input[type=checkbox]").click());
  expect(box().textContent).toContain("已完成 1 / 8");
  await act(async () => [...n.querySelectorAll("button")].find((b) => b.textContent === "重置").click());
  expect(reset).toHaveBeenCalledTimes(1);
  expect(n.textContent).toContain("已重置到“中期汇报前”初始数据");
  expect(box().textContent).toContain("已完成 0 / 8");
});

test("还没有练习项目时给“开始练习”，点了建一份", async () => {
  stub.practice = () => Promise.resolve(STATE(null));
  const reset = vi.fn(() => Promise.resolve(STATE("PRACTICE-7")));
  stub.resetPractice = reset;
  const n = await render();
  expect(n.querySelector('[aria-label="8 步引导"]')).toBeNull();
  await act(async () => [...n.querySelectorAll("button")].find((b) => b.textContent === "开始练习").click());
  expect(reset).toHaveBeenCalledTimes(1);
  expect(n.querySelector('[aria-label="8 步引导"]')).not.toBeNull();
});
