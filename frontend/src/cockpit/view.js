// 驾驶舱视图计算（四期 A37，docs/交付链输入输出方案.md 8.1）：项目左栏交付链、全景三块。
// 只用 GET /api/projects/{code} 与 .../panorama 已有字段，纯函数，便于 node --test。

// 交付链四个环节（竖排，先后流程）；设置、调研助手不在链上
export const CHAIN = [["input", "输入"], ["requirements", "需求"], ["analysis", "分析"], ["output", "输出"]];

// 当前关口落在哪个环节：启动、调研两个关口在收输入；分析关口在分析；设计、验收（及其后的落地辅导）在输出。
// 需求（定制项）横贯全程，只在走过它之后标已完成。
export function chainIndex(gateIdx) {
  if (gateIdx <= 1) return 0;
  return gateIdx === 2 ? 2 : 3;
}

const pendingCust = (c) => c.status === "proposed" || c.status === "pending_pm";
const pendingOrder = (o) => o.status === "draft" || o.status === "agreement";   // A73 变更单：待项目经理确认 / 待补充协议

// 左栏交付链：每个环节的状态（ok 已过 / cur 当前 / "" 未到）与待办数。
// 五期 A75：待办数 = cockpitTodos 里该环节的件数，与各页“待你做”、全景“待我处理”同一来源
export function chainSteps(p, pano, items) {
  const cols = pano?.columns || [];
  const allDone = cols.length > 0 && !pano.current;
  const gi = cols.findIndex((c) => c.id === pano?.current);
  const at = allDone ? CHAIN.length : gi < 0 ? -1 : chainIndex(gi);
  return CHAIN.map(([seg, label], i) => ({ seg, label, n: segTodos(items, seg).length, state: i < at ? "ok" : i === at ? "cur" : "" }));
}

// 驾驶舱待办（五期 A75）：只放专家要做的事，每件标所在环节。左栏待办数、全景“待我处理”、四页“待你做”都由它算。
// 需求 = 待定的定制项；分析 = 判断台六类判断 + 其他待确认（判断台没取到时退回全景里的确认卡）；输出 = 待签署。
// 输入页目前没有专家待办（客户交资料不算专家的事）。全景来的条目保留影响面，按影响排。
// 需求还含 A73 接口：待项目经理确认 / 待补充协议的变更单（orders）、未关闭的修订指令（revs，四路汇总）。
// 六期 A75（《平台整体设计总成》第五节 P1）：另并入任务箱（GET /api/my-tasks）里本项目的条目，与“我的任务”同一份数据；
// 同一件（全景 / 判断台已列的确认卡、待签署）不重复。Agent 过程（交付链延迟）和不在四页办的事不进驾驶舱。
export function cockpitTodos({ pano, cust, desk, orders, revs, tasks, code, base = "" }) {
  const pt = pano ? todos(pano) : [];
  const byId = Object.fromEntries(pt.map((n) => [n.id, n]));
  const out = (cust || []).filter((c) => pendingCust(c) && !c.superseded).map((c) => ({
    id: `cust:${c.id}`, seg: "requirements", type: "cust", card_type: "定制项", title: [c.code, c.text].filter(Boolean).join(" "),
    lane: c.status === "pending_pm" ? "manager" : "consultant", impact: 0, target: `${base}/requirements` }));
  for (const o of (orders || []).filter(pendingOrder)) {
    out.push({ id: `chg:${o.id}`, seg: "requirements", type: "change", card_type: "变更单", title: [o.code, o.request].filter(Boolean).join(" "),
      lane: "manager", impact: 0, target: `${base}/requirements#stage-classify` });
  }
  for (const r of (revs?.items || []).filter((x) => x.open)) {
    out.push({ id: `rev:${r.ref}`, seg: "requirements", type: "revision", card_type: r.route_name || "修订指令",
      title: [r.deliverable, r.text].filter(Boolean).join(" "), lane: "consultant", impact: 0,
      target: r.deliverable ? `${base}/deliverables/${r.deliverable}` : `${base}/requirements` });
  }
  if (desk) {
    const rows = [...(desk.groups || []).flatMap((g) => g.items.map((x) => [g, x])), ...(desk.other || []).map((x) => [null, x])];
    for (const [g, x] of rows) {
      const node = x.row === "card" || !x.row ? byId[`card:${x.id}`] : null;
      out.push({ lane: "consultant", impact: 0, ...node, id: `desk:${g?.key || "other"}:${x.key || x.id}`, seg: "analysis",
        ref: x.row === "card" || !x.row ? `card:${x.id}` : undefined,
        type: node ? "card" : "judge", card_type: g?.name || "待确认",
        title: x.title || x.text || [x.fid, x.item].filter(Boolean).join(" "), target: node?.target || `${base}/analysis` });
    }
  } else out.push(...pt.filter((n) => n.type === "card").map((n) => ({ ...n, seg: "analysis" })));
  out.push(...pt.filter((n) => n.type === "signoff").map((n) => ({ ...n, seg: "output" })));
  const have = new Set(out.map((t) => t.ref || t.id));
  out.push(...boxTodos(tasks, code, base).filter((t) => !have.has(t.id)));
  return out.sort((a, b) => b.impact - a.impact || (a.type === "card" ? 0 : 1) - (b.type === "card" ? 0 : 1));
}

