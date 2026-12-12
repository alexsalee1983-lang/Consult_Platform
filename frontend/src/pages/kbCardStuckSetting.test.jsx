// 六期 #1234 K2 ②：卡住任务（交付链延迟）、修改设置（网关排队）两类卡在单卡处理页里办。接口一律打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["project_manager"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "u1", roles } }) }));
vi.mock("../components/ConfirmDialog.jsx", () => ({ askConfirm: async () => true }));
const { default: KbCard } = await import("./KbCard.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const Tasks = () => <div>我的任务页 {useLocation().state?.notice}</div>;
async function render(path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[path]}><Routes>
      <Route path="/my-tasks" element={<Tasks />} />
      <Route path="/kb/card/:kind" element={<KbCard />} />
    </Routes></MemoryRouter>);
  });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["project_manager"]; });
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));
const type = (node, v) => act(() => {
  const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node), "value").set;
  set.call(node, v);
  node.dispatchEvent(new Event(node.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
});

const RUN = { id: 7, status: "running", error: "", next_step: "gap", steps: [
  { step: "facts", name: "事实清单", status: "done" }, { step: "gap", name: "差距判定", status: "running" }] };

test("卡住任务：卡里看到卡在哪一步，停止这次运行后回我的任务", async () => {
  stub.run = vi.fn(async () => RUN);
  stub.cancelRun = vi.fn(async () => ({ ...RUN, status: "cancelled" }));
  const c = await render("/kb/card/stuck?ref=7&project=BANK-A");
  expect(stub.run).toHaveBeenCalledWith("BANK-A", "7");
  expect(c.textContent).toContain("差距判定");
  expect(c.textContent).toContain("BANK-A");
  expect(c.textContent).not.toContain("/kb/review");
  await act(async () => btn(c, "停止这次运行").click());
  await tick();
  expect(stub.cancelRun).toHaveBeenCalledWith("BANK-A", "7");
  expect(c.textContent).toContain("已收 1 张");
});

test("卡住任务：暂停项目须写理由", async () => {
  stub.run = vi.fn(async () => RUN);
  stub.pauseProject = vi.fn(async () => ({}));
  const c = await render("/kb/card/stuck?ref=7&project=BANK-A");
  expect(btn(c, "暂停项目").disabled).toBe(true);
  await type(c.querySelector("textarea"), "等模型恢复再跑");
  await act(async () => btn(c, "暂停项目").click());
  await tick();
  expect(stub.pauseProject).toHaveBeenCalledWith("BANK-A", "等模型恢复再跑");
});

test("修改设置：系统管理员在卡里改模型绑定，须写理由；敏感项提示走负责人审批", async () => {
  roles = ["sys_admin"];
  stub.myTasks = vi.fn(async () => ({ tasks: [{ kind: "gateway_queue", title: "网关排队 12 个模型调用", situation: "排队 12 个（阈值 10）" }] }));
  stub.configRegistry = vi.fn(async () => ({ layers: [{ key: "runtime", items: [
    { key: "llm_model_standard", label: "标准档模型", value: "m-std", range: "模型名" },
    { key: "llm_model_light", label: "轻量档模型", value: "m-lite", range: "模型名" },
    { key: "kb_eval_gate", label: "评测门", value: true, range: "是 / 否" }] }] }));
  stub.runtimeChange = vi.fn(async () => ({ status: "pending", needs_confirm: true }));
  const c = await render("/kb/card/setting");
  expect(c.textContent).toContain("网关排队 12 个模型调用");
  const opts = [...c.querySelectorAll("select option")].map((o) => o.textContent);
  expect(opts.join()).toContain("标准档模型");
  expect(opts.join()).not.toContain("评测门");          // 只列模型绑定
  expect(btn(c, "提交").disabled).toBe(true);
  await type(c.querySelector("select"), "llm_model_light");
  await type(c.querySelector("input"), "m-lite-2");
  await type(c.querySelector("textarea"), "轻量档排队，换并发更高的模型");
  await act(async () => btn(c, "提交").click());
  await tick();
  expect(stub.runtimeChange).toHaveBeenCalledWith("轻量档排队，换并发更高的模型", { llm_model_light: "m-lite-2" });
  expect(c.textContent).toContain("负责人审批");
});

test("修改设置：不是系统管理员只读", async () => {
  roles = ["project_manager"];
  stub.myTasks = vi.fn(async () => ({ tasks: [] }));
  stub.configRegistry = vi.fn(async () => ({ layers: [] }));
  const c = await render("/kb/card/setting");
  expect(c.textContent).toContain("只读");
  expect(btn(c, "提交")).toBeUndefined();
});
