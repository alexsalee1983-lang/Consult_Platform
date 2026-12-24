// 六期 A156：知识侧单卡处理页——每类卡从我的任务直达、办完回我的任务并提示已收 1 张；负责人审批抽屉批准 / 驳回须写理由。
// 接口一律打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["knowledge_expert"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "u1", roles } }) }));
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
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["knowledge_expert"]; });
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent === text);
const type = async (node, value) => act(async () => {
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(node, value);
  node.dispatchEvent(new Event("input", { bubbles: true }));
});

const DISC = {
  proposals: [
    { ref_id: 11, product: "SOC", stages: ["设计"], hits: 4, title: "新增槽位提议：SOC（设计）零命中 4 次" },
    { ref_id: 12, product: "SOC", stages: ["分析"], hits: 2, title: "新增槽位提议：SOC（分析）零命中 2 次" },
    { ref_id: 13, product: "IRE", stages: ["设计"], hits: 3, title: "新增槽位提议：IRE（设计）" }],
  changes: [{ ref_id: 22, key: "SOC:D6.ch2:S1", kind: "remove", label: "删减", product: "SOC", old: { need: 2, required: true }, new: null }],
};

test("黄金样例：任务卡直达只显示这一张，认可后回我的任务并提示已收 1 张", async () => {
  stub.kbGolden = vi.fn(async () => ({ cards: [{ ref_id: 44, slot: "SOC.D4.ch3", score: 0.9, why: "不足 3 份", title: "黄金样例认可：SOC.D4.ch3" },
    { ref_id: 45, slot: "SOC.D4.ch4", score: 0.8, why: "x", title: "黄金样例认可：SOC.D4.ch4" }] }));
  stub.kbDecideGolden = vi.fn(async () => ({}));
  const c = await render("/kb/card/golden?ref=44");
  expect(c.textContent).toContain("我的任务 / 审批认可");
  expect(c.textContent).toContain("SOC.D4.ch3");
  expect(c.textContent).not.toContain("SOC.D4.ch4");
  await act(async () => btn(c, "认可").click());
  expect(stub.kbDecideGolden).toHaveBeenCalledWith(44, "accept");
  expect(c.textContent).toContain("我的任务页 已收 1 张");
});

test("规则校准：不采纳也算办完", async () => {
  stub.kbCalibration = vi.fn(async () => ({ cards: [{ ref_id: 33, n: 4, diverged: 3, title: "规则校准：SOC.D6.ch2 规则偏松（3/4）" }] }));
  stub.kbDecideCalibration = vi.fn(async () => ({}));
  const c = await render("/kb/card/calibration?ref=33");
  expect(c.textContent).toContain("3/4");
  await act(async () => btn(c, "不采纳").click());
  expect(stub.kbDecideCalibration).toHaveBeenCalledWith(33, "dismiss");
  expect(c.textContent).toContain("已收 1 张");
});

test("新增槽位提议：同产品一张卡含多条，逐条办完才回我的任务", async () => {
  stub.kbDiscovery = vi.fn(async () => DISC);
  stub.kbDecideProposal = vi.fn(async () => ({}));
  const c = await render("/kb/card/proposal?product=SOC");
  expect(c.querySelectorAll("section[aria-label^='新增槽位提议']").length).toBe(2);   // 不含 IRE
  await act(async () => btn(c, "采纳").click());
  expect(stub.kbDecideProposal).toHaveBeenCalledWith(11, "accept");
  expect(c.textContent).not.toContain("我的任务页");
  await act(async () => btn(c, "不采纳").click());
  expect(stub.kbDecideProposal).toHaveBeenCalledWith(12, "dismiss");
  expect(c.textContent).toContain("已收 1 张");
});

test("槽位删减：认可须写理由", async () => {
  stub.kbDiscovery = vi.fn(async () => DISC);
  stub.kbApproveSlotChange = vi.fn(async () => ({}));
  const c = await render("/kb/card/change?ref=22");
  expect(c.textContent).toContain("need 2 · 必需 → 已删除");
  expect(btn(c, "认可").disabled).toBe(true);
  await type(c.querySelector('textarea[aria-label="认可理由"]'), "已由 S2 覆盖");
  await act(async () => btn(c, "认可").click());
  expect(stub.kbApproveSlotChange).toHaveBeenCalledWith(22, "已由 S2 覆盖");
  expect(c.textContent).toContain("已收 1 张");
});

