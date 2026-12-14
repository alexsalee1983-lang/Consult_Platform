// 驾驶舱六块 + 项目栏的纯计算（issue 1223，设计基线 54-v4 P.home / railProj）：会议轴日期、当前节点、关键发现、交付件环、档位行。
// 只用已有接口：主计划（GET .../pm 的 plan）、差距判定（GET .../gap-judgement?all=true）、项目详情。纯函数，便于 node --test。
import { nodesOf } from "./navTree.js";
import { DELIV_STATUS } from "../api.js";

// 阶段 → 工序节点（启动会、现场访谈、中期汇报、方案评审、结项汇报）；会名优先于阶段
const STAGE_NODE = { 启动: "n1", 调研: "n2", 分析: "n3", 设计: "n4", 汇报: "n5", 落地辅导: "n5", 验收: "n5" };
// 与 api.js PHASES 同序（这里不引 api.js，便于 node --test）
const PHASES = ["启动", "调研", "分析", "设计", "汇报", "验收"];
const MEET_NODE = [[/启动/, "n1"], [/中期/, "n3"], [/例会/, "n3m"], [/评审/, "n4"], [/结项|验收/, "n5"]];

export const mmdd = (iso) => (iso ? String(iso).slice(5, 10) : "");
export const daysTo = (iso, today) => Math.round((Date.parse(iso) - Date.parse(today)) / 864e5);

// 节点 → 日期（ISO）：立项取开工日；其余取会议里程碑的预计日，没有会名时取本阶段第一条里程碑。会议日期只从计划来，不另维护
export function nodeDates(plan, depth) {
  const ids = new Set(nodesOf(depth).map(([id]) => id));
  const out = {};
  if (!plan) return out;
  if (plan.start) out.n0 = plan.start;
  const ms = (plan.milestones || []).map((m) => ({ ...m, d: m.predicted || m.planned })).filter((m) => m.d);
  for (const m of ms) {
    const hit = MEET_NODE.find(([re]) => re.test(m.what || ""));
    if (hit && ids.has(hit[1]) && !out[hit[1]]) out[hit[1]] = m.d;
  }
  for (const m of ms) {
    const id = STAGE_NODE[m.stage];
    if (id && ids.has(id) && !out[id]) out[id] = m.d;
  }
  return out;
}

// 当前节点：项目阶段落到工序节点；本档位没有该节点（轻量没有中期、方案评审）时落到其后第一个
export function currentNode(p, depth) {
  if (!p || p.phase === undefined || p.phase === null) return "n0";
  const order = nodesOf(depth).map(([id]) => id);
  const want = STAGE_NODE[PHASES[p.phase]] || "n1";
  const seq = ["n0", "n1", "n2", "n3", "n3m", "n4", "n5"];
  return seq.slice(seq.indexOf(want)).find((id) => order.includes(id)) || order[order.length - 1];
}

// ④ 关键发现：判定分布（符合 / 部分符合 / 不符合）与前三条差距（高风险在前）
const JUDGE = [["met", "符合", "var(--ok)"], ["partial", "部分符合", "var(--amber)"], ["unmet", "不符合", "var(--crim)"]];
export function findingParts(gj) {
  const items = gj?.items || [];
  return JUDGE.map(([k, label, color]) => ({ label, color, value: items.filter((x) => x.conclusion === k).length }))
    .filter((x) => x.value);
}
const RISK = { 高: 0, 中: 1, 低: 2 };
export function topFindings(gj, n = 3) {
  return [...(gj?.cards || [])].sort((a, b) => (RISK[a.risk_level] ?? 3) - (RISK[b.risk_level] ?? 3)).slice(0, n);
}

// ⑦ 交付件环：签署 = 已完成，起草中 = 进行中，待签署 = 等我，未开始 = 未就绪；去掉的不算
const DSTATE = [["signed", "var(--ok)"], ["drafting", "var(--cyan)"], ["review", "var(--amber)"], ["not_started", "var(--tx3)"]].map(([k, c]) => [k, DELIV_STATUS[k].label, c]);   // A194：文案取唯一定义
export const delivLamp = (st) => ({ signed: "ok", drafting: "b", review: "y" })[st] || "g";
export function delivParts(ds) {
  const live = (ds || []).filter((d) => !d.dropped);
  return DSTATE.map(([k, label, color]) => ({ label, color, value: live.filter((d) => (d.status || "not_started") === k).length }))
    .filter((x) => x.value);
}

// 档位：咨询档（做多深）· 数据档（资料能否出现场）。对照条“本档位做什么、不做什么”（54-v4 TIERBAR）
export const TIER_SCOPE = {
  lite: { name: "轻量", ev: 1, yes: "问卷到控制域 · 访谈不超过 5 场 · 差距初判与整改建议合一份 · 2 场会", no: "现场观察、技术抽样、目标方案、路线图、制度包" },
  standard: { name: "标准", ev: 2, yes: "控制项问卷 · 访谈 12～20 场 + 资料 + 观察 · 报告、方案、路线图、制度包 · 5 场会", no: "技术抽样验证、月度例会" },
  deep: { name: "深度", ev: 3, yes: "控制点附证据 · 访谈 25～30 场 + 技术抽样验证 · 全套，路线图到周 · 5 场会 + 月度例会", no: "全做" },
};
export const scopeOf = (depth) => TIER_SCOPE[depth] || TIER_SCOPE.standard;
export const railTier = (p) => `${scopeOf(p?.depth).name} · ${p?.tier === "strict" ? "严格保护" : "标准保护"}`;
