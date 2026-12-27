// 六期 v3.5 5.15（issue 1587）：现场调研三条界面的纯函数——标签、场次分段、矩阵五态、折叠、筛选、覆盖率关口
import { test } from "node:test";
import assert from "node:assert/strict";
import { CELL_LOOK, KIND_BADGE, NOTE_TAGS, ONSITE_TABS, bestState, collapseInterview, coverageGate, domainOf, filterRows, groupSessions,
  hotkeyTag, LEGACY_SEGS, legacyOnsite, pointSessionHref, segmentsOf } from "./research.js";
import { afterHref, legacyAction, legacyAfterSid } from "./onsiteLegacy.js";

test("访谈 5 标签按 1～5 键，与客户会标签不同（AC-p59-onsite-07、自检 10）", () => {
  assert.deepEqual(NOTE_TAGS.map((t) => t.name), ["现状事实", "证据线索", "疑似差距", "待追问·转其他部门", "敏感措辞"]);
  assert.deepEqual(NOTE_TAGS.map((t) => t.key), ["fact", "lead", "gap", "ask", "sensitive"]);
  assert.equal(hotkeyTag("2"), "lead");
  assert.equal(hotkeyTag("6"), null);
  assert.ok(!(NOTE_TAGS.map((t) => t.name)).includes("客户意见"));
});

test("场次两段：访谈 会前 / 会上，没有会后；观察、技术验证只有记录段（自检 8）", () => {
  assert.deepEqual(segmentsOf("interview"), [["pre", "会前"], ["in", "会上"]]);
  assert.deepEqual(segmentsOf("observe"), [["in", "观察表"]]);
  assert.deepEqual(segmentsOf("tech"), [["in", "验证记录"]]);
  for (const k of ["interview", "observe", "tech"]) assert.equal(segmentsOf(k).some(([, n]) => n === "会后"), false);
});

test("矩阵五态：一色一义加形状（自检 11）", () => {
  assert.deepEqual(Object.keys(CELL_LOOK), ["none", "said", "evidenced", "verified", "conflict"]);
  assert.equal(CELL_LOOK.none.color, "var(--ln2)");
  assert.deepEqual({ ...CELL_LOOK.said, ...{ color: "var(--cyan)", shape: "ring" } }, CELL_LOOK.said);
  assert.deepEqual({ ...CELL_LOOK.evidenced, ...{ color: "var(--cyan)", shape: "disc" } }, CELL_LOOK.evidenced);
  assert.deepEqual({ ...CELL_LOOK.verified, ...{ color: "var(--ok)", shape: "check" } }, CELL_LOOK.verified);
  assert.deepEqual({ ...CELL_LOOK.conflict, ...{ color: "var(--crim)", shape: "cross" } }, CELL_LOOK.conflict);
});

const cols = (n) => [{ key: "survey", name: "问卷" },
  ...Array.from({ length: n }, (_, i) => ({ key: `interview:部门${i}`, name: `访谈 · 部门${i}`, group: "interview" })),
  { key: "observe", name: "观察" }, { key: "docs", name: "资料" }];
const row = (cp, states) => ({ checkpoint: cp, state: "said", cells: states.map(([source, state]) => ({ source, state })) });

test("访谈部门超过 5 个默认折叠成一列，显示该行最好状态；展开后原样", () => {
  const c6 = cols(6);
  const r = row("ORG.01", c6.map((c, i) => [c.key, i === 2 ? "verified" : i === 3 ? "said" : "none"]));
  const out = collapseInterview(c6, [r], false);
  assert.deepEqual(out.columns.map((c) => c.key), ["survey", "interview", "observe", "docs"]);
  assert.equal(out.rows[0].cells.find((c) => c.source === "interview").state, "verified");
  assert.equal((collapseInterview(c6, [r], true).columns).length, 9);
  assert.equal((collapseInterview(cols(5), [r], false).columns).length, 8);
  assert.equal(bestState(["none", "said", "evidenced"]), "evidenced");
});