test("本体变更：认可可带检查点目标", async () => {
  stub.kbLinkPool = vi.fn(async () => ({ pool: {}, cards: [{ ref_id: 55, product: "SOC", control: "C9", control_name: "日志留存",
    size: 5, reason: "同类条目无处可挂", title: "本体变更：SOC C9 新增检查点" }] }));
  stub.kbDecideOntologyChange = vi.fn(async () => ({}));
  const c = await render("/kb/card/pool?ref=55");
  expect(c.textContent).toContain("待挂载 5 条");
  await act(async () => btn(c, "认可").click());
  expect(stub.kbDecideOntologyChange).toHaveBeenCalledWith(55, "accept", "");
  expect(c.textContent).toContain("已收 1 张");
});

test("本体变更：差异视图左现行检查点、右多出新检查点，目标随输入更新（总成 6.0 第 5 条）", async () => {
  stub.kbLinkPool = vi.fn(async () => ({ pool: {}, cards: [{ ref_id: 56, product: "SOC", control: "C9", control_name: "日志留存",
    size: 3, reason: "", title: "本体变更：SOC C9 新增检查点", next_checkpoint: "C9.p3",
    checkpoints: [{ code: "C9.p1", objective: "核对日志留存期限" }, { code: "C9.p2", objective: "核对日志完整性" }] }] }));
  const c = await render("/kb/card/pool?ref=56");
  const diff = c.querySelector('[aria-label="差异视图"]');
  expect(diff).not.toBeNull();
  expect(diff.textContent).toContain("1 处差异");
  const left = diff.querySelector('[aria-label="现行检查点"]');
  const right = diff.querySelector('[aria-label="认可后"]');
  expect(left.textContent).toContain("C9.p2 核对日志完整性");
  expect(left.textContent).not.toContain("C9.p3");
  expect(right.textContent).toContain("C9.p3 （检查点目标待填）");
  await type(c.querySelector("textarea"), "核对日志集中存储");
  expect(right.textContent).toContain("C9.p3 核对日志集中存储");
});

test("本体变更待核对（工作项1264）：知识管理员看编号、措辞、作者，核对通过或退回", async () => {
  roles = ["knowledge_admin"];
  const CHECKS = [{ checkpoint: "SOC.C9.p1", product: "SOC", control: "C9", author: "u2", objective: "核对交接班工单闭环" },
    { checkpoint: "SOC.C9.p2", product: "SOC", control: "C9", author: "u1", objective: "核对告警分级" }];
  stub.kbLinkPool = vi.fn(async () => ({ pool: {}, cards: [], checks: CHECKS }));
  stub.kbCheckOntologyChange = vi.fn(async () => ({}));
  let c = await render("/kb/card/pool-check?ref=SOC.C9.p2");
  expect(c.textContent).toContain("SOC.C9.p2");
  expect(c.textContent).toContain("作者不能自审");
  expect(btn(c, "核对通过")).toBeUndefined();
  act(() => root.unmount()); el.remove();
  c = await render("/kb/card/pool-check?ref=SOC.C9.p1");
  expect(c.textContent).toContain("核对交接班工单闭环");
  expect(c.textContent).toContain("u2");
  expect(c.textContent).not.toContain("SOC.C9.p2");
  await act(async () => btn(c, "退回").click());
  expect(stub.kbCheckOntologyChange).toHaveBeenCalledWith("SOC.C9.p1", false);
  expect(c.textContent).toContain("已收 1 张");
});

const TRIAL = { last: null, pending: 1, cards: [{ ref_id: 66, deviated: 3, judged: 6, title: "规则变更待审：试写校准偏差 3/6 格",
  suggestions: [{ key: "reconcile.trusted_grades.方法", current: ["candidate", "usable"], proposed: ["recommended"], reason: "可写判断偏松" }] }] };

