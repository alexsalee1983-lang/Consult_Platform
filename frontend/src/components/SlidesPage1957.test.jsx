// issue 1957：汇报材料页先遇项目 404，再切到别的项目时恢复取数，不残留统一出口。接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    members: async (code) => { if (code === "GONE-X") throw Object.assign(new Error("无此项目"), { status: 404 }); return []; },
    tradeoffs: async () => ({ directions: [] }),
    closingReport: async () => ({ audience_candidates: [], missing: [], counts: {}, minutes: 30, pages: 10 }),
    exportPrecheck: async () => ({ items: [], format: [] }),
    surveyFacts: async () => [],
    findingRows: async () => ({ rows: [] }),
    slidesQa: async () => ({ qa: [] }),
  },
}));
const { default: SlidesPage } = await import("./SlidesPage.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; });
const view = (code) => <MemoryRouter><SlidesPage code={code} seg="n3-slides" /></MemoryRouter>;

test("先 404 再切项目：整页框架恢复", async () => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(view("GONE-X")); });
  expect(el.querySelector('[aria-label="汇报版本"]')).toBeNull();
  await act(async () => { root.render(view("BANK-A")); });
  expect(el.querySelector('[aria-label="汇报版本"]')).not.toBeNull();
});
