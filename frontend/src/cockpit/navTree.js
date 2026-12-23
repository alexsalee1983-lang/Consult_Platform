// 项目左栏工序树（六期 A127，示意 47 v1.2；负责人 12-08 按示意 54 v4 刷新）：交付链四环节换成会议节点 n0 立项 … n5 结项，每个节点下子项（≤4 字），
// 另有“项目管理”组（跨节点汇总）。纯函数，便于 node --test；灯只由已有数据算（GET /api/projects/{code}、.../panorama、
// 驾驶舱待办），不写死。各子项的独立页面由 A128 起陆续上线，这里先定路由段。

// 节点：[id, 名称, 子项[[路由段, 名称]]]。按档位两套（标准 / 深度，#1228 Q2 轻量不做），后端没有档位字段时用标准。
const STD = [
  ["n0", "立项", [["p0-facts", "全景"]]],   // issue 2013（总成 9.2）：立项三页（合同、团队、预检）并入项目全景一页，旧地址见 onsiteLegacy.js
  ["n1", "启动会", [["n1-mat", "材料"], ["n1-meet", "会议"]]],
  ["n2", "现场访谈", [["n2-prep", "调研准备"], ["n2-run", "现场调研"]]],   // 总成 5.13.1（issue 1595）：回收、技术验证并入现场调研
  // issue 2024（60-v10 NAV）：中期段 事实 / 报告 / 材料并成“中期材料”一页内页签，方案段 方案与制度 / 材料并成“方案材料”一页内页签（?part=，见 PACK_PARTS）
  ["n3", "中期汇报", [["n3-report", "材料"], ["n3-meet", "会议"]]],
  ["n4", "方案评审", [["n4-plan", "材料"], ["n4-meet", "会议"]]],
  ["n5", "结项汇报", [["n5-slides", "材料"], ["n5-meet", "会议"], ["n5-close", "收尾"]]],
];
const DEEP = STD.map((n) => [...n]);   // 技术验证是现场调研的场次类型（5.13.3），左栏不再单列
DEEP.splice(4, 0, ["n3m", "月度例会", [["mm", "例会"]]]);
export const NODES = { standard: STD, deep: DEEP };   // 后端档位键 standard / deep（#1128）
// 立项可选的咨询档位与对照条（#1128，总成 5.7 第 6 条：只说本档位做什么、不做什么；文案与 backend/app/project/depth.py 一致）
export const DEPTHS = [
  ["standard", "标准", "现场访谈、中期汇报、方案评审、结项汇报；不做整改验证与月度例会"],
  ["deep", "深度", "证据充分 · 整改可落地：在标准深度上加现场“验证”与“月度例会”"],
];
export const nodesOf = (depth) => NODES[depth] || STD;

// 项目管理组（示意 54 v4）：左栏只两项——“交付管理”（一页四页签）+“交付设置”（另一页）
export const MANAGE = [["docs", "交付管理"], ["settings", "交付设置"]];
export const DM_TABS = [["docs", "交付件"], ["plan", "计划"], ["change", "变更"], ["exc", "异常处理"]];
// 当前路由段归项目管理的哪一项（左栏高亮）；不属于项目管理为空
export const manageOf = (seg) => (DM_TABS.some(([s]) => s === seg) ? "docs" : seg === "settings" ? "settings" : "");
// 结项汇报 › 收尾：一个对象四步，处置最后做（去标识候选要先从资料里取）
export const CLOSE_STEPS = [["accept", "验收"], ["retro", "复盘"], ["archive", "归档"], ["dispose", "处置"]];

// 灯：ok 完成 / b 进行 / y 等我 / r 逾期或阻断 / g 未就绪 / x 本项目不做；同色还靠形状区分（theme.css .l-*）
export const LIGHTS = [["ok", "完成"], ["b", "进行"], ["y", "等我"], ["r", "逾期或阻断"], ["g", "未就绪"], ["x", "本项目不做"]];
const ORD = { x: -1, ok: 0, g: 1, b: 2, y: 3, r: 4 };

// 节点对应的关口（panorama.columns 次序：启动、调研、分析、设计、验收）；n0 立项在建项时就已完成
const GATE = { n1: 0, n2: 1, n3: 2, n3m: 2, n4: 3, n5: 4 };
// 驾驶舱待办的环节（cockpitTodos 的 seg）落到哪个子项
const SEG_STEP = { input: "n2-prep", analysis: "n3-report", output: "n3-report" };

// 旧路由（四期交付链）→ 新路由段；旧链接（任务箱、通知里存的）照样能打开。需求页已删（issue 924），待确认的要求与变更单在 交付管理 › 变更

// 子项关联的交付件（内部编号，只用来取状态，界面不显示；吸收 PR #929 A99 的节点状态推导）
export const STEP_DELIV = { "n1-mat": ["D1"], "n2-prep": ["D2"], "n3-report": ["D3", "D4"], "n4-plan": ["D5", "D6", "D7"], "n5-slides": ["D8"] };
// issue 2024：材料页内页签（?part=，空为默认页签）；页签内各页自己的 ?tab= 不冲突
export const PACK_PARTS = {
  "n3-report": [["facts", "事实清单"], ["", "差距报告"], ["slides", "汇报材料"]],
  "n4-plan": [["", "方案与制度"], ["slides", "评审材料"]],
};
export const partTo = (code, seg, part) => `/project/${encodeURIComponent(code)}/${seg}${part ? `?part=${part}` : ""}`;

