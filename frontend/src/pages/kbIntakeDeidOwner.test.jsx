// 六期 B62：例外涉及客户/机构时，知识管理员通过后转咨询业务负责人批准；负责人从我的任务进 /kb/intake?id=编号。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
const who = { username: "lead1", roles: ["project_lead"] };
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ status: "ok", user: who }) }));

const { default: KbIntake } = await import("./KbIntake.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const UP = { id: 7, filename: "【客户1】复盘.md", kind: "markdown", size: 10, status: "deid_pending", error: "",
  page_count: 0, section_count: 1, chunk_count: 1, char_count: 10, uploaded_by: "u1",
  created_at: "2026-12-05T00:00:00Z", parsed_at: null, preview: [], pending_fields: [] };
const REP = { id: 3, status: "owner_pending", total: 2, replacements: [], agent_status: "ok", agent_note: "",
  conclusion: "有条件通过", risk_level: "中", combination_risks: [], manual_items: ["确认【客户1】下属单位已替换"],
  safe_filename: "【客户1】复盘.md", created_by: "u1", created_at: "2026-12-05T00:00:00Z", reviewed_by: "adm",
  reviewed_at: "2026-12-05T01:00:00Z", comment: "已核", preview: [] };

async function open() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={["/kb/intake?id=7"]}><KbIntake /></MemoryRouter>);
  });
  return el.querySelector('[aria-label="去标识报告"]');
}

test("负责人看到“待咨询业务负责人批准”并能批准通过", async () => {
  const decide = vi.fn(() => Promise.resolve({ ...REP, status: "passed" }));
  Object.assign(stub, { projects: () => Promise.resolve([]), kbUploads: () => Promise.resolve([UP]),
    kbUpload1: () => Promise.resolve(UP), kbDeid: () => Promise.resolve(REP), kbDeidDecide: decide });
  const panel = await open();
  expect(panel.textContent).toContain("待咨询业务负责人批准");
  const btn = [...panel.querySelectorAll("button")].find((b) => b.textContent === "批准通过");
  await act(async () => btn.click());
  await act(async () => [...document.querySelectorAll("dialog.confirm-dlg button")].find((b) => b.textContent === "确认").click());   // A159：确认弹窗
  expect(decide).toHaveBeenCalledWith(7, "pass", "");
});

test("已确认的知识管理员本人兼负责人时不给批准按钮", async () => {
  who.username = "adm";
  Object.assign(stub, { projects: () => Promise.resolve([]), kbUploads: () => Promise.resolve([UP]),
    kbUpload1: () => Promise.resolve(UP), kbDeid: () => Promise.resolve(REP) });
  const panel = await open();
  expect([...panel.querySelectorAll("button")].some((b) => b.textContent === "批准通过")).toBe(false);
  who.username = "lead1";
});
