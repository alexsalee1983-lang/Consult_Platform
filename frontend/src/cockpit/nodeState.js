// issue 1498（工序 v2 4.1 / 4.2，59 稿 NodeHeader）：节点 5 态“该谁动手”。后端 GET /api/projects/{code}/node-states 给状态机
// blocked / drafting / review / client / done + 需更新，这里按当前用户角色翻译成说法、挑灯形。纯函数，便于单测。
import { delivStep } from "./navTree.js";

export const STATES = ["blocked", "drafting", "review", "client", "done"];
// 灯：一色一义、同色靠形状分（theme.css .l-*）——灰虚线圈 / 青半实心 / 琥珀菱形 / 青空心带时钟 / 绿勾
export const STATE_LAMP = { blocked: "g", drafting: "b", review: "y", client: "c", done: "ok" };
export const STATE_NAME = { blocked: "等前置", drafting: "Agent 起草中", review: "待你处理", client: "待客户", done: "已定稿" };
export const WAIT_NAME = "等模型恢复";

// 现在该谁动手：轮到人时，本人有卡或本人就是该环节的人（项目经理环节且本人是项目经理）→“待你处理”，否则说清是谁
export function who(step, { isPm = false, down = false } = {}) {
  if (!step) return "";
  if (down && step.state === "drafting") return WAIT_NAME;   // issue 1764（附录 F.3）：模型不可用时“起草中”改“等模型恢复”
  if (step.state !== "review") return STATE_NAME[step.state] || "";
  if (step.mine > 0 || (isPm && step.owner === "项目经理")) return "待你处理";
  return `待${step.owner || "项目成员"}处理`;
}

// 取某个子项
export function stepOf(ns, seg) {
  for (const n of ns?.nodes || []) {
    const s = n.steps.find((x) => x.seg === seg);
    if (s) return s;
  }
  return null;
}

// 节点灯：子项里最要紧的——有人要动手 > 待客户 > 起草中；全定稿为定稿，全等前置为等前置，定稿与等前置混着算进行中
export function nodeState(steps) {
  const ss = (steps || []).map((s) => s.state);
  if (!ss.length || ss.every((s) => s === "blocked")) return "blocked";
  if (ss.every((s) => s === "done")) return "done";
  return ["review", "client", "drafting"].find((k) => ss.includes(k)) || "drafting";
}

// 任务卡链接落到哪个子项（与后端 node_states.seg_of_link 一致）：交付件链接按交付件归属
export function segOfLink(link, code) {
  const [path, query = ""] = (link || "").split("?");
  const parts = path.replace(/^\/+|\/+$/g, "").split("/");
  if (parts.length < 3 || parts[0] !== "project" || decodeURIComponent(parts[1]) !== code) return "";
  if (parts[2] === "deliverables" && parts[3]) return delivStep(parts[3]);
  const d = new URLSearchParams(query.split("#")[0]).get("d");
  if (parts[2] === "docs" && d) return delivStep(d);
  return parts[2].split("#")[0];
}

// 左栏每段“待我处理”数：只取我的任务（A188 单一来源，同驾驶舱“本项目待办”的 byProject 口径）按子项落段
export function mineBySeg(tasks, code) {
  const out = {};
  for (const t of tasks || []) {
    if (t.blocked || t.project_code !== code) continue;
    const s = segOfLink(t.link, code);
    if (s) out[s] = (out[s] || 0) + 1;
  }
  return out;
}
