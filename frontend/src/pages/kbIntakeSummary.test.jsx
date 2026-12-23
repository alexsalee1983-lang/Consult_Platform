// issue 1586（v10 投料箱“进展汇总 · 只读”）：环形图取我投的真数——已发布 / 处理中 / 退回，不写死。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["consultant"] } }),
}));

const { default: KbIntake, intakeSummary } = await import("./KbIntake.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = el = undefined; for (const k in stub) delete stub[k]; });

const UPS = [
  { id: 1, filename: "a.md", status: "deid_passed", published: true, uploaded_by: "u1" },
  { id: 2, filename: "b.md", status: "deid_passed", published: true, uploaded_by: "u1" },
  { id: 3, filename: "c.md", status: "parsed", uploaded_by: "u1" },
  { id: 4, filename: "d.md", status: "deid_rejected", uploaded_by: "u1" },
  { id: 5, filename: "e.md", status: "failed", uploaded_by: "u1" },
  { id: 6, filename: "x.md", status: "deid_passed", published: true, uploaded_by: "u2" },
];

test("intakeSummary 按状态计数：已发布 / 处理中 / 退回（解析失败算退回）", () => {
  expect(intakeSummary(UPS.slice(0, 5))).toEqual({ total: 5, published: 2, busy: 1, rejected: 2 });
  expect(intakeSummary([])).toEqual({ total: 0, published: 0, busy: 0, rejected: 0 });
});

test("进展汇总环只算我投的，中心是总份数", async () => {
  Object.assign(stub, { kbUploads: () => Promise.resolve(UPS), kbWanted: () => Promise.resolve([]) });
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={["/kb/intake"]}><KbIntake /></MemoryRouter>); });
  const sec = el.querySelector('[aria-label="进展汇总"]');
  expect(sec.querySelector("svg text").textContent).toBe("5");
  expect(sec.textContent).toContain("已发布 2");
  expect(sec.textContent).toContain("处理中 1");
  expect(sec.textContent).toContain("退回 2");
});

test("没有投料时进展汇总环仍在（v10 有图），中心 0", async () => {
  Object.assign(stub, { kbUploads: () => Promise.resolve([]), kbWanted: () => Promise.resolve([]) });
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={["/kb/intake"]}><KbIntake /></MemoryRouter>); });
  expect(el.querySelector('[aria-label="进展汇总"] svg[role="img"] text').textContent).toBe("0");
});