test("计数条点某段筛行；覆盖率未达筛未证实且未放弃的行", () => {
  const rows = [
    { ...row("A.01", [["survey", "said"]]), state: "said" },
    { ...row("A.02", [["survey", "conflict"]]), state: "conflict" },
    { ...row("B.01", [["survey", "verified"]]), state: "verified" },
    { ...row("B.02", [["survey", "none"]]), state: "todo", waived: true },
  ];
  assert.equal((filterRows(rows, "").map((r) => r.checkpoint)).length, 4);
  assert.deepEqual(filterRows(rows, "conflict").map((r) => r.checkpoint), ["A.02"]);
  assert.deepEqual(filterRows(rows, "unmet").map((r) => r.checkpoint), ["A.01", "A.02"]);
  assert.equal(domainOf("ORG.01"), "ORG");
  assert.equal(domainOf("无分隔"), "无分隔");
});

test("80% 关口：已证实比例与未取证行都满足才算满足（AC-p59-onsite-ov-04）", () => {
  assert.deepEqual({ ...coverageGate({ ratio: 0.75, threshold: 0.8, untouched: [] }), ...{ pct: 75, line: 80, met: false } }, coverageGate({ ratio: 0.75, threshold: 0.8, untouched: [] }));
  assert.equal(coverageGate({ ratio: 0.85, threshold: 0.8, untouched: ["A.01"] }).met, false);
  assert.equal(coverageGate({ ratio: 0.8, threshold: 0.8, untouched: [] }).met, true);
  assert.equal(coverageGate(null), null);
});

test("要点回跳来源场次", () => {
  assert.equal(pointSessionHref("BANK-A", 7), "/project/BANK-A/n2-run?tab=sess&s=7");
});

// ---- issue 1595（A238）：现场调研页骨架与路由（总成 5.13.3、5.15；演示 v10 p59-onsite） ----
test("现场调研三个页签 总览 · 场次 · 回收与汇总（issue 1505），默认场次", () => {
  assert.deepEqual(ONSITE_TABS.map((t) => t[1]), ["总览", "场次", "回收"]);
  assert.deepEqual(ONSITE_TABS.map((t) => t[0]), ["ov", "sess", "collect"]);
});

test("场次类型标识三种：访谈 / 观察 / 技术验证，各有色片", () => {
  assert.deepEqual(Object.keys(KIND_BADGE), ["interview", "observe", "tech"]);
  assert.deepEqual(Object.values(KIND_BADGE).map((b) => b.name), ["访谈", "观察", "技术验证"]);
  assert.ok(Object.values(KIND_BADGE).every((b) => /^c-[a-z]$/.test(b.tone)));
});

const SS = [
  { id: 1, seq: 1, day: "2026-12-15", dept: "信息科技部", kind: "interview" },
  { id: 2, seq: 2, day: "2026-12-15", dept: "风险管理部", kind: "observe" },
  { id: 3, seq: 3, day: "2026-12-16", dept: "信息科技部", kind: "tech" },
  { id: 4, seq: 4, day: null, dept: "", kind: "interview" },
];

test("场次按日期分组：日期升序，未定日期排最后", () => {
  const g = groupSessions(SS, "date");
  assert.deepEqual(g.map((x) => x.label), ["12-15", "12-16", "未定日期"]);
  assert.deepEqual(g[0].items.map((s) => s.id), [1, 2]);
});

test("场次按部门分组：首次出现顺序，未定部门排最后；类型筛选只留该类型", () => {
  const g = groupSessions(SS, "dept");
  assert.deepEqual(g.map((x) => x.label), ["信息科技部", "风险管理部", "未定部门"]);
  assert.deepEqual(g[0].items.map((s) => s.id), [1, 3]);
  assert.deepEqual(groupSessions(SS, "date", "tech").flatMap((x) => x.items.map((s) => s.id)), [3]);
});

test("旧路由并入现场调研：回收 → 回收页签，验证 → 场次（技术验证），旧现场页签 → 场次", () => {
  assert.equal(legacyOnsite("BANK-A", "n2-back", ""), "/project/BANK-A/n2-run?tab=collect");
  assert.equal(legacyOnsite("BANK-A", "n2-back", "?tab=follow"), "/project/BANK-A/n2-run?tab=collect");
  assert.equal(legacyOnsite("BANK-A", "n2-verify", ""), "/project/BANK-A/n2-run?tab=sess&kind=tech");
  assert.equal(legacyOnsite("BANK-A", "n2-run", "?tab=daily"), "/project/BANK-A/n2-run?tab=sess");
  assert.equal(legacyOnsite("BANK-A", "n2-run", "?tab=survey"), "/project/BANK-A/n2-run?tab=sess&view=fill");
  assert.equal(legacyOnsite("BANK-A", "n2-run", "?tab=ov"), null);
  assert.equal(legacyOnsite("BANK-A", "n2-run", "?tab=sess&s=3"), null);
});

