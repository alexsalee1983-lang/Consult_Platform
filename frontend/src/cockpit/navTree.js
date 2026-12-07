// 项目左栏工序树（六期 A127，示意 47 v1.2）：交付链四环节换成会议节点 n0 立项 … n5 结项，每个节点下子项（≤4 字），
// 另有“项目管理”组（跨节点汇总）。纯函数，便于 node --test；灯只由已有数据算（GET /api/projects/{code}、.../panorama、
// 驾驶舱待办），不写死。各子项的独立页面由 A128 起陆续上线，这里先定路由段。

// 节点：[id, 名称, 子项[[路由段, 名称]]]。按档位三套（轻量 / 标准 / 深度），后端没有档位字段时用标准档。
const STD = [
  ["n0", "立项", [["p0-contract", "合同"], ["p0-team", "团队"], ["p0-kb", "预检"]]],
  ["n1", "启动会", [["n1-mat", "材料"], ["n1-meet", "会议"]]],
  ["n2", "现场访谈", [["n2-prep", "准备"], ["n2-run", "现场"], ["n2-back", "回收"]]],
  ["n3", "中期汇报", [["n3-facts", "事实"], ["n3-report", "报告"], ["n3-slides", "材料"], ["n3-meet", "会议"]]],
  ["n4", "方案评审", [["n4-plan", "方案制度"], ["n4-slides", "材料"], ["n4-meet", "会议"]]],
  ["n5", "结项汇报", [["n5-slides", "材料"], ["n5-meet", "会议"], ["n5-close", "收尾"]]],
];
const LITE = [
  ...STD.slice(0, 3),
  ["n5", "结项汇报", [["n3-facts", "事实"], ["n3-report", "报告"], ["n5-slides", "材料"], ["n5-meet", "会议"], ["n5-close", "收尾"]]],
];
const DEEP = STD.map(([id, name, kids]) => [id, name, id === "n2" ? [...kids.slice(0, 2), ["n2-verify", "验证"], kids[2]] : kids]);
DEEP.splice(4, 0, ["n3m", "月度例会", [["mm", "例会"]]]);
export const NODES = { lite: LITE, std: STD, deep: DEEP };
export const nodesOf = (depth) => NODES[depth] || STD;

// 项目管理组（跨节点汇总）
export const MANAGE = [["docs", "交付件"], ["plan", "计划"], ["change", "变更"], ["exc", "异常处理"], ["settings", "设置"]];

// 灯：ok 完成 / b 进行 / y 等我 / r 逾期 / g 未就绪；同色还靠形状区分（theme.css .l-*）
export const LIGHTS = [["ok", "完成"], ["b", "进行"], ["y", "等我"], ["r", "逾期"], ["g", "未就绪"]];
const ORD = { ok: 0, g: 1, b: 2, y: 3, r: 4 };

// 节点对应的关口（panorama.columns 次序：启动、调研、分析、设计、验收）；n0 立项在建项时就已完成
const GATE = { n1: 0, n2: 1, n3: 2, n3m: 2, n4: 3, n5: 4 };
// 驾驶舱待办的环节（cockpitTodos 的 seg）落到哪个子项
const SEG_STEP = { requirements: "n1-meet", input: "n2-prep", analysis: "n3-facts", output: "n3-report" };

// 旧路由（四期交付链）→ 新路由段；旧链接（任务箱、通知里存的）照样能打开
export const LEGACY = { kickoff: "n1-mat", requirements: "n1-meet", input: "n2-prep", analysis: "n3-facts", output: "docs", pm: "plan" };

// 每个子项的灯：有我的待办 → 等我；所在关口已过 → 完成；当前关口 → 进行；未到 → 未就绪（逾期待后端给到期日后接）
export function stepLights(p, pano, items, depth) {
  const cols = pano?.columns || [];
  const todo = new Set((items || []).map((t) => SEG_STEP[t.seg]).filter(Boolean));
  const out = {};
  for (const [id, , kids] of nodesOf(depth)) {
    const c = id === "n0" ? { status: p ? "done" : "" } : cols[GATE[id]];
    for (const [seg] of kids) {
      out[seg] = todo.has(seg) ? "y" : c?.status === "done" ? "ok" : c?.status === "cur" ? "b" : "g";   // 有事等我先亮“等我”
    }
  }
  return out;
}

// 节点灯：子项里最要紧的那个；全未就绪为未就绪
export function worst(lights) {
  if (!lights.length || lights.every((l) => l === "g")) return "g";
  return lights.reduce((w, l) => (ORD[l] > ORD[w] ? l : w), "ok");
}

// 当前路径落在哪个节点（展开它）；交付件工作台算在“项目管理 › 交付件”
export function locate(pathname, depth) {
  const seg = pathname.split("/")[3] || "";
  const s = LEGACY[seg] || (seg === "deliverables" ? "docs" : seg);
  const node = nodesOf(depth).find(([, , kids]) => kids.some(([k]) => k === s));
  return { seg: s, node: node?.[0] || "" };
}

// 页面标签（面包屑、顾问对话的当前页）：节点 › 子项，或 项目管理 › 某页；项目主页为“项目主页”
export function stepName(seg, depth, sep = " › ") {
  for (const [, name, kids] of nodesOf(depth)) {
    const k = kids.find(([s]) => s === seg);
    if (k) return `${name}${sep}${k[1]}`;
  }
  const m = MANAGE.find(([s]) => s === seg);
  return m ? `项目管理${sep}${m[1]}` : "";
}
