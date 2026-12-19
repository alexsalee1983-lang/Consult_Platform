// 六期 A97 续（#916，54-v4）：从任务卡进来是单卡工作页（无七页签、无列表），办完回我的任务；退回必填理由（F19）。
// 接口打桩，只用虚拟数据。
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
  useAuth: () => ({ status: "ok", user: { username: "km1", roles: ["knowledge_admin"] } }),
}));

const { default: KbReview } = await import("./KbReview.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(url) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[url]}><Routes>
      <Route path="/kb/review" element={<KbReview />} />
      <Route path="/my-tasks" element={<div>我的任务页</div>} />
    </Routes></MemoryRouter>);
  });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const V = { id: 7, doc_id: "L2-SOC-007", version: 1, title: "值班交接要点", status: "in_review", source_type: "public",
  deid_status: "not_needed", body: "## 交接\n虚拟正文", summary: "", change_note: "", diff: [], reviews: [], citations: [],
  similar: [], required_roles: ["content", "compliance"], created_by: "e1", submitted_by: "e1" };
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent === t);

test("带 version 进来是单卡：没有页签和版本列表，有回我的任务", async () => {
  stub.kbVersion = vi.fn(async () => V);
  const c = await render("/kb/review?version=7");
  await flush();
  expect(stub.kbVersion).toHaveBeenCalledWith(7);
  expect(c.querySelector("[role=tablist]")).toBeNull();
  expect(c.querySelector("[aria-label=版本列表]")).toBeNull();
  expect(c.textContent).toContain("值班交接要点");
  expect([...c.querySelectorAll("a")].some((a) => a.getAttribute("href") === "/my-tasks")).toBe(true);
});

test("退回不写理由不提交；写了理由提交后回我的任务", async () => {
  stub.kbVersion = async () => V;
  stub.kbReview = vi.fn(async () => ({ ...V, status: "rejected" }));
  const c = await render("/kb/review?version=7");
  await flush();
  await act(async () => btn(c, "退回").click());
  expect(stub.kbReview).not.toHaveBeenCalled();
  expect(c.textContent).toContain("退回须写理由");
  const input = c.querySelector("[aria-label=审核] input");
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  await act(async () => { set.call(input, "来源说明不足"); input.dispatchEvent(new Event("input", { bubbles: true })); });
  await act(async () => btn(c, "退回").click());
  await act(async () => [...document.querySelectorAll("dialog.confirm-dlg button")].find((b) => b.textContent === "确认").click());   // A159：确认弹窗
  await flush();
  expect(stub.kbReview).toHaveBeenCalledWith(7, "compliance", "reject", "来源说明不足");
  expect(c.textContent).toContain("我的任务页");
});

test("采纳后回我的任务", async () => {
  stub.kbVersion = async () => V;
  stub.kbReview = vi.fn(async () => V);
  const c = await render("/kb/review?version=7");
  await flush();
  await act(async () => btn(c, "采纳").click());
  await flush();
  expect(stub.kbReview).toHaveBeenCalledWith(7, "compliance", "approve", "");
  expect(c.textContent).toContain("我的任务页");
});

test("不带 version 仍是知识管理员看例外的列表页", async () => {
  stub.kbQueue = async () => ({ items: [], total: 0 });
  const c = await render("/kb/review");
  await flush();
  expect(c.querySelector("[role=tablist]")).not.toBeNull();
});

// #1586 总成 6.7：到期异常复核卡——差异视图左上次复审时的版本、右现行版本 + 本周期信号
test("到期异常复核卡用差异视图：左上次复审时的版本，右现行版本 + 本周期信号", async () => {
  stub.kbVersion = async () => ({ ...V, status: "published", version: 2, recheck_state: "pending", expiry_diff: true,
    recheck_reason: "到期复核：签字改动 2 处（删引用 1、改写 1），顾问反馈“过时 / 不对” 0 条；需人工复核",
    diff: ["--- v1", "+++ v2", "@@ -1,2 +1,2 @@", " 第一行", "-第二行", "+第二行改过"] });
  const c = await render("/kb/review?version=7&tab=recheck");
  await flush();
  const labels = [...c.querySelectorAll("[aria-label]")].map((x) => x.getAttribute("aria-label"));
  expect(labels).toEqual(expect.arrayContaining(["上次复审时的版本", "现行版本 + 本周期信号"]));
  expect(c.textContent).toContain("到期复核：签字改动 2 处");
});
