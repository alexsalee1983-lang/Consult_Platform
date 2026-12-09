// node --test（不引入新依赖）：六期 A143 指标看板一屏经营盘与质量事件改版的取数规则，只用虚拟数据。
import { test } from "node:test";
import assert from "node:assert/strict";
import { northConclusion, redLights, naList, autoShares, sparkPoints, stepProgress, levelBoxes, rootCauses }
  from "./indicatorsBoard.js";

const NOW = new Date("2026-12-07T08:00:00Z");
const M = (key, extra = {}) => ({ key, name: key, status: "trend", value: null, note: "", detail: {}, ...extra });

test("北极星结论：与上一个同长时间窗比", () => {
  assert.equal(northConclusion(31, 22, 90), "▲ 比上一个 90 天多 9 份");
  assert.equal(northConclusion(3, 5, 30), "▼ 比上一个 30 天少 2 份");
  assert.equal(northConclusion(4, 4, 7), "与上一个 7 天持平");
  assert.equal(northConclusion(0, 0, 7), "近 7 天还没有合格交付件");
});

test("三条红线灯：编造条款号、依据查询准确率、未关闭泄漏事件链到质量事件", () => {
  const metrics = [M("fabricated_clauses", { status: "ok", value: 0 }), M("eval_accuracy", { status: "na", note: "还没有跑过对比评测" })];
  const leak = { id: 27, category: "cross_project_leak", status: "contain", level: "P1", contain_due: "2026-12-07T09:20:00Z",
    contained_at: null, overdue: false };
  const other = { id: 28, category: "fact_mismatch", status: "registered", level: null };
  const closed = { ...leak, id: 20, status: "closed" };
  const [fab, acc, lk] = redLights(metrics, [leak, other, closed], NOW);
  assert.deepEqual([fab.tone, fab.title], ["ok", "编造条款号 0 次"]);
  assert.deepEqual([acc.tone, acc.sub], ["na", "还没有跑过对比评测"]);
  assert.equal(lk.tone, "bad");
  assert.equal(lk.title, "泄漏事件 1 起未关闭");
  assert.equal(lk.to, "/quality-incidents?id=27");
  assert.match(lk.sub, /^P1 · 遏制剩 1 小时 20 分/);
  const none = redLights([M("fabricated_clauses", { status: "breach", value: 2 }), M("eval_accuracy", { status: "ok", value: 0.94 })], [], NOW);
  assert.deepEqual(none.map((x) => x.tone), ["bad", "ok", "ok"]);
  assert.equal(none[1].title, "依据查询准确率 94%");
});

test("暂无数据折一行：只列看板上没画的指标", () => {
  const ms = [M("client_review_rounds", { status: "na", name: "客户评审轮次", note: "随客户评审登记" }),
    M("draft_hours", { status: "na" }), M("gb_citations", { value: 3 })];
  assert.deepEqual(naList(ms), ["客户评审轮次（随客户评审登记）"]);
});

test("自动化谁在做：自动、人工、抽检三份，全 0 时给空", () => {
  assert.deepEqual(autoShares({ auto: 78, manual: 15, spot_checks: 7 }).map((x) => x.pct), [78, 15, 7]);
  assert.deepEqual(autoShares({ auto: 0, manual: 0, spot_checks: 0 }), []);
});

test("折线点：空值跳过，最大值在顶", () => {
  assert.equal(sparkPoints([0, null, 2], 100, 50, 0), "0,50 100,0");
  assert.equal(sparkPoints([null, null], 100, 50), "");
});

test("八步进度：已做完的、当前一步，遏制超时当前一步标红", () => {
  assert.deepEqual(stepProgress({ status: "grade", contained_at: null, overdue: true }), ["d", "d", "late", "", "", "", "", ""]);
  assert.deepEqual(stepProgress({ status: "registered" }), ["d", "c", "", "", "", "", "", ""]);
  assert.deepEqual(stepProgress({ status: "closed" }), Array(8).fill("d"));
});

test("分级计数与遏制倒计时、近 90 天根因", () => {
  const items = [
    { id: 1, level: "P1", status: "grade", contain_due: "2026-12-07T09:20:00Z", contained_at: null, overdue: false, created_at: "2026-12-07T05:20:00Z", root_cause: null },
    { id: 2, level: "P2", status: "contain", contain_due: "2026-12-08T00:00:00Z", contained_at: "2026-12-07T01:00:00Z", overdue: false, created_at: "2026-12-06T00:00:00Z", root_cause: null },
    { id: 3, level: "P3", status: "review", created_at: "2026-11-01T00:00:00Z", root_cause: "knowledge" },
    { id: 4, level: "P2", status: "closed", created_at: "2026-11-02T00:00:00Z", root_cause: "knowledge" },
    { id: 5, level: "P1", status: "closed", created_at: "2026-01-01T00:00:00Z", root_cause: "model" },
  ];
  const [p1, p2, p3] = levelBoxes(items, NOW);
  assert.deepEqual([p1.n, p1.hint, p1.hot], [1, "遏制剩 1 小时 20 分", true]);
  assert.deepEqual([p2.n, p2.hint], [1, "均已遏制"]);
  assert.deepEqual([p3.n, p3.hint], [1, "不设遏制时限"]);
  const rc = rootCauses(items, NOW);
  assert.equal(rc.total, 4);                                  // 第 5 条超出 90 天
  assert.deepEqual(rc.parts.map((p) => [p.label, p.value]), [["知识", 2], ["根因待定", 2]]);
});
