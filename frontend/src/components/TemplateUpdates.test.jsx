// 六期 A213（#1500）：交付管理 › 交付件 的“有新版 vN”角标、差异抽屉与按新版重套。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: TemplateUpdates } = await import("./TemplateUpdates.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><TemplateUpdates code="BANK-A" /></MemoryRouter>); });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const DIFF = [{ part: "封面与正文", layout: false, diff: [{ op: "+", text: "差距分析" }] }, { part: "页脚", layout: true, diff: [] }];
const ITEM = { code: "D4", title: "差距分析报告", used: 1, latest: 2, label: "有新版 v2", locked: false, lock_reason: "", hint: "", diff: DIFF };
const LOCKED = { ...ITEM, code: "D1", title: "启动会材料", locked: true, lock_reason: "已签", hint: "已签，不重套；如需按新版出文件，请走更正或变更" };
const click = (b) => act(async () => { b.click(); await new Promise((r) => setTimeout(r, 0)); });
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.includes(t));

test("有新版出角标，点开差异，项目经理按新版重套后角标消失、标“需更新”", async () => {
  let called = "";
  stub.templateUpdates = async () => ({ latest: 2, can_rebase: true, client_template: false, items: [ITEM] });
  stub.rebaseTemplate = async (_, d) => { called = d; return { latest: 2, can_rebase: true, items: [], rebased: [{ code: "D4", from: 1, to: 2, marked: 1 }] }; };
  const c = await render();
  const sec = c.querySelector('[aria-label="模板版本"]');
  expect(sec.textContent).toContain("有新版 v2");
  expect(sec.querySelector(".dot.a")).not.toBeNull();
  await click(btn(c, "有新版 v2"));
  const dlg = c.querySelector("dialog");
  expect(dlg.textContent).toContain("封面与正文");
  expect(dlg.textContent).toContain("新增：差距分析");
  await click(btn(dlg, "按新版重套"));
  expect(called).toBe("D4");
  expect(c.textContent).not.toContain("有新版 v2");
  const st = c.querySelector('[role="status"]');
  expect(st.textContent).toContain("需更新");
  expect(st.querySelector(".u-chip.c-a")).not.toBeNull();
});

test("已外发 / 已签只提示，没有重套按钮；成员只读", async () => {
  stub.templateUpdates = async () => ({ latest: 2, can_rebase: true, items: [LOCKED] });
  let c = await render();
  expect(c.textContent).toContain("走更正或变更");
  await click(btn(c, "有新版 v2"));
  expect(btn(c.querySelector("dialog"), "按新版重套")).toBeUndefined();
  act(() => root.unmount()); el.remove();
  stub.templateUpdates = async () => ({ latest: 2, can_rebase: false, items: [ITEM] });
  c = await render();
  await click(btn(c, "有新版 v2"));
  expect(btn(c.querySelector("dialog"), "按新版重套")).toBeUndefined();
  expect(c.textContent).toContain("只有本项目的项目经理能按新版重套");
});

test("没有可提示项：模板版本块常驻（issue 2033 v10），一行说明都是生效版；组件无硬编码颜色", async () => {
  stub.templateUpdates = async () => ({ latest: 2, can_rebase: true, items: [] });
  const c = await render();
  const sec = c.querySelector('[aria-label="模板版本"]');
  expect(sec.querySelector("h3").textContent).toBe("模板版本");
  expect([...sec.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["交付件", "所用模板", "版本", ""]);
  expect(sec.textContent).toContain("所用模板都是生效版");
  const src = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "TemplateUpdates.jsx"), "utf-8");
  expect(src).not.toMatch(/["'`:]\s*#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(/);
});
