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
  await act(async () => btn(c, "加入白名单（1）").click());
  await tick();
  expect(stub.kbConfirmDecide).toHaveBeenCalledWith([7], "approve", null);
  expect(c.textContent).toContain("我的任务页 已收 1 张");
});

test("AC-kact-05：来源确认（总成 6.10 D1）：卡内三个动作——加入白名单 / 不采 / 转法务；转法务带 legal", async () => {
  const groups = [{ group: "d30.example.org", items: [{ id: 7, gap_key: "https://d30.example.org/n/1", kinds: {}, score: 1, impact: 1, authority: 1, opened_at: "2026-12-01T00:00:00Z" }] }];
  stub.kbConfirmQueue = vi.fn(async () => groups);
  stub.kbConfirmDecide = vi.fn(async () => { groups.shift(); return {}; });
  const c = await render("/kb/card/source?ref=7");
  for (const t of ["加入白名单（0）", "不采", "转法务"]) expect(btn(c, t)).toBeDefined();
  await act(async () => c.querySelector('input[aria-label="全选 d30.example.org"]').click());
  await act(async () => btn(c, "转法务").click());
  await tick();
  expect(stub.kbConfirmDecide).toHaveBeenCalledWith([7], "legal", null);
  expect(c.textContent).toContain("我的任务页 已收 1 张");
});

