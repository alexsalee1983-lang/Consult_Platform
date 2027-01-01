// 六期 issue 2476（总成附录 C 各工序页“让 Agent 起草”；2.10 动词通则：让 Agent 起草 → 后台任务，产出写草稿）：
// 依据不齐置灰并链到补齐处；点了排后台任务、状态行“起草中 / 等模型恢复”，任务完成后回调刷新草稿。接口打桩，只用虚拟客户 BANK-A。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { roles: ["consultant"] } }) }));
const { default: DraftJobButton, draftNote, POLL_MS } = await import("./DraftJob.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) { act(() => root.unmount()); el.remove(); root = null; } for (const k in stub) delete stub[k]; vi.useRealTimers(); });
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  await tick();
  return el;
}
const ST = (over = {}) => ({ job_id: null, status: "", seqs: [], error: "", waiting_model: false, basis_ok: true, basis_missing: [], ...over });
const up = () => { stub.modelStatus = () => Promise.resolve({ unavailable: false, queued: 0 }); stub.kbPrecheck = () => Promise.resolve({ defined: false }); };
const btn = (t) => [...el.querySelectorAll("button")].find((b) => b.textContent.includes(t));

test("issue 2476：依据齐时点“让 Agent 起草本章”排后台任务，不同步等模型", async () => {
  up();
  stub.draftJobState = () => Promise.resolve(ST());
  const calls = [];
  stub.draftJobStart = (...a) => { calls.push(a); return Promise.resolve(ST({ job_id: 7, status: "queued", seqs: [2] })); };
  await render(<DraftJobButton code="BANK-A" dcode="D4" seq={2} />);
  expect(btn("让 Agent 起草本章").disabled).toBe(false);
  await act(async () => { btn("让 Agent 起草本章").click(); });
  await tick();
  expect(calls).toEqual([["BANK-A", "D4", 2]]);
  expect(btn("起草中").disabled).toBe(true);
  expect(el.textContent).toContain("Agent 起草中，完成后写成草稿新版本");
});

test("issue 2476：依据不齐（知识预检本交付件有无知识章节）置灰并给“去补齐”", async () => {
  up();
  stub.kbPrecheck = () => Promise.resolve({ defined: true, product: "dsg", chapters: [{ chapter: "dsg.D4.ch3", status: "blocked" }], gaps: [] });
  stub.draftJobState = () => Promise.resolve(ST());
  await render(<DraftJobButton code="BANK-A" dcode="D4" seq={1} />);
  expect(btn("让 Agent 起草本章").disabled).toBe(true);
  expect(btn("让 Agent 起草本章").title).toContain("依据不齐");
  expect(el.querySelector('[aria-label="去补齐"]')).not.toBeNull();
});

test("issue 2476：进行中轮询状态，完成后回调刷新草稿", async () => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  up();
  let status = "running";
  stub.draftJobState = () => Promise.resolve(ST({ job_id: 7, status, seqs: [1] }));
  const onDone = vi.fn();
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><DraftJobButton code="BANK-A" dcode="D4" seq={1} onDone={onDone} /></MemoryRouter>); });
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
  expect(btn("起草中")).toBeTruthy();
  status = "done";
  await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS); });
  expect(onDone).toHaveBeenCalledTimes(1);
  expect(btn("让 Agent 起草本章").disabled).toBe(false);
});

test("issue 2476：状态行文案——等模型恢复、失败", () => {
  expect(draftNote(ST({ status: "queued", waiting_model: true }))).toContain("恢复后自动继续");
  expect(draftNote(ST({ status: "failed", error: "未配置大模型，不能让 Agent 起草" }))).toContain("未配置大模型");
  expect(draftNote(ST({ status: "done" }))).toBe("");
  expect(draftNote(null)).toBe("");
});
