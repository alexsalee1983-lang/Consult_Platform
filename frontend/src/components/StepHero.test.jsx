// issue 2008（60-v10 p59-* 逐屏对照）：工序页英雄区——确认事项环、异议处理环、取舍表决条、材料就绪条、交付件清单环、领域 × 来源热图、
// 导入流水线、严格保护摘要卡数字。接口打桩，只用虚拟客户
import { readFileSync } from "node:fs";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => (stub[k] || (() => new Promise(() => {})))(...a) }),
}));
const { meetingParts, MeetingRing, VoteBars, readyRows, delivParts, DelivRing, Steps } = await import("./StepHero.jsx");
const { heatRows, HEAT_COLS } = await import("../pages/FactsPage.jsx");
const { benchTabs } = await import("../bench/benches.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  await tick();
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = null; for (const k in stub) delete stub[k]; });
const src = (p) => readFileSync(new URL(p, import.meta.url), "utf-8");
const val = (parts, label) => parts.find((p) => p.label.startsWith(label)).value;

test("启动会确认事项环：确认 / 改为 / 待定 / 记为变更 / 未点 按会议条目算", async () => {
  const items = [{ result: "confirm" }, { result: "confirm" }, { result: "change" }, { result: "pending" }, { result: "confirm", as_change: true }, { result: null }];
  const parts = meetingParts("kickoff", items);
  expect([val(parts, "确认"), val(parts, "改为"), val(parts, "待定"), val(parts, "记为变更"), val(parts, "未点")]).toEqual([2, 1, 1, 1, 1]);
  const c = await render(<MeetingRing kind="kickoff" items={items} />);
  expect(c.querySelector('[aria-label="确认事项环"]').textContent).toContain("确认事项环 · 6 项");
});

test("中期汇报会异议处理环只算 K 类发现；没有条目不出环；月度例会不出环", async () => {
  const items = [{ category: "K", result: "accept" }, { category: "K", result: "reword" }, { category: "K", result: "evidence" }, { category: "K", result: null }, { category: "L", result: "none" }];
  const parts = meetingParts("mid", items);
  expect([val(parts, "接受"), val(parts, "改措辞"), val(parts, "补证"), val(parts, "待处理")]).toEqual([1, 1, 1, 1]);
  let c = await render(<MeetingRing kind="mid" items={items} />);
  expect(c.textContent).toContain("异议处理环");
  act(() => root.unmount()); el.remove();
  c = await render(<><MeetingRing kind="mid" items={[]} /><MeetingRing kind="monthly" items={items} /></>);
  expect(c.textContent).toBe("");
});

test("取舍表决条：选定项标“客户选定”，未选的题标待定进离线确认表", async () => {
  stub.tradeoffs = async () => ({ questions: [
    { id: 1, title: "分类分级推进方式", choice: "B", options: [{ key: "A", text: "全行一步到位" }, { key: "B", text: "先核心系统" }] },
    { id: 2, title: "数据安全组织", choice: "", options: [{ key: "A", text: "设专职部门" }, { key: "B", text: "挂靠信息科技部" }] },
  ] });
  const c = await render(<VoteBars code="BANK-A" />);
  const box = c.querySelector('[aria-label="取舍表决条"]');
  expect(box.textContent).toContain("已选定 1 · 待定 1");
  expect(box.textContent).toContain("待定 → 进离线确认表");
  expect(box.textContent).toContain("客户选定，回流写进项目全景");
});

test("材料就绪条：未签按存疑与前置分色，D1 签署后全部已定稿", () => {
  const tabs = benchTabs("kick");
  const d = { items: [{ key: "ppt" }, { key: "confirm_sheet" }, { key: "notice" }], rail: { doubts: [{ key: "x" }] }, export: { ready: false } };
  const rows = readyRows(d, tabs);
  expect(rows.map((r) => r[0])).toEqual(tabs.map((t) => t.name));
  expect(rows.find((r) => r[0] === "待确认事项")[1]).toBe("mine");
  expect(rows.find((r) => r[0] === "资料清单")[1]).toBe("bad");
  expect(readyRows({ ...d, export: { ready: true } }, tabs).every((r) => r[1] === "done")).toBe(true);
});

test("交付件清单环：已签署 / 待审核 / 起草中 / 未开始，放弃的不算；验收单模板一栏", async () => {
  const list = [{ code: "D1", status: "signed" }, { code: "D2", status: "review" }, { code: "D3", status: "drafting" }, { code: "D4", status: "not_started" }, { code: "D5", status: "signed", dropped: true }];
  expect(delivParts(list).map((p) => p.value)).toEqual([1, 1, 1, 1]);
  stub.project = async () => ({ deliverables: list });
  const c = await render(<DelivRing code="BANK-A" />);
  const box = c.querySelector('[aria-label="交付件清单环"]');
  expect(box.textContent).toContain("交付件清单环 · 4 份");
  expect(box.textContent).toContain("验收单");
});

test("领域 × 来源热图：按问卷 / 访谈 / 资料 / 观察计数，冲突格标红框", () => {
  const facts = [{ domain: "访问与日志", channel: "self", source: "self" }, { domain: "访问与日志", channel: "onsite", source: "oral", conflict: true },
    { domain: "访问与日志", channel: "prefill", source: "document" }, { domain: "个人信息", channel: "onsite", source: "evidence" }];
  const rows = heatRows(facts);
  expect(HEAT_COLS).toEqual(["问卷", "访谈", "资料", "观察"]);
  expect(rows[0]).toEqual(["访问与日志", [[1, false], [1, true], [1, false], [0, false]]]);
  expect(rows[1]).toEqual(["个人信息", [[0, false], [0, false], [0, false], [1, false]]]);
});

test("步骤条按状态上色；各工序页挂上英雄区", async () => {
  const c = await render(<Steps label="流水线" steps={[["机密级检测", "done"], ["编号对位", "mine"], ["写回", "wait"]]} />);
  expect([...c.querySelectorAll('[role="listitem"]')].map((x) => x.dataset.st)).toEqual(["done", "mine", "wait"]);
  expect(src("./MeetingTabs.jsx")).toContain("<MeetingRing");
  expect(src("../pages/ProjectPages.jsx")).toMatch(/n4-meet" && <VoteBars/);
  expect(src("./KickoffPack.jsx")).toContain("<ReadyBar");
  expect(src("./SlidesPage.jsx")).toContain("c.closing && <DelivRing");
  expect(src("../pages/FactsPage.jsx")).toContain("<DomSrcHeat");
  expect(src("./ImportPanel.jsx")).toContain("导入流水线");
  expect(src("./StrictCards.jsx")).toContain("摘要卡导入流程");
});