test("负责人审批抽屉：批准须写理由，批准后回我的任务", async () => {
  roles = ["project_lead"];
  stub.kbTrialCalibration = vi.fn(async () => TRIAL);
  stub.kbDecideTrial = vi.fn(async () => ({}));
  const c = await render("/kb/card/trial?ref=66");
  expect(c.querySelector("dialog[open]")).not.toBeNull();
  expect(c.textContent).toContain("reconcile.trusted_grades.方法");
  expect(btn(c, "批准").disabled).toBe(true);
  expect(btn(c, "驳回").disabled).toBe(true);
  await type(c.querySelector('textarea[aria-label="理由"]'), "偏差可信");
  await act(async () => btn(c, "批准").click());
  expect(stub.kbDecideTrial).toHaveBeenCalledWith(66, "accept", "偏差可信");
  expect(c.textContent).toContain("已收 1 张");
});

test("负责人审批抽屉：驳回带理由；接口报错留在抽屉显示错误", async () => {
  roles = ["project_lead"];
  stub.kbTrialCalibration = vi.fn(async () => TRIAL);
  stub.kbDecideTrial = vi.fn(async () => { throw new Error("理由含机密级内容，请改写"); });
  const c = await render("/kb/card/trial?ref=66");
  await type(c.querySelector('textarea[aria-label="理由"]'), "样本太少");
  await act(async () => btn(c, "驳回").click());
  expect(stub.kbDecideTrial).toHaveBeenCalledWith(66, "dismiss", "样本太少");
  expect(c.textContent).toContain("理由含机密级内容");
  expect(c.textContent).not.toContain("我的任务页");
});

test("试写校准卡：非负责人只读，没有批准按钮", async () => {
  roles = ["knowledge_expert"];
  stub.kbTrialCalibration = vi.fn(async () => TRIAL);
  const c = await render("/kb/card/trial?ref=66");
  expect(btn(c, "批准")).toBeUndefined();
  expect(c.textContent).toContain("由业务负责人处理");
});

test("卡已处理：空态带回我的任务；加载失败：统一出错态带重试", async () => {
  stub.kbGolden = vi.fn(async () => ({ cards: [] }));
  let c = await render("/kb/card/golden?ref=44");
  expect(c.textContent).toContain("这张卡已处理");
  expect(c.querySelector('a[href="/my-tasks"]')).not.toBeNull();
  act(() => root.unmount()); el.remove();
  stub.kbCalibration = vi.fn(async () => { throw new Error("网络不通"); });
  c = await render("/kb/card/calibration?ref=1");
  expect(c.textContent).toContain("加载失败：网络不通");
  expect(btn(c, "重试")).not.toBeUndefined();
});

test("v4 自检：单卡页文案不出现禁用词", async () => {
  const src = (await import("./KbCard.jsx?raw")).default;
  expect(src).not.toMatch(/可写率|商机|⛔|够写|有短板|把握不大|够不够|(?<![A-Z])D[1-8]|运行与审计|项目首页/);
});

test("产品基线差异审阅（#2157 C8）：左现行基线右候选，认可后回我的任务；退回带理由", async () => {
  const card = { ref_id: 77, title: "产品基线差异审阅：DSG · 问卷", product: "DSG", baseline: "问卷", trigger: "项目里改过",
    basis: ["DSG.A1"], diff: ["-是否制定分类分级制度？", "+是否制定并发布分类分级制度？"], experts: ["u1"] };
  stub.kbBaselineReview = vi.fn(async () => ({ cards: [card, { ...card, ref_id: 78, title: "产品基线差异审阅：DSG · 资料清单" }] }));
  stub.kbDecideBaselineReview = vi.fn(async () => ({}));
  let c = await render("/kb/card/baseline?ref=77");
  expect(c.textContent).toContain("左 现行基线 · 右 候选");
  expect(c.querySelector('[aria-label="现行基线"]').textContent).toContain("是否制定分类分级制度？");
  expect(c.querySelector('[aria-label="候选"]').textContent).toContain("并发布");
  expect(c.textContent).not.toContain("资料清单");
  expect(c.textContent).toContain("不阻塞发布");
  await act(async () => btn(c, "认可").click());
  expect(stub.kbDecideBaselineReview).toHaveBeenCalledWith(77, "accept", "");
  expect(c.textContent).toContain("我的任务页 已收 1 张");
  act(() => root.unmount()); el.remove();
  c = await render("/kb/card/baseline?ref=78");
  await type(c.querySelector("textarea"), "改写只适用本项目");
  await act(async () => btn(c, "退回").click());
  expect(stub.kbDecideBaselineReview).toHaveBeenLastCalledWith(78, "return", "改写只适用本项目");
});
