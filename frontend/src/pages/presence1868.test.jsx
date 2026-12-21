// 六期 issue 1868（总成附录 F.4）：交付件工作台接入“正在编辑”——有他人显示、无他人不显示、进入登记、离开与卸载释放。
// 接口一律打桩，只用虚拟客户（BANK-A）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { resetPush } from "../push.js";
import { usePresence } from "../presence.js";
import EditingBy, { sectionKey } from "../components/EditingBy.jsx";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { Section, Toc } = await import("./Deliverable.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
class FakeES { constructor() { this.readyState = 0; } addEventListener() {} close() { this.readyState = 2; } }
const realES = globalThis.EventSource;
const realFetch = globalThis.fetch;
let root, el, calls, listing;
beforeEach(() => {
  globalThis.EventSource = FakeES;
  calls = [];
  listing = [];
  globalThis.fetch = vi.fn(async (url, opt = {}) => {
    calls.push([(opt.method || "GET").toUpperCase(), String(url), opt.body ? JSON.parse(opt.body) : null]);
    return { ok: true, status: 200, json: async () => ({ items: listing }) };
  });
});
afterEach(() => {
  if (root) act(() => root.unmount());
  el?.remove();
  root = el = null;
  resetPush();
  globalThis.EventSource = realES;
  globalThis.fetch = realFetch;
  for (const k in stub) delete stub[k];
});
const flush = () => act(async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setTimeout(r, 0)); });
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  root = createRoot(el);
  act(() => root.render(<MemoryRouter>{node}</MemoryRouter>));
  await flush();
  return el;
}
const posts = () => calls.filter((c) => c[0] === "POST").map((c) => c[2]);
const dels = () => calls.filter((c) => c[0] === "DELETE").map((c) => c[1]);
const chips = (c) => [...c.querySelectorAll(".u-chip")].map((x) => x.textContent).filter((t) => t.includes("正在编辑"));

function Wired({ children }) { return children(usePresence("BANK-A", "deliverable", "D3")); }

test("段旁提示：有他人显示，无他人不显示，本人不算", async () => {
  listing = [{ section: "sec-1", display_name: "顾问乙", mine: false }, { section: "sec-2", display_name: "我", mine: true }];
  const c = await render(<Wired>{(p) => <><EditingBy pres={p} section={sectionKey(1)} /><EditingBy pres={p} section={sectionKey(2)} /></>}</Wired>);
  expect(chips(c)).toEqual(["顾问乙正在编辑"]);
  expect(c.querySelector('[role="status"]').className).toContain("u-chip");
});

const D = { sections: [{ seq: 1, title: "现状", current_version: 1 }, { seq: 2, title: "差距", current_version: 0 }] };

test("目录：别人改某章或改大纲时段旁提示；无他人不显示", async () => {
  const c = await render(<Wired>{(p) => <Toc d={D} seq={1} onPick={() => {}} editable onOutline={async () => {}} pres={p} />}</Wired>);
  expect(chips(c)).toEqual([]);
  root.unmount(); el.remove();
  listing = [{ section: "sec-2", display_name: "顾问乙", mine: false }, { section: "outline", display_name: "顾问丙", mine: false }];
  const c2 = await render(<Wired>{(p) => <Toc d={D} seq={1} onPick={() => {}} editable onOutline={async () => {}} pres={p} />}</Wired>);
  expect(chips(c2)).toEqual(["顾问丙正在编辑", "顾问乙正在编辑"]);
  const li = [...c2.querySelectorAll(".toc li")][1];
  expect(li.textContent).toContain("顾问乙正在编辑");
});

test("目录：点改大纲登记 outline，取消释放；编辑中卸载也释放", async () => {
  const c = await render(<Wired>{(p) => <Toc d={D} seq={1} onPick={() => {}} editable onOutline={async () => {}} pres={p} />}</Wired>);
  const btn = (t) => [...c.querySelectorAll("button")].find((b) => b.textContent === t);
  act(() => btn("改大纲").click());
  await flush();
  expect(posts()).toEqual([{ kind: "deliverable", obj: "D3", section: "outline" }]);
  act(() => btn("取消").click());
  await flush();
  expect(dels()).toEqual(["/api/projects/BANK-A/presence?kind=deliverable&obj=D3&section=outline"]);
  act(() => btn("改大纲").click());
  await flush();
  act(() => root.unmount()); root = null;
  await flush();
  expect(dels()).toHaveLength(2);
});

const SEC = { seq: 1, title: "现状", body: "正文（虚拟）", version: 1, current_version: 1, versions: [{ version: 1 }], sources: { unresolved: [] }, marks: [] };

test("章节正文：他人在改本章时头部提示；点修改本章登记、取消释放、卸载释放", async () => {
  stub.section = async () => SEC;
  stub.kbWritable = async () => null;
  stub.evidences = async () => [];
  listing = [{ section: "sec-1", display_name: "顾问乙", mine: false }];
  const c = await render(<Wired>{(p) => <Section code="BANK-A" dcode="D3" seq={1} editable persist={false} pres={p} sections={D.sections} />}</Wired>);
  expect(chips(c.querySelector('[aria-label="章节正文"]'))).toEqual(["顾问乙正在编辑"]);
  const btn = (t) => [...c.querySelectorAll("button")].find((b) => b.textContent === t);
  act(() => btn("修改本章").click());
  await flush();
  expect(posts()).toEqual([{ kind: "deliverable", obj: "D3", section: "sec-1" }]);
  act(() => btn("取消").click());
  await flush();
  expect(dels()).toEqual(["/api/projects/BANK-A/presence?kind=deliverable&obj=D3&section=sec-1"]);
  act(() => btn("修改本章").click());
  await flush();
  act(() => root.unmount()); root = null;
  await flush();
  expect(dels()).toHaveLength(2);
});
