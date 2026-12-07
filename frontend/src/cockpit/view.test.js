import { test } from "node:test";
import assert from "node:assert/strict";
import { chainIndex, chainSteps, cockpitTodos, custCounts, deskCounts, delivDot, gates, groupSign, inputCounts, mine, outputCounts, pmGates, progress, remaining, segTodos, stuckOn, todos } from "./view.js";

const P = {
  open_confirmations: 2,
  deliverables: [{ code: "D1", status: "signed" }, { code: "D2", status: "review" }, { code: "D3", status: "drafting" },
    { code: "D4", status: "not_started" }],
};
const PANO = {
  current: "s1", my_lanes: ["consultant"],
  columns: [{ id: "s0", name: "启动", status: "done", outputs: ["D1"] }, { id: "s1", name: "调研", status: "cur", outputs: ["D2", "D3"] },
    { id: "s2", name: "分析", status: "next", outputs: ["D4"] }],
  nodes: [
    { id: "client:evidence", col: "s1", lane: "client", type: "evidence", status: "cur", subtitle: "已收 0 份", target: "/project/BANK-A" },
    { id: "deliv:D2", col: "s1", lane: "consultant", type: "deliverable", status: "ok", title: "D2 调研包", target: "/d/D2" },
    { id: "sign:D2", col: "s1", lane: "manager", type: "signoff", status: "cur", title: "签署 D2", target: "/d/D2" },
    { id: "deliv:D3", col: "s1", lane: "consultant", type: "deliverable", status: "blk", title: "D3 事实清单", target: "/d/D3" },
    { id: "card:5", col: "s1", lane: "consultant", type: "card", status: "blk", title: "矛盾", target: "drawer:card:5" },
    { id: "step:x", col: "s1", lane: "ai", type: "step", status: "ai", title: "第 2 步", target: "drawer:run" },
    { id: "deliv:D4", col: "s2", lane: "consultant", type: "deliverable", status: "todo", title: "D4 差距分析", target: "/d/D4" },
  ],
  edges: [{ from: "card:5", to: "deliv:D3" }, { from: "deliv:D3", to: "deliv:D4" }],
};

test("关口落到交付链环节：启动、调研在输入，分析在分析，其后在输出", () => {
  assert.deepEqual([0, 1, 2, 3, 4, 5].map(chainIndex), [0, 0, 2, 3, 3, 3]);
});

test("左栏交付链：当前关口调研 → 输入为当前；待办数取驾驶舱待办（定制项待定、确认卡、待签署）", () => {
  const cust = [{ id: 1, status: "pending_pm" }, { id: 2, status: "proposed" }, { id: 3, status: "active" }];
  const s = chainSteps(P, PANO, cockpitTodos({ pano: PANO, cust }));
  assert.deepEqual(s.map((x) => [x.label, x.state, x.n]), [["输入", "cur", 0], ["需求", "", 2], ["分析", "", 1], ["输出", "", 1]]);
  const later = chainSteps(P, { ...PANO, current: "s2" }, []);
  assert.deepEqual(later.map((x) => x.state), ["ok", "ok", "cur", ""]);
  const done = chainSteps(P, { ...PANO, current: "" }, []);
  assert.deepEqual(done.map((x) => x.state), ["ok", "ok", "ok", "ok"]);
  assert.deepEqual(chainSteps(P, null, null).map((x) => x.state), ["", "", "", ""]);
});

test("状态点与进度环", () => {
  assert.deepEqual(["signed", "review", "drafting", "not_started"].map(delivDot), ["ok", "cur", "cur", ""]);
  assert.deepEqual(progress(P), { signed: 1, all: 4, pct: 25 });
  assert.deepEqual(progress({ deliverables: [] }), { signed: 0, all: 0, pct: 0 });
});

test("关口进度线：按产品阶段编号，已过 / 当前 / 未到", () => {
  assert.deepEqual(gates(PANO).map((g) => [g.n, g.name, g.state]), [[1, "启动", "ok"], [2, "调研", "cur"], [3, "分析", ""]]);
});

test("过关口还差：只列当前关口要人做的事，带卡在谁手里；AI 步骤不上", () => {
  const r = remaining(P, PANO);
  assert.deepEqual(r.map((x) => [x.title, x.who, x.pct]), [["客户资料", "客户", 0], ["D2 调研包", "签署人", 67], ["D3 事实清单", "顾问", 34]]);
  assert.equal(r[2].note, "有待确认事项");
  assert.deepEqual(remaining(P, { ...PANO, current: "" }), []);
});