// 任务箱条目落到哪个环节：确认卡在分析办、客户自评包催办在输入办、待签署在输出办；其余（交付链延迟、删除申请、知识侧）不上四页
const BOX = {
  confirmation: (t) => ({ id: `card:${t.ref_id}`, seg: "analysis", type: "card", card_type: "确认卡", lane: "consultant", target: `drawer:card:${t.ref_id}` }),
  selfeval: (t, base) => ({ id: `selfeval:${t.ref_id}`, seg: "input", type: "selfeval", card_type: "自评包催办", lane: "consultant", target: `${base}/input#stage-prep` }),
  deliverable_review: (t) => ({ id: `sign:${t.title.split(" ")[0]}`, seg: "output", type: "signoff", card_type: "待签署", lane: "manager", target: t.link }),
};

export function boxTodos(tasks, code, base = "") {
  return (tasks || []).filter((t) => t.project_code === code && BOX[t.kind])
    .map((t) => ({ impact: 0, title: t.title, ...BOX[t.kind](t, base) }));
}

export const segTodos = (items, seg) => (items || []).filter((t) => t.seg === seg);

// 按关口合签（五期 A76）：同一关口两份及以上的待签署合成一行（放在该关口第一份的位置），其余待办原样。
// 件数仍按待办条目算，与左栏、全景同源。gates 来自 GET /gates/sign。
// 六期 F1：当前用户签不了的关口（allowed_actions 不含 sign），及其对应的签署待办 id
export function pmGates(gates) {
  const waiting = (gates || []).filter((g) => Array.isArray(g.allowed_actions) && !g.allowed_actions.includes("sign"));
  return { waiting, drop: new Set(waiting.flatMap((g) => g.items.map((x) => `sign:${x.deliverable}`))) };
}

export function groupSign(todos, gates) {
  const of = {};
  for (const g of gates || []) if (g.items.length > 1) for (const x of g.items) of[`sign:${x.deliverable}`] = g;
  const seen = new Set();
  const rows = [];
  for (const t of todos) {
    const g = t.type === "signoff" ? of[t.id] : null;
    if (!g) rows.push({ t });
    else if (!seen.has(g.phase)) { seen.add(g.phase); rows.push({ g }); }
  }
  return rows;
}

// 状态一行（五期 A75）：四类计数 待确认 / 已确认 / 需更新 / 已冻结；各页把自己的对象归到这四类
export const STATES = [["pend", "待确认", "c-a"], ["ok", "已确认", "c-g"], ["upd", "需更新", "c-r"], ["fz", "已冻结", "c-g"]];

export function inputCounts(stages, gate) {
  const all = [...stages, ...(gate ? [gate] : [])];
  return { pend: all.filter((s) => s.st === "doing").length, ok: all.filter((s) => s.st === "done").length, upd: 0, fz: 0 };
}

// 需求：定制项 + A73 变更单（待确认 / 已转定制项）+ 修订指令（上游变更已在 needs_update 里，不重算）
export function custCounts(cust, needsUpdate, orders, revs) {
  const xs = cust || [];
  const os = orders || [];
  const openRevs = (revs?.items || []).filter((r) => r.open && r.route !== "upstream").length;
  return { pend: xs.filter((c) => pendingCust(c) && !c.superseded).length + os.filter(pendingOrder).length,
    ok: xs.filter((c) => c.status === "active" && !c.superseded).length + os.filter((o) => o.status === "effective").length,
    upd: Object.values(needsUpdate || {}).reduce((n, v) => n + v.length, 0) + openRevs, fz: xs.filter((c) => c.superseded).length };
}

export function deskCounts(v) {
  return { pend: (v?.open || 0) + (v?.other?.length || 0), ok: v?.history?.length || 0, upd: 0,
    fz: (v?.sign || []).filter((s) => s.exists && s.status === "signed").length };
}

// 输出：起草中、待签署算待确认；签署即冻结（再改先出影响卡）
export function outputCounts(p) {
  const ds = (p?.deliverables || []).filter((d) => !d.dropped);
  return { pend: ds.filter((d) => d.status === "drafting" || d.status === "review").length, ok: 0, upd: 0,
    fz: ds.filter((d) => d.status === "signed").length };
}

