// 六期 #1689（演示 v10 KC.rollback）：入库批次页回滚批次——写理由才能回滚，回滚后行内可撤销；只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: KbBatches } = await import("./KbBatches.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><KbBatches /></MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const B = { kind: "import", name: "导入", status: "done", source: "page", created_by: "km1", created_at: "2026-12-18T01:00:00Z",
  finished_at: "2026-12-18T01:05:00Z", job_id: 7, path: "2026-12-law", counts: { created: 3, total: 3 }, error: "" };
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent === t);

test("回滚要写理由；回滚后显示已回滚并可撤销", async () => {
  let rolled = false;
  const rb = vi.fn(() => { rolled = true; return Promise.resolve({ withdrawn: 3 }); });
  const undo = vi.fn(() => { rolled = false; return Promise.resolve({ restored: 3 }); });
  Object.assign(stub, { kbBatchSources: () => Promise.resolve({ dirs: [], questions: [] }),
    kbBatches: () => Promise.resolve([{ ...B, rollback: !rolled, rolled_back: rolled }, { ...B, job_id: 8, kind: "eval", name: "评测" }]),
    kbBatchRollback: rb, kbBatchRollbackUndo: undo });
  const c = await render();
  expect(c.querySelectorAll("button")).toBeTruthy();
  expect([...c.querySelectorAll("button")].filter((b) => b.textContent === "回滚")).toHaveLength(1);   // 评测批次不能回滚
  await act(async () => btn(c, "回滚").click());
  const box = c.querySelector('[aria-label="回滚批次 7"]');
  expect(box.textContent).toContain("整批撤回并重算可写率；不用审批，可撤销");
  const go = [...box.querySelectorAll("button")].find((b) => b.textContent === "回滚");
  expect(go.disabled).toBe(true);
  const inp = box.querySelector('[aria-label="回滚理由"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(inp, "评测发现依据层引用错位");
    inp.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => go.click());
  expect(rb).toHaveBeenCalledWith(7, "评测发现依据层引用错位");
  expect(c.textContent).toContain("已回滚批次 7：可写率已重算");
  expect(c.textContent).toContain("已回滚");
  await act(async () => btn(c, "撤销回滚").click());
  expect(undo).toHaveBeenCalledWith(7);
  expect(btn(c, "撤销回滚")).toBeUndefined();
});