test("卡在谁（五期 A65）：按挡住交付件的卡所在泳道，与后端统一卡片同一口径", () => {
  const pano = {
    nodes: [{ id: "card:1", type: "card", lane: "manager" }, { id: "facts:client", type: "card", lane: "client" },
      { id: "card:2", type: "card", lane: "manager" }, { id: "deliv:D5", type: "deliverable" }],
    edges: [{ from: "card:1", to: "deliv:D5" }, { from: "facts:client", to: "deliv:D5" }, { from: "card:2", to: "deliv:D5" }],
  };
  assert.equal(stuckOn(pano, "deliv:D5"), "项目经理、客户");
  assert.equal(stuckOn(pano, "deliv:D9"), "顾问");
});

test("待我处理：按影响排，只看我的按泳道筛", () => {
  const t = todos(PANO);
  assert.deepEqual(t.map((x) => x.id), ["card:5", "sign:D2"]);
  assert.deepEqual(mine(PANO, t).map((x) => x.id), ["card:5"]);
});

test("五期 A57：整份去掉的交付件不计进度、全景不等", () => {
  const p = { deliverables: [...P.deliverables, { code: "D6", title: "实施计划", status: "not_started", dropped: true }] };
  assert.deepEqual(progress(p), progress(P));
  const pano = { ...PANO, nodes: [...PANO.nodes, { id: "deliv:D6", col: PANO.current, type: "deliverable", title: "D6 实施计划", status: "skip" }] };
  assert.deepEqual(remaining(p, pano).map((x) => x.title), remaining(P, PANO).map((x) => x.title));
});

test("五期 A75 驾驶舱待办同源：全景总数 = 四个环节之和；判断台取到时分析取六类判断 + 其他待确认，确认卡沿用全景节点", () => {
  const cust = [{ id: 1, code: "C-1", text: "统一口径", status: "pending_pm" }, { id: 2, status: "active" }, { id: 3, status: "proposed", superseded: true }];
  const desk = { open: 2, groups: [{ key: "conflict", name: "矛盾定案", items: [{ row: "card", key: "c:5", id: 5, title: "矛盾" }] },
    { key: "unsure", name: "拿不准的发现", items: [{ row: "finding", key: "x:F-01", fid: "F-01", item: "值守" }] }],
    other: [{ row: "card", key: "c:9", id: 9, title: "范围待定" }], history: [{ id: 1 }], sign: [{ code: "D3", exists: true, status: "signed" }] };
  const all = cockpitTodos({ pano: PANO, cust, desk, base: "/project/BANK-A" });
  const by = (seg) => segTodos(all, seg).map((t) => t.title);
  assert.deepEqual(by("requirements"), ["C-1 统一口径"]);
  assert.deepEqual(by("analysis"), ["矛盾", "F-01 值守", "范围待定"]);
  assert.deepEqual(by("output"), ["签署 D2"]);
  assert.deepEqual(by("input"), []);
  assert.equal(all.length, ["input", "requirements", "analysis", "output"].reduce((n, s) => n + segTodos(all, s).length, 0));
  const card = all.find((t) => t.title === "矛盾");
  assert.equal(card.target, "drawer:card:5");
  assert.equal(all.find((t) => t.title === "范围待定").target, "/project/BANK-A/analysis");
  assert.deepEqual(chainSteps(P, PANO, all).map((x) => x.n), [0, 1, 3, 1]);
  assert.deepEqual(deskCounts(desk), { pend: 3, ok: 1, upd: 0, fz: 1 });
  assert.deepEqual(custCounts(cust, { D4: [2, 3] }), { pend: 1, ok: 1, upd: 2, fz: 1 });
  assert.deepEqual(outputCounts(P), { pend: 2, ok: 0, upd: 0, fz: 1 });
  assert.deepEqual(inputCounts([{ st: "done" }, { st: "doing" }, { st: "todo" }], { st: "done" }), { pend: 1, ok: 2, upd: 0, fz: 0 });
});

test("五期 A75 需求页待办接 A73：待项目经理确认的变更单、未关闭的修订指令进需求环节；已处理的不进", () => {
  const orders = [{ id: 7, code: "CO-7", request: "加做一次复测", status: "draft" }, { id: 8, code: "CO-8", request: "旧需求", status: "effective" }];
  const revs = { items: [{ route: "return", route_name: "签署人退回", ref: "sign:3", deliverable: "D4", section: 2, text: "第 2 章结论太满", open: true },
    { route: "feedback", route_name: "客户意见", ref: "confirmation:9", deliverable: "D5", text: "已处理", open: false }] };
  const all = cockpitTodos({ pano: PANO, cust: [], orders, revs, base: "/project/BANK-A" });
  const req = segTodos(all, "requirements");
  assert.deepEqual(req.map((t) => [t.card_type, t.title]), [["变更单", "CO-7 加做一次复测"], ["签署人退回", "D4 第 2 章结论太满"]]);
  assert.equal(req[0].target, "/project/BANK-A/requirements#stage-classify");
  assert.equal(req[1].target, "/project/BANK-A/deliverables/D4");
  assert.deepEqual(chainSteps(P, PANO, all).map((x) => x.n), [0, 2, 1, 1]);
  assert.deepEqual(custCounts([], {}, orders, revs), { pend: 1, ok: 1, upd: 1, fz: 0 });
});