// D1～D8 状态点：已签绿、在做琥珀、未开始灰
export const delivDot = (status) => (status === "signed" ? "ok" : status === "review" || status === "drafting" ? "cur" : "");

// 进度环：已签署 / 全部交付件（五期 A57：定制项整份去掉的不计）
export function progress(p) {
  const ds = (p?.deliverables || []).filter((d) => !d.dropped);
  const all = ds.length;
  const signed = ds.filter((d) => d.status === "signed").length;
  return { signed, all, pct: all ? Math.round((100 * signed) / all) : 0 };
}

// 关口进度线：按产品配置的阶段，已过 / 进行中 / 未到
export function gates(pano) {
  return (pano?.columns || []).map((c, i) => ({ id: c.id, n: i + 1, name: c.name, outputs: c.outputs || [],
    state: c.status === "done" ? "ok" : c.status === "cur" ? "cur" : "" }));
}

const WHO = { client: "客户", consultant: "顾问", manager: "项目经理" };
const STEP = { not_started: 0, drafting: 34, review: 67, signed: 100 };

// “过关口还差”：当前关口里还没办完、要人做的事，每件一张卡（进度 + 卡在谁手里）。
// 交付件：起草中 / 有未处理确认卡 → 顾问；待签署 → 签署人；客户资料未到 → 客户。AI·平台泳道不上全景。
export function remaining(p, pano) {
  const cur = pano?.current;
  if (!cur) return [];
  const nodes = pano.nodes.filter((n) => n.col === cur);
  const out = [];
  const ev = nodes.find((n) => n.id === "client:evidence");
  if (ev && ev.status !== "ok") out.push({ id: ev.id, title: "客户资料", pct: 0, who: WHO.client, note: ev.subtitle, target: ev.target });
  const status = Object.fromEntries((p?.deliverables || []).map((d) => [d.code, d.status]));
  for (const n of nodes.filter((x) => x.type === "deliverable" && x.status !== "skip")) {   // 五期 A57：去掉的不等
    const dc = n.id.slice("deliv:".length);
    const st = status[dc] || "not_started";
    if (st === "signed") continue;
    const blocked = n.status === "blk";
    const who = st === "review" ? "签署人" : stuckOn(pano, n.id);
    const note = blocked ? "有待确认事项" : { not_started: "未开始", drafting: "起草中", review: "待签署" }[st];
    out.push({ id: n.id, title: n.title, pct: STEP[st] ?? 0, who, note, blocked, target: n.target });
  }
  return out;
}

// 卡在谁（五期 A65）：挡住这份交付件的卡落在哪条泳道（后端 card_model 判），多方时依次列出；没有卡默认顾问
export function stuckOn(pano, nid) {
  const lanes = pano.nodes.filter((x) => x.type === "card" && pano.edges.some((e) => e.from === x.id && e.to === nid))
    .map((x) => WHO[x.lane] || WHO.consultant);
  return [...new Set(lanes)].join("、") || WHO.consultant;
}

// 影响面 = 沿连线下游能到达的节点数（卡住 D3 的卡也卡住第 4 步、D4……）
export function impact(data, id) {
  const seen = new Set();
  const stack = [id];
  while (stack.length) {
    const cur = stack.pop();
    for (const e of data.edges) if (e.from === cur && !seen.has(e.to)) { seen.add(e.to); stack.push(e.to); }
  }
  return seen.size;
}

// 待我处理：未处理的确认卡 + 待签署的交付件，按影响面从大到小；同影响面确认卡在前
export function todos(data) {
  const rows = data.nodes
    .filter((n) => n.type === "card" || (n.type === "signoff" && n.status === "cur"))
    .map((n) => ({ ...n, impact: impact(data, n.id) }));
  return rows.sort((a, b) => b.impact - a.impact || (a.type === "card" ? 0 : 1) - (b.type === "card" ? 0 : 1));
}

// 只看我的：落在本人泳道（顾问；项目经理另含签署）的待办
export const mine = (data, rows) => rows.filter((r) => data.my_lanes.includes(r.lane));

// 左栏与驾驶舱联动（五期 A51）：悬停关口时项目栏高亮该关口的交付件；办完待办后左栏角标重新取数
export const HL_EVENT = "cockpit:hl";
export const TODOS_EVENT = "cockpit:todos";
export const emitHl = (codes) => window.dispatchEvent(new CustomEvent(HL_EVENT, { detail: codes }));
export const notifyTodos = () => window.dispatchEvent(new Event(TODOS_EVENT));
