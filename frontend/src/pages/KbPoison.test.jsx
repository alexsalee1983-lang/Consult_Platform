// 五期 #632：投毒处置卡、入库报警卡要有能点进去的页面。接口一律打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", () => ({ useAuth: () => ({ user: { username: "kadmin", roles: ["knowledge_admin"] } }) }));
const { default: KbPoison } = await import("./KbPoison.jsx");
const { AlarmPanel } = await import("./KbSources.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));

const INC = { id: 7, trigger_label: "人工报告", scope_label: "批次", scope_value: "B-TEST-01", submitter: "u1",
  status: "frozen", status_label: "已冻结，待知识管理员核实", escalated: false, items: 2, frozen: 2,
  proposal: "", proposal_label: "", created_at: "2026-12-01T02:00:00Z" };

test("投毒事件：列表点开详情，知识管理员提处置意见", async () => {
  stub.kbPoisonList = vi.fn(async () => [INC]);
  stub.kbPoisonDetail = vi.fn(async () => ({ ...INC, affected: [
    { doc_id: "KB-X-1", title: "虚拟条目甲", derived: false, frozen: true, usage: {} }], submitter_record: null }));
  stub.kbPoisonPropose = vi.fn(async () => ({ ...INC, status: "proposed", proposal: "clear" }));
  const c = await render(<KbPoison />);
  expect(c.textContent).toContain("B-TEST-01");
  await act(async () => c.querySelector("tbody tr").click());
  expect(stub.kbPoisonDetail).toHaveBeenCalledWith(7);
  expect(c.textContent).toContain("虚拟条目甲");
  await act(async () => btn(c, "提议清除").click());
  expect(stub.kbPoisonPropose).toHaveBeenCalledWith(7, "clear", [], "");
});

test("投毒事件：后端 403 文案原样提示", async () => {
  stub.kbPoisonList = vi.fn(async () => { throw new Error("只有知识管理员、咨询业务负责人能查看投毒事件"); });
  const c = await render(<KbPoison />);
  expect(c.textContent).toContain("只有知识管理员、咨询业务负责人能查看投毒事件");
});

test("入库报警：列出未处理报警，点已处理后消失", async () => {
  stub.kbAlarms = vi.fn(async () => [{ id: 3, label: "连续核验失败", count: 4, batches: ["B1", "B2"] }]);
  stub.kbAlarmResolve = vi.fn(async () => ({}));
  const c = await render(<AlarmPanel />);
  expect(c.textContent).toContain("连续核验失败");
  stub.kbAlarms = vi.fn(async () => []);
  await act(async () => btn(c, "已处理").click());
  expect(stub.kbAlarmResolve).toHaveBeenCalledWith(3);
  expect(c.textContent).not.toContain("连续核验失败");
});

test("自动发布暂停卡：显示抽检计数、样本编号与结论、Agent 意见摘要；已恢复卡可点已处理", async () => {
  stub.kbAlarms = vi.fn(async () => [
    { id: 7, kind: "pause_platform", label: "自动发布暂停（平台核验）", count: 1, batches: [],
      counts: { checked: 20, failed: 3, fail_max: 0.1, samples: [{ doc_id: "KB-REG-001", state: "failed" }],
                agent: { passed: 17, failed: 3, unsure: 0, notes: ["条号与原件不一致"] } } },
    { id: 8, kind: "resume_agent", label: "自动发布已恢复（知识审核 Agent）", count: 1, batches: [],
      counts: { checked: 20, failed: 1, fail_max: 0.1 } },
  ]);
  stub.kbAlarmResolve = vi.fn(async () => ({}));
  const c = await render(<AlarmPanel />);
  expect(c.textContent).toContain("最近 20 次抽检不通过 3 次（上限 10%）");
  expect(c.textContent).toContain("KB-REG-001 不通过");
  expect(c.textContent).toContain("问题：条号与原件不一致");
  expect(c.textContent).toContain("自动发布已恢复（知识审核 Agent）");
  expect(c.textContent).not.toContain("连续 1 批");
});

test("issue 2099 回传批次连续失败卡：显示批次号与原因", async () => {
  stub.kbAlarms = vi.fn(async () => [
    { id: 9, kind: "return_stuck", label: "回传批次连续失败，已暂停重试", count: 1, batches: ["20261220-301e537e-p10"],
      counts: { reason: "同一回传批次连续导入失败，已暂停重试" } },
  ]);
  const c = await render(<AlarmPanel />);
  expect(c.textContent).toContain("20261220-301e537e-p10");
  expect(c.textContent).toContain("同一回传批次连续导入失败，已暂停重试");
});
