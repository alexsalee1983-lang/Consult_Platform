// issue 1233（54-v4 RACI / head / notready / M.reopen）：工序页横切——页头三格、三态、重新打开。纯函数，便于 node --test。
// 三格“录入 · 审阅 · 签字或客户确认”从团队表（项目成员）取值：项目经理 = 审阅与默认签署人，项目成员 = 顾问起草（总成 5.3 第 7 条）。
import { nodesOf, STEP_DELIV } from "./navTree.js";

// 第三格按工序定（底稿 ROLES 第 3 列）；{pm} 换成项目经理
const SIGN = {
  "p0-facts": "{pm} · 关口 0 放行", "p0-contract": "客户 · 确认单签回即锁定", "p0-team": "—（内部）", "p0-kb": "—（内部）",
  "n1-mat": "{pm}签署 · 客户会上确认", "n1-meet": "客户 · 授权书与确认单签回（关口①）",
  "n2-prep": "客户 · 日程确认", "n2-run": "受访人确认", "n2-verify": "客户 · 抽样范围同意", "n2-back": "客户 · 按基线提供",
  "n3-facts": "客户 · 中期会上按域确认", "n3-report": "{pm}签署 · 客户确认", "n3-slides": "{pm}签署", "n3-meet": "客户 · 会上确认",
  "n4-plan": "{pm}签署 · 客户评审", "n4-slides": "{pm}签署", "n4-meet": "客户 · 取舍点决定",
  "n5-slides": "{pm}签署", "n5-meet": "客户 · 验收单签回（关口③）", "n5-close": "业务负责人终确认 · 客户签收删除确认书", mm: "客户 · 纪要确认",
};
// 走“顾问起草 → 项目经理复核 → 专家审阅 → 签署”评审链的工序
const CHAIN = new Set(["n1-mat", "n3-report", "n3-slides", "n4-plan", "n4-slides", "n5-slides"]);
const isMeet = (seg) => seg.endsWith("-meet") || seg === "mm";

const names = (ms, role) => (ms || []).filter((m) => m.project_role === role).map((m) => m.display_name || m.username).join("、");

// 三格 + 第四格说明；不是工序页返回 null
export function raci(seg, members) {
  if (!(seg in SIGN)) return null;
  const pm = names(members, "manager") || "项目经理（待配）";
  const writers = names(members, "member") || pm;
  const sign = SIGN[seg].replace("{pm}", pm);
  const input = seg === "p0-kb" ? "自动预检"
    : seg === "p0-contract" || seg === "p0-team" ? `${pm}（项目经理）`
      : seg === "p0-facts" ? `${pm}（项目经理）· 成员补缺口`
      : seg === "n5-close" ? `${pm}（项目经理）发起处置`
        : `${writers}（${isMeet(seg) ? "会上记录" : "顾问起草"}）`;
  const review = seg === "p0-team" ? "—（团队表本身）"
    : CHAIN.has(seg) ? `${pm}复核 → 知识专家审阅`
      : seg === "p0-kb" ? `${pm}（只处理需要你做的事）`
        : seg === "n3-facts" ? `${pm}（只看低置信与冲突）` : `${pm}（项目经理）`;
  const first = input.split(/[（、]/)[0];
  const note = seg === "p0-kb" ? `合同要点抽取后自动运行，有需要你做的事才进 ${pm} 的“我的任务”`
    : `前置完成后自动进 ${first} 的“我的任务”`;
  return { input, review, sign, note, split: sign.includes("签署") };
}

// 三态：由工序树的灯推（同一来源，左栏灯与页头一致）；ok 已完成、g 未就绪、x 本项目不做，其余作业中
export const STATE_NAME = { todo: "未就绪", work: "作业中", done: "已完成", skip: "本项目不做" };
export const STATE_CLS = { todo: "c-n", work: "c-c", done: "c-g", skip: "c-n" };
export function stepState(light) {
  if (!light) return "";
  return { ok: "done", g: "todo", x: "skip" }[light] || "work";
}

// 未就绪时等什么：上一节点（档位内的次序）
export function waitFor(seg, depth) {
  const nodes = nodesOf(depth);
  const i = nodes.findIndex(([, , kids]) => kids.some(([k]) => k === seg));
  return i > 0 ? `${nodes[i - 1][1]}完成` : "立项完成";
}

// 重新打开能打开什么：本工序关联、已签署的交付件（没有关联交付件的工序没有定稿版本，不显示按钮）
export function reopenable(seg, p) {
  const codes = STEP_DELIV[seg] || [];
  return (p?.deliverables || []).filter((d) => codes.includes(d.code) && !d.dropped && d.status === "signed").map((d) => d.code);
}
