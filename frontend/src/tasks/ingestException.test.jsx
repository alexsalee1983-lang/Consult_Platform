// #1249：入库流水线例外清单并入“我的任务”——知识管理员一张“入库例外”汇总卡，点卡开抽屉列出各项（类别、条目、批次），
// 条目链到审批队列；整批拒收只列批次号。虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "kadm", roles: ["knowledge_admin"] } }),
}));
const { default: MyTasks } = await import("../pages/MyTasks.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={["/my-tasks"]}><Routes><Route path="/my-tasks" element={<MyTasks />} /></Routes></MemoryRouter>);
  });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const TASK = { kind: "ingest_exception", ref_id: 0, title: "入库例外 3 项待处理", link: "/kb/card/version", project_code: "", impact: 1,
  uncertainty: 0, score: 1, blocked: "", folded: false, returnable: false, fields: [], situation: "核验失败 2、整批拒收 1",
  supplement: "", action: "去查看", impact_text: "", minutes: 15, layer: "week", group: "exception", domain: "knowledge",
  priority: 4, know_type: "", card: [] };
const MINE = { tasks: [TASK], kinds: { ingest_exception: { name: "入库例外", count: 1 } }, quota: 10, pending: 1, minutes: 15,
  auto_done: 0, member_projects: 0, week: null };
const ROWS = { items: [
  { kind: "verify_failed", label: "核验失败", doc_id: "KB-L-0001", version: 2, version_id: 41, batch: "G-ab12" },
  { kind: "rolled_back", label: "整批撤回", doc_id: "KB-L-0002", version: 1, version_id: 42, batch: "G-cd34" },
  { kind: "batch_rejected", label: "整批拒收", batch: "G-ef56", at: "2026-12-11T02:00:00" },
  { kind: "batch_error", label: "入库出错", batch: "G-9a9a", reason: "409：条目已被投毒事件 #7 冻结", at: "2026-12-20T06:18:00" },
  { kind: "expire_flag", label: "到期异常", doc_id: "KB-L-0003", version: 4, version_id: 43, batch: "", tab: "sample" },
] };

test("点卡打开抽屉，列出例外类别、条目和批次，条目链到审批队列", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  stub.kbIngestExceptions = () => Promise.resolve(ROWS);
  const c = await render();
  expect(c.textContent).toContain("入库例外 3 项待处理");
  expect(c.querySelector('dialog[aria-label="入库例外"]')).toBeNull();
  await act(async () => { c.querySelector('button.tk[title="去查看"]').click(); });
  await tick();
  const dlg = c.querySelector('dialog[aria-label="入库例外"]');
  expect(dlg.textContent).toContain("核验失败");
  expect(dlg.textContent).toContain("KB-L-0002 v1");
  expect(dlg.textContent).toContain("G-ef56");
  const hrefs = [...dlg.querySelectorAll("a")].map((a) => a.getAttribute("href"));
  expect(hrefs).toContain("/kb/card/version?version=41");
  expect(dlg.textContent).toContain("到期异常");                     // #1586 总成 6.7：依据层到期异常直达抽检页签
  expect(hrefs).toContain("/kb/card/version?tab=sample&version=43");
});

test("读取失败在抽屉里报错", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  stub.kbIngestExceptions = () => Promise.reject(new Error("网络中断"));
  const c = await render();
  await act(async () => { c.querySelector('button.tk[title="去查看"]').click(); });
  await tick();
  expect(c.querySelector('dialog[aria-label="入库例外"]').textContent).toContain("网络中断");
});

test("入库出错的批次显示说明，可重新提交（issue 1860）", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  stub.kbIngestExceptions = () => Promise.resolve(ROWS);
  const sent = [];
  stub.kbIngestRetry = (b) => { sent.push(b); return Promise.resolve({ job_id: 1 }); };
  const c = await render();
  await act(async () => { c.querySelector('button.tk[title="去查看"]').click(); });
  await tick();
  const dlg = c.querySelector('dialog[aria-label="入库例外"]');
  expect(dlg.textContent).toContain("409：条目已被投毒事件 #7 冻结");
  await act(async () => { [...dlg.querySelectorAll("button")].find((b) => b.textContent === "重新提交").click(); });
  await tick();
  expect(sent).toEqual(["G-9a9a"]);
  expect(dlg.textContent).toContain("已重新提交");
});

test("AC-kact-16：逐条补来源 / 撤回 / 放行，处理后该行显示结果；Agent 拿不准的不出补来源", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  stub.kbIngestExceptions = () => Promise.resolve({ items: [...ROWS.items,
    { kind: "unsure", label: "Agent 拿不准", doc_id: "KB-L-0004", version: 1, version_id: 44, batch: "G-ab12" },
    { kind: "sample_overdue", label: "候选抽检超 3 天", doc_id: "KB-L-0005", version: 1, version_id: 45, batch: "G-ab12" }] });
  const sent = [];
  stub.kbIngestResolve = (id, body) => { sent.push([id, body]); return Promise.resolve({ status: "published" }); };
  const c = await render();
  await act(async () => { c.querySelector('button.tk[title="去查看"]').click(); });
  await tick();
  const dlg = c.querySelector('dialog[aria-label="入库例外"]');
  const row = (doc) => [...dlg.querySelectorAll("tr")].find((tr) => tr.textContent.includes(doc));
  const btn = (tr, name) => [...tr.querySelectorAll("button")].find((b) => b.textContent === name);
  expect(btn(row("KB-L-0004"), "补来源")).toBeUndefined();
  expect(btn(row("KB-L-0005"), "补来源")).toBeUndefined();        // 六期 B88：候选抽检超时可放行，不补来源
  expect(btn(row("KB-L-0005"), "放行")).toBeDefined();
  expect(btn(row("KB-L-0003"), "放行")).toBeUndefined();          // 到期异常仍到抽检页签了结
  await act(async () => { btn(row("KB-L-0001"), "补来源").click(); });
  const input = row("KB-L-0001").querySelector('input[aria-label="来源说明"]');
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  await act(async () => { set.call(input, "示范官网公告"); input.dispatchEvent(new Event("input", { bubbles: true })); });
  await act(async () => { btn(row("KB-L-0001"), "确认补来源").click(); });
  await tick();
  await act(async () => { btn(row("KB-L-0002"), "撤回").click(); });
  await tick();
  await act(async () => { btn(row("KB-L-0004"), "放行").click(); });
  await tick();
  expect(sent).toEqual([[41, { decision: "source", source: "示范官网公告" }], [42, { decision: "withdraw" }],
    [44, { decision: "release" }]]);
  expect(row("KB-L-0001").textContent).toContain("已补来源");
  expect(row("KB-L-0002").textContent).toContain("已撤回");
  expect(row("KB-L-0004").textContent).toContain("已放行");
});
