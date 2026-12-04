// 六期 A64：知识健康热力格的显示口径。数据来自 GET /api/kb/health-dims（五期 B55，后端 app/kb/health_dims.py）：
// 三维（够不够 / 新不新 / 靠不靠谱）各按阈值定色，最差一维定格子颜色，格内数字 = 最差一维得分；
// 红格分两种：带原因（近期项目要用的必填缺、所引依据作废）为 ⛔不能写，其余为“能写但把握不大”。
export const DIM_LABELS = { enough: "够不够", fresh: "新不新", reliable: "靠不靠谱" };
export const DIM_KEYS = Object.keys(DIM_LABELS);

const STATES = {
  green: ["够写", "hc-g"], orange: ["能写，有短板", "hc-o"], weak: ["能写但把握不大", "hc-r"],
  blocked: ["⛔不能写", "hc-r hc-x"], na: ["不需要", "hc-n"],
};

export function cellState(cell) {
  const s = cell?.status;
  const kind = s === "green" || s === "orange" ? s : s === "red" ? (cell.red_level === "blocked" ? "blocked" : "weak") : "na";
  return { kind, label: STATES[kind][0], cls: STATES[kind][1] };
}

// 后端缺项编号：“控制项.检查点”、“控制项:判断工具”、“控制项:公司实践”
export function missingLabel(code) {
  const i = code.indexOf(":");
  if (i >= 0) {
    const what = code.slice(i + 1);
    return { control: code.slice(0, i), what: what === "公司实践" ? what : `判断工具 ${what}` };
  }
  const j = code.lastIndexOf(".");
  return { control: code.slice(0, j), what: `检查点 ${code.slice(j + 1)}` };
}

export function blockTexts(cell) {
  const out = [];
  for (const r of cell?.blocked_reasons || []) {
    if (r === "recent_required_missing") out.push(`近期项目要用的必填检查点缺 ${cell.required_missing_count} 项`);
    else if (r === "void_basis") out.push(`所引依据已废止或被替代：${(cell.void_basis || []).join("、")}`);
  }
  return out;
}

export function cellTitle(product, domain, cell) {
  const st = cellState(cell);
  const head = `${product} × ${domain} · ${st.label}`;
  if (st.kind === "na") return head;
  const dims = DIM_KEYS.map((k) => `${DIM_LABELS[k]} ${cell.dims[k]}`).join(" · ");
  const miss = cell.required_missing_count ? `\n必填缺 ${cell.required_missing_count} 项` : "";
  return `${head} ${cell.score}\n${dims}${miss}`;
}

// 近期可写率配色（只是页面提示色，不是门槛）
export function rateTone(rate) {
  if (rate === null || rate === undefined) return "";
  return rate >= 80 ? "ok" : rate >= 50 ? "amber" : "crim";
}

// 选中格子写进地址（?cell=SOC:MON），我的项目等页面可直接链到某一格
export const cellKey = (product, domain) => `${product}:${domain}`;
export function parseCellKey(v) {
  const m = /^([^:]+):([^:]+)$/.exec(v || "");
  return m ? [m[1], m[2]] : null;
}