test("A76 同关口两份及以上待签署合成一行，件数不变", () => {
  const ts = [{ id: "card:1", type: "card" }, { id: "sign:D5", type: "signoff" }, { id: "sign:D2", type: "signoff" }, { id: "sign:D6", type: "signoff" }];
  const gs = [{ phase: 3, items: [{ deliverable: "D5" }, { deliverable: "D6" }] }, { phase: 1, items: [{ deliverable: "D2" }] }];
  const rows = groupSign(ts, gs);
  assert.deepEqual(rows.map((r) => r.t?.id || `gate:${r.g.phase}`), ["card:1", "gate:3", "sign:D2"]);
  assert.deepEqual(groupSign(ts, undefined).map((r) => r.t.id), ts.map((t) => t.id));
});

// 六期 A75（总成第五节 P1）：驾驶舱“待你做”读任务箱按项目筛选，不再另建一份待办
const BOX = [
  { kind: "confirmation", ref_id: 5, project_code: "BANK-A", title: "矛盾", link: "/project/BANK-A" },          // 全景已有 card:5
  { kind: "confirmation", ref_id: 9, project_code: "BANK-A", title: "口径待定", link: "/project/BANK-A" },
  { kind: "selfeval", ref_id: 2, project_code: "BANK-A", title: "客户自评包 SE-1（运维）已超时", link: "/project/BANK-A" },
  { kind: "deliverable_review", ref_id: 3, project_code: "BANK-A", title: "D2 调研包", link: "/project/BANK-A/deliverables/D2" },  // 全景已有 sign:D2
  { kind: "deliverable_review", ref_id: 4, project_code: "BANK-A", title: "D3 事实清单", link: "/project/BANK-A/deliverables/D3" },
  { kind: "run_delay", ref_id: 1, project_code: "BANK-A", title: "交付链第 2 步延迟", link: "/project/BANK-A" },
  { kind: "confirmation", ref_id: 7, project_code: "GRID-B", title: "别的项目", link: "/project/GRID-B" },
  { kind: "kb_gap", ref_id: 8, project_code: "", title: "知识缺口", link: "/kb/intake" },
];

test("A75 六期：待你做并入任务箱本项目条目，同一件不重复，Agent 过程与别的项目不进", () => {
  const items = cockpitTodos({ pano: PANO, tasks: BOX, code: "BANK-A", base: "/project/BANK-A" });
  const ids = items.map((t) => t.id).sort();
  assert.deepEqual(ids, ["card:5", "card:9", "selfeval:2", "sign:D2", "sign:D3"]);
  const by = Object.fromEntries(items.map((t) => [t.id, t]));
  assert.equal(by["card:9"].seg, "analysis");
  assert.equal(by["card:9"].target, "drawer:card:9");
  assert.equal(by["selfeval:2"].seg, "input");
  assert.equal(by["selfeval:2"].target, "/project/BANK-A/input#stage-prep");
  assert.equal(by["sign:D3"].seg, "output");
  assert.equal(by["sign:D3"].type, "signoff");
  assert.equal(by["sign:D3"].target, "/project/BANK-A/deliverables/D3");
});

test("A75 六期：判断台已列的确认卡，任务箱同一张不再列", () => {
  const desk = { groups: [{ key: "conflict", name: "矛盾定案", items: [{ row: "card", key: "c:9", id: 9, title: "口径待定" }] }], other: [] };
  const items = cockpitTodos({ pano: PANO, desk, tasks: BOX, code: "BANK-A", base: "/project/BANK-A" });
  const ana = items.filter((t) => t.seg === "analysis");
  assert.equal(ana.filter((t) => t.title === "口径待定").length, 1);   // 判断台那张，不再从任务箱重复
  assert.equal(ana.length, 2);                                          // 判断台外的确认卡 card:5 由任务箱补上
  assert.equal(segTodos(items, "input").length, 1);
});

test("六期 F1：签不了的关口不进待你做，列入状态行", () => {
  const gs = [{ phase: 2, items: [{ deliverable: "D3" }, { deliverable: "D4" }], allowed_actions: [], blocked_reason: "只有项目经理能签署" },
    { phase: 3, items: [{ deliverable: "D5" }], allowed_actions: ["sign"] }, { phase: 4, items: [{ deliverable: "D6" }] }];
  const { waiting, drop } = pmGates(gs);
  assert.deepEqual(waiting.map((g) => g.phase), [2]);
  assert.deepEqual([...drop], ["sign:D3", "sign:D4"]);
  assert.equal(pmGates(undefined).waiting.length, 0);
});