test("A237（总成 5.13）：演示旧锚点 p59-schedule / collect / tech / assistant 兼容跳转一个版本", () => {
  assert.equal(legacyOnsite("BANK-A", "p59-schedule", ""), "/project/BANK-A/n2-prep?tab=cal");
  assert.equal(legacyOnsite("BANK-A", "p59-collect", ""), "/project/BANK-A/n2-run?tab=collect");
  assert.equal(legacyOnsite("BANK-A", "p59-tech", ""), "/project/BANK-A/n2-run?tab=sess&kind=tech");
  assert.equal(legacyOnsite("BANK-A", "p59-assistant", ""), "/project/BANK-A/n2-run?tab=sess&view=fill");
  assert.deepEqual([...LEGACY_SEGS].sort(), ["n2-back", "n2-verify", "n3-facts", "n3-slides", "n4-slides", "p0-contract", "p0-kb", "p0-team", "p59-assistant", "p59-collect", "p59-onsite", "p59-schedule", "p59-tech"]);
});

// issue 1858（总成 F.12）：跳转表补齐 p59-onsite（无页签）与场次“会后”段；命中记一次埋点；表外旧地址落 404
test("F.12：p59-onsite 无页签 → 总览；带页签照旧页签规则转到 n2-run", () => {
  assert.equal(legacyOnsite("BANK-A", "p59-onsite", ""), "/project/BANK-A/n2-run?tab=ov");
  assert.equal(legacyOnsite("BANK-A", "p59-onsite", "?tab=collect"), "/project/BANK-A/n2-run?tab=collect");
  assert.equal(legacyOnsite("BANK-A", "p59-onsite", "?tab=sess&s=3"), "/project/BANK-A/n2-run?tab=sess&s=3");
  assert.equal(legacyOnsite("BANK-A", "p59-onsite", "?tab=survey"), "/project/BANK-A/n2-run?tab=sess&view=fill");
});

test("F.12：会后段 seg=after——有待确认要点去收工确认，否则去回收按本场来源", () => {
  assert.equal(legacyAfterSid("?tab=sess&s=3&seg=after"), "3");
  assert.equal(legacyAfterSid("?tab=sess&s=3"), null);
  assert.equal(legacyAfterSid("?seg=after"), "");
  assert.equal(afterHref("BANK-A", { id: 3, seq: 3, points_pending: 2 }), "/project/BANK-A/n2-run?tab=sess&s=3&view=points");
  assert.equal(afterHref("BANK-A", { id: 3, seq: 3, points_pending: 0 }), "/project/BANK-A/n2-run?tab=collect&src=S-03");
  assert.equal(afterHref("BANK-A", null), "/project/BANK-A/n2-run?tab=collect");
});

test("F.12：旧锚点命中埋点只记旧锚点名（动作短标识），非旧地址不记", () => {
  assert.equal(legacyAction("p59-onsite", ""), "legacy.p59-onsite");
  assert.equal(legacyAction("p59-tech", ""), "legacy.p59-tech");
  assert.equal(legacyAction("n2-run", "?tab=survey"), "legacy.n2-run.survey");
  assert.equal(legacyAction("n2-run", "?tab=sess&s=3&seg=after"), "legacy.seg-after");
  assert.equal(legacyAction("p59-onsite", "?tab=sess&s=3&seg=after"), "legacy.seg-after");
  assert.equal(legacyAction("n2-run", "?tab=ov"), null);
  assert.equal(legacyAction("n2-run", "?tab=sess&s=3"), null);
  for (const a of ["p59-onsite", "n2-back", "p59-assistant"].map((s) => legacyAction(s, ""))) assert.match(a, /^[a-z][a-z0-9_.-]{0,39}$/);
});

test("F.12：表外旧地址不进跳转表（落统一 404）", () => {
  for (const seg of ["p59-board", "p59-old", "n2-daily"]) {
    assert.equal(LEGACY_SEGS.includes(seg), false);
    assert.equal(legacyOnsite("BANK-A", seg, ""), null);
    assert.equal(legacyAction(seg, ""), null);
  }
});
