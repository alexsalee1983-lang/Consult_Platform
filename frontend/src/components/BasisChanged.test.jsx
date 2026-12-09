// 六期 A134（X10）：工作台“依据已换版”条的出现 / 消失，已签件勘误卡只提示不改原件。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { BasisChangedBar, ErrataCard, basisSections, errataSections } = await import("./BasisChanged.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = null; for (const k in stub) delete stub[k]; });

const SECS = [
  { seq: 1, title: "现状概述", knowledge_updates: [] },
  { seq: 3, title: "数据出境", knowledge_updates: [
    { doc_id: "L4-BASIS-1", ref: "L4-BASIS-1", change: "basis", current_version: 2 },
    { doc_id: "L4-BASIS-2", ref: "L4-BASIS-2", change: "basis", current_version: 1 }] },
  { seq: 4, title: "整改建议", knowledge_updates: [{ doc_id: "KB-OLD-9", ref: "KB-OLD-9", change: "retired" }] },
  { seq: 5, title: "附录", knowledge_updates: [{ doc_id: "KB-NEW-1", ref: "KB-NEW-1", change: "updated" }] },
];
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));

test("只挑依据换版的章；勘误另含已下线", () => {
  expect(basisSections(SECS)).toEqual([{ seq: 3, title: "数据出境", n: 2 }]);
  expect(errataSections(SECS).map((x) => x.seq)).toEqual([3, 4]);
});

test("依据换版：顶部出条、列受影响章节可跳转，不显示内部编号", async () => {
  const pick = vi.fn();
  const c = await render(<BasisChangedBar sections={SECS} onPick={pick} />);
  const bar = c.querySelector('[aria-label="依据已换版"]');
  expect(bar).not.toBeNull();
  expect(bar.textContent).toContain("1 章引用的依据已换新版");
  expect(bar.textContent).not.toMatch(/L4-|KB-/);
  await act(async () => btn(c, "第 3 章").click());
  expect(pick).toHaveBeenCalledWith(3);
});

test("改写该章后后端不再返回 basis：条消失", async () => {
  const c = await render(<BasisChangedBar sections={SECS.map((s) => (s.seq === 3 ? { ...s, knowledge_updates: [] } : s))} onPick={() => {}} />);
  expect(c.querySelector('[aria-label="依据已换版"]')).toBeNull();
});

test("已签件：勘误卡只提示不改原件，看勘误页走只读接口，更正走修订清单", async () => {
  stub.errata = vi.fn(async () => ({ deliverable: "D4", signed: true, revision: 2, text: "",
    items: [{ section: 3, title: "数据出境", ref: "L4-BASIS-1", change: "依据已换版" }] }));
  const pick = vi.fn();
  const c = await render(<ErrataCard code="BANK-A" dcode="D4" sections={SECS} revision={2} onPick={pick} />);
  const card = c.querySelector('[aria-label="勘误卡"]');
  expect(card.textContent).toContain("已签署版本 v2 保留不改");
  expect(card.textContent).toContain("只提示 · 不改已签内容");
  expect(card.textContent).toContain("修订清单");
  expect(card.querySelectorAll("textarea, input").length).toBe(0);
  await act(async () => btn(c, "看勘误页").click());
  expect(stub.errata).toHaveBeenCalledWith("BANK-A", "D4");
  expect(c.querySelector('[aria-label="勘误页"]').textContent).toContain("第 3 章 数据出境：依据已换版");
  expect(card.textContent).not.toMatch(/L4-|KB-/);
  await act(async () => btn(c, "第 4 章").click());
  expect(pick).toHaveBeenCalledWith(4);
});

test("已签件没有依据变化：不出勘误卡", async () => {
  const c = await render(<ErrataCard code="BANK-A" dcode="D4" sections={SECS.slice(0, 1)} revision={1} onPick={() => {}} />);
  expect(c.querySelector('[aria-label="勘误卡"]')).toBeNull();
});
