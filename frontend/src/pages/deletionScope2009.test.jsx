// 六期 2009：资料删除“范围计数”之后有一句结论，法定须保留底稿按份数单列、不随删除。接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "lead1", roles: ["project_lead"] } }) }));
const { default: Deletions } = await import("./Deletions.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const ROW = { id: 8, project_code: "GRID-B", tier: "standard", kind: "early", status: "pending", requested_by: "pm1",
  due_by: "2026-12-01", overdue: false, flowback_allowed: true };

async function open(held) {
  stub.deletions = vi.fn(async () => [ROW]);
  stub.deletion = vi.fn(async () => ({ ...ROW, pending_counts: { documents: 5, deliverables: 2, statutory_held: held }, allowed_actions: {} }));
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><Deletions /></MemoryRouter>); });
  await act(async () => { [...el.querySelectorAll("button")].find((b) => b.textContent === "查看").click(); });
  return el;
}

test("有法定须保留底稿：结论写明份数按清单单列、不随删除", async () => {
  const c = await open(3);
  const n = c.querySelector("[aria-label='范围计数结论']");
  expect(n.textContent).toContain("法定须保留底稿 3 份");
  expect(n.textContent).toContain("不随删除");
});

test("没有法定须保留底稿：结论写明无单列", async () => {
  const c = await open(0);
  expect(c.querySelector("[aria-label='范围计数结论']").textContent).toContain("没有标注法定须保留的底稿");
});