// #1236（负责人 12-11 Q8“老页面一律下线”）：独立交付件页 /deliverables/:dcode 下线。示意 54 v4“编辑都在各工序页的统一工作台里”：
// 交付件的工作台挂在所属工序页（?d= 交付件），报告页自带工作台页签；不属于任何工序的落 交付管理 › 交付件
export function delivStep(dcode) {
  return Object.keys(STEP_DELIV).find((s) => STEP_DELIV[s].includes(dcode)) || "docs";
}
// 相对项目根的段（含查询）；delivTo 拼完整地址
export const delivSeg = (dcode) => (dcode === "D4" ? "n3-report?tab=wb" : dcode === "D3" ? "n3-report?part=facts&d=D3" : `${delivStep(dcode)}?d=${encodeURIComponent(dcode)}`);
export const delivTo = (code, dcode) => `/project/${encodeURIComponent(code)}/${delivSeg(dcode)}`;

// 交付件推导（没有关联交付件时返回 null，走关口）：产品没有 → 本项目不做；全签 → 完成；全景阻断 → 阻断；
// 有待签署 → 等我；起草中或关口已过仍未签 → 进行
function delivLight(seg, p, blk, gate) {
  const codes = STEP_DELIV[seg];
  if (!codes || !p?.deliverables) return null;
  const mine = p.deliverables.filter((d) => codes.includes(d.code) && !d.dropped);
  if (!mine.length) return "x";
  if (mine.every((d) => d.status === "signed")) return "ok";
  if (mine.some((d) => blk.has(d.code))) return "r";
  if (mine.some((d) => d.status === "review")) return "y";
  if (gate === "done" || mine.some((d) => d.status === "drafting")) return "b";
  return null;
}

// 每个子项的灯：有我的待办 → 等我；有关联交付件按交付件推导；其余所在关口已过 → 完成、当前关口 → 进行、未到 → 未就绪
// （逾期待后端给到期日后接）
export function stepLights(p, pano, items, depth) {
  const cols = pano?.columns || [];
  const todo = new Set((items || []).map((t) => SEG_STEP[t.seg]).filter(Boolean));
  const blk = new Set((pano?.nodes || []).filter((x) => x.type === "deliverable" && x.status === "blk").map((x) => x.id.slice("deliv:".length)));
  const out = {};
  for (const [id, , kids] of nodesOf(depth)) {
    const c = id === "n0" ? { status: p ? "done" : "" } : cols[GATE[id]];
    for (const [seg] of kids) {
      const d = delivLight(seg, p, blk, c?.status);
      out[seg] = todo.has(seg) ? "y" : d || (c?.status === "done" ? "ok" : c?.status === "cur" ? "b" : "g");   // 有事等我先亮“等我”
    }
  }
  return out;
}

// 节点灯：子项里最要紧的那个（本项目不做的不算）；全未就绪为未就绪，全不做为不做
export function worst(lights) {
  const ls = lights.filter((l) => l !== "x");
  if (!ls.length) return lights.length ? "x" : "g";
  if (ls.every((l) => l === "g")) return "g";
  return ls.reduce((w, l) => (ORD[l] > ORD[w] ? l : w), "ok");
}

// 当前路径落在哪个节点（展开它）；交付件工作台算在“项目管理 › 交付件”
export function locate(pathname, depth) {
  const seg = pathname.split("/")[3] || "";
  const s = seg === "deliverables" ? "docs" : seg;
  const node = nodesOf(depth).find(([, , kids]) => kids.some(([k]) => k === s));
  return { seg: s, node: node?.[0] || "" };
}

// 页面标签（面包屑、顾问对话的当前页）：节点 › 子项，或 交付管理 › 页签、交付设置；项目首页叫“驾驶舱”
export function stepName(seg, depth, sep = " › ") {
  for (const [, name, kids] of nodesOf(depth)) {
    const k = kids.find(([s]) => s === seg);
    if (k) return `${name}${sep}${k[1]}`;
  }
  const t = DM_TABS.find(([s]) => s === seg);
  if (t) return `交付管理${sep}${t[1]}`;
  return seg === "settings" ? "交付设置" : seg === "strict" ? "严格保护" : "";   // strict：六期 A220（只严格保护项目有）
}

// issue 2034（v10 对齐第 4 步）：工序页页头标题用 60-v10 的页名（左栏、面包屑仍用 stepName 的“节点 › 子项”）
export const V10_TITLE = { "p0-facts": "项目全景", "p0-facts:sources": "数据源头表", "n1-mat": "启动材料", "n1-meet": "启动会", "n2-prep": "调研准备", "n2-run": "现场调研", "n3-report": "中期材料", "n3-report:import": "导入刷新", "n3-meet": "中期会", "n4-plan": "方案材料", "n4-meet": "方案会", "n5-meet": "结项会", settings: "交付设置", "settings:team": "团队与转交" };
export const pageTitle = (seg, depth, view = "") => V10_TITLE[view ? `${seg}:${view}` : seg] || V10_TITLE[seg] || stepName(seg, depth);
