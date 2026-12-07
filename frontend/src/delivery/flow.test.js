import { test } from "node:test";
import assert from "node:assert/strict";
import { currentMeeting, flowNodes, label, MEETINGS, nextMeetingNode, NODES, nodeHref, STAGES, stageStates, staleOf } from "./flow.js";

const P = { deliverables: ["D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8"].map((code) => ({ code, status: "not_started" })) };
const PANO = { current: "c1", nodes: [], columns: [
  { id: "c0", name: "启动", status: "done" }, { id: "c1", name: "调研", status: "cur" }, { id: "c2", name: "分析", status: "next" },
  { id: "c3", name: "设计", status: "next" }, { id: "c4", name: "验收", status: "next" }] };
const by = (ns, no) => ns.find((n) => n.no === no);

test("骨架：6 阶段 21 节点，5 个客户会议节点，编号连续，每个节点都归到某阶段和某场会", () => {
  assert.equal(STAGES.length, 6);
  assert.equal(NODES.length, 21);
  assert.deepEqual(NODES.map((n) => n.no), Array.from({ length: 21 }, (_, i) => i + 1));
  assert.deepEqual(NODES.filter((n) => n.meeting).map((n) => n.no), [4, 8, 13, 17, 18]);
  const sids = new Set(STAGES.map((s) => s.id));
  const mids = new Set(MEETINGS.map((m) => m.id));
  assert.ok(NODES.every((n) => sids.has(n.stage) && mids.has(n.meet)));
  assert.ok(STAGES.every((s) => NODES.some((n) => n.stage === s.id)));
});

test("界面名只写节点编号 + 中文名，不出现交付链内部编号", () => {
  assert.equal(label(by(NODES, 12)), "⑫ 差距分析报告");
  assert.equal(label(by(NODES, 21)), "㉑ 复盘与沉淀");
  assert.ok(NODES.every((n) => !/D\d/.test(label(n))));
});

test("阶段状态按全景关口；立项在有全景后即完成；全部过关时都完成", () => {
  assert.deepEqual(stageStates(PANO), { s0: "done", s1: "done", s2: "cur", s3: "todo", s4: "todo", s5: "todo" });
  assert.equal(stageStates(null).s0, "todo");
  const done = { current: "", columns: PANO.columns.map((c) => ({ ...c, status: "done" })) };
  assert.ok(Object.values(stageStates(done)).every((s) => s === "done"));
});

test("节点状态：签完绿、待签署黄、全景阻断红、当前阶段进行中、未到灰；产品没有的交付件标本项目不做", () => {
  const p = { deliverables: P.deliverables.map((d) => (
    d.code === "D1" ? { ...d, status: "signed" } : d.code === "D2" ? { ...d, status: "review" } : d.code === "D3" ? { ...d, status: "drafting" } : d))
    .filter((d) => d.code !== "D6") };
  const ns = flowNodes({ p, pano: { ...PANO, nodes: [{ id: "deliv:D4", type: "deliverable", status: "blk" }] } });
  assert.equal(by(ns, 3).state, "ok");
  assert.equal(by(ns, 6).state, "warn");
  assert.equal(by(ns, 7).state, "cur");
  assert.equal(by(ns, 10).state, "cur");     // D3 起草中、阶段在调研
  assert.equal(by(ns, 12).state, "blk");
  assert.equal(by(ns, 14).state, "todo");
  assert.equal(by(ns, 16).state, "skip");
  assert.equal(by(ns, 1).state, "ok");
  const back = flowNodes({ p: { deliverables: [{ code: "D1", status: "drafting" }] }, pano: PANO });
  assert.equal(by(back, 3).state, "cur");     // 启动关口已过但启动包还没签
});

test("知识预检有未推的缺口时 ② 待你处理", () => {
  assert.equal(by(flowNodes({ p: P, pano: PANO }), 2).state, "ok");
  assert.equal(by(flowNodes({ p: P, pano: PANO, precheckPending: true }), 2).state, "warn");
});

test("上游改动在下游标“需更新”，摘要只写章号不写内部编号", () => {
  const ns = flowNodes({ p: P, pano: PANO, needs: { D5: [3, 1], D7: [1] } });
  assert.equal(by(ns, 15).stale, "上游定制项有变更，第 1、3 章需更新");
  assert.equal(by(ns, 17).stale, "上游定制项有变更，第 1、3 章需更新");
  assert.equal(by(ns, 12).stale, "");
  assert.equal(staleOf(by(NODES, 2), { D1: [1] }), "");
});

test("当前会议与下一个客户会议节点", () => {
  const signed1 = { deliverables: P.deliverables.map((d) => (d.code === "D1" ? { ...d, status: "signed" } : d)) };
  const ns = flowNodes({ p: signed1, pano: PANO });
  assert.equal(currentMeeting(ns), "m2");     // 启动关口已过，落在现场访谈
  assert.equal(nextMeetingNode(ns).no, 8);
  assert.equal(currentMeeting(flowNodes({ p: P, pano: { ...PANO, current: "c0", columns: PANO.columns.map((c, i) => ({ ...c, status: i ? "next" : "cur" })) } })), "m1");
  const all = flowNodes({ p: { deliverables: P.deliverables.map((d) => ({ ...d, status: "signed" })) },
    pano: { current: "", columns: PANO.columns.map((c) => ({ ...c, status: "done" })) } });
  assert.equal(currentMeeting(all), "m5");
  assert.equal(nextMeetingNode(all), null);
});

test("节点链接相对项目根，知识预检回首页", () => {
  assert.equal(nodeHref("/project/BANK-A", by(NODES, 2)), "/project/BANK-A");
  assert.equal(nodeHref("/project/BANK-A", by(NODES, 3)), "/project/BANK-A/kickoff");
});
