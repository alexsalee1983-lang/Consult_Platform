// #746：投料自动起草推不出来源信息时，上传人从我的任务进 /kb/intake?fill=编号 补齐来源字段。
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

const { default: KbIntake } = await import("./KbIntake.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const UP = { id: 7, filename: "复盘.md", kind: "markdown", size: 10, status: "deid_passed", error: "", page_count: 0,
  section_count: 1, chunk_count: 1, char_count: 10, uploaded_by: "u1", created_at: "2026-12-05T00:00:00Z",
  parsed_at: null, preview: [] };

test("?fill 打开投料并显示补字段面板，填行业、确认可复用后提交", async () => {
  const fill = vi.fn(() => Promise.resolve({ filled: 1, submitted: 0, rejected: 0 }));
  let pending = ["来源行业", "保密协议"];
  Object.assign(stub, {
    projects: () => Promise.resolve([]), kbUploads: () => Promise.resolve([UP]),
    kbUpload1: () => Promise.resolve({ ...UP, pending_fields: pending }), kbDeid: () => Promise.resolve(null),
    kbSourceFields: (...a) => { pending = []; return fill(...a); },
  });
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={["/kb/intake?fill=7"]}><KbIntake /></MemoryRouter>);
  });
  const panel = el.querySelector('[aria-label="补来源字段"]');
  expect(panel.textContent).toContain("来源行业、保密协议");
  const input = panel.querySelector("input");
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  await act(async () => { setter.call(input, "银行"); input.dispatchEvent(new Event("input", { bubbles: true })); });
  const ok = [...panel.querySelectorAll("button")].find((b) => b.textContent.includes("允许脱敏复用"));
  await act(async () => { ok.click(); });
  expect(fill).toHaveBeenCalledWith(7, "银行", "allowed");
  expect(el.querySelector('[aria-label="补来源字段"]')).toBeNull();
});