test("来源确认：知识专家只读，没有确认按钮", async () => {
  roles = ["knowledge_expert"];
  stub.kbConfirmQueue = vi.fn(async () => [{ group: "d30.example.org", items: [{ id: 7, gap_key: "https://d30.example.org/n/1", kinds: {}, score: 1, impact: 1, authority: 1, opened_at: "2026-12-01T00:00:00Z" }] }]);
  const c = await render("/kb/card/source?ref=7");
  expect(c.textContent).toContain("d30.example.org/n/1");
  expect(btn(c, "加入白名单")).toBeUndefined();
  expect(btn(c, "转法务")).toBeUndefined();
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

// issue 1586（总成 6.0 第 5 条）：卡内审阅视图
const agent = (role, decision, comment = "") => ({ reviewer: "agent", review_role: role, decision, comment, findings: {}, created_at: "2026-12-17T00:00:00" });

test("认可视图：条目、出处、知识审核 Agent 意见同卡展示，再认可或退回", async () => {
  roles = ["knowledge_expert"];
  stub.kbQueue = vi.fn(async () => ({ items: [{ id: 51, doc_id: "KB-P", title: "值班交接做法" }] }));
  stub.kbVersion = vi.fn(async (id) => ({ id, status: "in_review", summary: "BANK-A 虚拟值班交接要点", body: "正文甲", source_detail: "公司内部制度改造", ref_document: "",
    reviews: [agent("agent", "approve", "未见问题")], required_roles: ["content"], created_by: "seed", submitted_by: "seed" }));
  const c = await render("/kb/card/batch?kind=kb_content&batch=I-TEST-2");
  await act(async () => btn(c, "逐条审").click());
  await tick();
  const v = c.querySelector("[aria-label='认可视图']");
  expect(v.textContent).toContain("BANK-A 虚拟值班交接要点");
  expect(v.textContent).toContain("出处：公司内部制度改造");
  expect(v.textContent).toContain("建议通过");
  expect(v.textContent).toContain("未见问题");
  expect(btn(c, "退回")).toBeTruthy();
});

test("抽检视图：左原文右 Agent 意见；没有 Agent 意见时提示自行判断", async () => {
  roles = ["knowledge_expert"];
  stub.kbSamples = vi.fn(async () => ({ items: [{ id: 61, doc_id: "KB-S", title: "条文甲", reviews: [] }] }));
  stub.kbVersion = vi.fn(async (id) => ({ id, body: "第一条 原文", source_detail: "公开标准", reviews: [] }));
  const c = await render("/kb/card/batch?kind=sample&batch=U2");
  await act(async () => btn(c, "逐条审").click());
  await tick();
  expect(c.querySelector("[aria-label='原文']").textContent).toContain("第一条 原文");
  expect(c.querySelector("[aria-label='Agent 意见']").textContent).toContain("自行判断");
  expect(btn(c, "同意 Agent 意见")).toBeUndefined();
});

test("抽检批次：同意 Agent 意见只批 Agent 建议通过的，其余留给人", async () => {
  roles = ["knowledge_expert"];
  stub.kbSamples = vi.fn(async () => ({ items: [
    { id: 71, doc_id: "KB-1", title: "甲", reviews: [agent("sample_agent", "approve")] },
    { id: 72, doc_id: "KB-2", title: "乙", reviews: [agent("sample_agent", "reject")] },
    { id: 73, doc_id: "KB-3", title: "丙", reviews: [agent("sample_agent", "approve")] }] }));
  stub.kbSample = vi.fn(async () => ({}));
  const c = await render("/kb/card/batch?kind=sample&batch=U3");
  await act(async () => btn(c, "同意 Agent 意见（2 条）").click());
  await tick();
  expect(stub.kbSample.mock.calls).toEqual([[71, "pass", "同意 Agent 意见"], [73, "pass", "同意 Agent 意见"]]);
  expect(c.textContent).toContain("还剩 1 条");
  expect(btn(c, "同意 Agent 意见")).toBeUndefined();
});

test("抽检批次：全部是 Agent 建议通过的，一键批完回我的任务", async () => {
  roles = ["knowledge_expert"];
  stub.kbSamples = vi.fn(async () => ({ items: [{ id: 81, doc_id: "KB-9", title: "丁", reviews: [agent("sample_agent", "approve")] }] }));
  stub.kbSample = vi.fn(async () => ({}));
  const c = await render("/kb/card/batch?kind=sample&batch=U4");
  await act(async () => btn(c, "同意 Agent 意见").click());
  await tick();
  expect(c.textContent).toContain("我的任务页 已收 1 张");
});

const DUAL = { conflict: true, checks_diff: ["no_addition"],
  first: { model: "模型甲", family: "A", passed: true, conclusion: "通过" },
  second: { model: "模型乙", family: "B", passed: false, conclusion: "存疑" } };
const dualVersion = { id: 7, doc_id: "KB-BANK-A-001", version: 2, title: "值班交接", status: "in_review", summary: "交接要点",
  body: "正文", reviews: [{ review_role: "agent", decision: "flag", findings: { dual: DUAL } }] };

test("裁决视图：两家模型意见并排，选一方 + 理由；以存疑一方为准即退回，办完回我的任务", async () => {
  roles = ["knowledge_expert"];
  stub.kbVersion = vi.fn(async () => dualVersion);
  stub.kbReview = vi.fn(async () => ({}));
  const c = await render("/kb/card/arbitrate?ref=7");
  expect(stub.kbVersion).toHaveBeenCalledWith("7");
  expect(c.querySelector('[aria-label="甲方意见"]').textContent).toContain("模型甲");
  expect(c.querySelector('[aria-label="乙方意见"]').textContent).toContain("存疑");
  expect(c.textContent).toContain("分歧在：不添加要求");
  expect(btn(c, "先选").disabled).toBe(true);
  await act(async () => btn(c, "以乙方为准").click());
  const ta = c.querySelector('[aria-label="裁决理由"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "确实添加了要求");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => btn(c, "裁决：退回").click());
  await tick();
  expect(stub.kbReview).toHaveBeenCalledWith(7, "content", "reject", "裁决：以乙方为准。确实添加了要求");
  expect(c.textContent).toContain("我的任务页");
});

test("裁决视图：已不冲突（或已处理）显示空态", async () => {
  roles = ["knowledge_expert"];
  stub.kbVersion = vi.fn(async () => ({ ...dualVersion, status: "published" }));
  const c = await render("/kb/card/arbitrate?ref=7");
  expect(c.textContent).toContain("这张裁决卡已处理");
});
