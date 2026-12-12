// 六期 #1234 K2：超期汇总、来源确认、批次合并三类卡在单卡处理页里办完，不再落到旧审批队列。接口一律打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["knowledge_admin"];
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
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["knowledge_admin"]; });
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));

test("超期汇总：负责人在卡里看明细（事项、派给、已等天数），不链旧审批队列", async () => {
  roles = ["project_lead"];
  stub.myTasks = vi.fn(async () => ({ tasks: [{ kind: "kb_overdue", title: "知识待办超 7 天未处理 2 条", situation: "待审条目 1 条、来源确认 1 条超过 7 天",
    items: [{ kind: "practice", kind_name: "公司做法确认", title: "KB-SOC-001 v1 值班交接", assignee: "专家甲", days: 9 },
      { kind: "source_confirm", kind_name: "来源确认", title: "来源确认：d30.example.org（1 条）", assignee: "", days: 8 }] }] }));
  const c = await render("/kb/card/overdue");
  expect(c.textContent).toContain("知识待办超时督办");
  expect(c.textContent).toContain("KB-SOC-001 v1 值班交接");
  expect(c.textContent).toContain("专家甲");
  expect(c.textContent).toContain("9 天");
  expect(c.textContent).toContain("该角色任一人可办");
  expect(c.querySelector('a[href^="/kb/review"]')).toBeNull();
});

test("来源确认：只显示任务卡这一组，确认后组没了回我的任务并提示已收 1 张", async () => {
  const groups = [{ group: "d30.example.org", items: [{ id: 7, gap_key: "https://d30.example.org/n/1", kinds: { external: 1 }, score: 1, impact: 5, authority: 1, opened_at: "2026-12-01T00:00:00Z" }] },
    { group: "other.example.org", items: [{ id: 9, gap_key: "https://other.example.org/x", kinds: {}, score: 1, impact: 1, authority: 1, opened_at: "2026-12-01T00:00:00Z" }] }];
  stub.kbConfirmQueue = vi.fn(async () => groups);
  stub.kbConfirmDecide = vi.fn(async () => { groups.shift(); return {}; });
  const c = await render("/kb/card/source?ref=7");
  expect(c.textContent).toContain("d30.example.org/n/1");
  expect(c.textContent).not.toContain("other.example.org");
  await act(async () => c.querySelector('input[aria-label="全选 d30.example.org"]').click());
  await act(async () => btn(c, "确认（1）").click());
  await tick();
  expect(stub.kbConfirmDecide).toHaveBeenCalledWith([7], "approve", null);
  expect(c.textContent).toContain("我的任务页 已收 1 张");
});

test("来源确认：知识专家只读，没有确认按钮", async () => {
  roles = ["knowledge_expert"];
  stub.kbConfirmQueue = vi.fn(async () => [{ group: "d30.example.org", items: [{ id: 7, gap_key: "https://d30.example.org/n/1", kinds: {}, score: 1, impact: 1, authority: 1, opened_at: "2026-12-01T00:00:00Z" }] }]);
  const c = await render("/kb/card/source?ref=7");
  expect(c.textContent).toContain("d30.example.org/n/1");
  expect(btn(c, "确认")).toBeUndefined();
});

test("批次合并：按批次列出条目，卡内逐条审，全部办完回我的任务", async () => {
  roles = ["knowledge_expert"];
  stub.kbQueue = vi.fn(async () => ({ items: [{ id: 31, doc_id: "KB-A", title: "条目甲" }] }));
  stub.kbVersion = vi.fn(async (id) => ({ id, status: "in_review", reviews: [], required_roles: ["content"], created_by: "seed", submitted_by: "seed", source_detail: "公开资料" }));
  stub.kbReview = vi.fn(async () => ({}));
  const c = await render("/kb/card/batch?kind=kb_content&batch=I-TEST-1");
  expect(stub.kbQueue).toHaveBeenCalledWith({ batch: "I-TEST-1" });
  expect(c.textContent).toContain("I-TEST-1");
  expect(c.textContent).toContain("还剩 1 条");
  await act(async () => btn(c, "逐条审").click());
  await tick();
  await act(async () => btn(c, "采纳").click());
  await tick();
  expect(stub.kbReview).toHaveBeenCalledWith(31, "content", "approve", "");
  expect(c.textContent).toContain("我的任务页 已收 1 张");
});

test("批次合并：抽检批次走抽检接口", async () => {
  roles = ["knowledge_expert"];
  stub.kbSamples = vi.fn(async () => ({ items: [{ id: 41, doc_id: "KB-B", title: "条目乙" }, { id: 42, doc_id: "KB-C", title: "条目丙" }] }));
  const c = await render("/kb/card/batch?kind=sample&batch=U1");
  expect(stub.kbSamples).toHaveBeenCalledWith({ batch: "U1" });
  expect(c.textContent).toContain("还剩 2 条");
});
