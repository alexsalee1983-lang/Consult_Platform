// 六期 C26（issue #1434，全面优化方案定稿 v1 第 4 批第 3 项内容部分）：
// 缺口与补齐“缺口怎么来的”说明与分类标签、投毒处置 5 步流程条的文案，供 A192（#1435）界面直接引用。
// 口径来源：docs/知识健康口径v3.4.md 第二节（对账原因四种、补齐排序、校准与贯穿规则）、
// 54-v4 缺口与补齐顶部说明与投毒处置流程条、app/kb/poison.py 的状态流转、总成 6 节质量事件八步。
// 用词按方案第五节 #1～#3：人批规则与发布叫“审批”，Agent 与专家看内容叫“审核”，专家背书叫“认可”。
import { REASONS } from "./kbHealth.js";

// “缺口怎么来的”顶部说明：三句，按 54-v4 定稿顺序
export const GAP_INTRO = [
  { label: "按产品定义识别", text: "产品视图里选中的检查点逐个槽位对账（有没有、新不新、靠不靠谱、找不找得到），不是“可用”就是缺口，不等项目来触发。" },
  { label: "按紧迫度排先后", text: "不按项目或业务机会加权，排序值 = 受益章节严重度合计 ÷ 预估工时。" },
  { label: "立项预检只看本项目", text: "立项预检只列与本项目章节相关的缺口，有不能写的章出取舍卡。" },
];

// 缺口从哪里来（触发来源）：程序每天对账为主，其余事件当天触发复审
export const GAP_ORIGINS = [
  { id: "reconcile", label: "每日对账", text: "程序每天按产品需求逐个槽位对账，不调模型；非“可用”的槽位记为缺口。" },
  { id: "basis_change", label: "依据换版", text: "依据换版、废止或到生效日，当天重算相关槽位并自动复审。" },
  { id: "feedback", label: "顾问反馈", text: "顾问标记条目“不对”或“过时”，该槽位当即降为勉强并复审。" },
  { id: "expiry", label: "到期复核", text: "条目到有效期由 Agent 比对签字改动与顾问反馈，有异常才降为过时。" },
  { id: "zero_hit", label: "检索零命中", text: "同类检索零命中满 3 次，生成新增槽位提议卡给产品专家。" },
];

// 缺口原因（分类标签，与健康总览热力格角标同一套词，键同 kbHealth.js REASONS）
export const GAP_REASON_TEXT = {
  missing: "槽位没有挂载条目；依据层条款清单里有一条没有现行条目也算没有。",
  stale: "条目已换版、废止，或到期复核发现异常。",
  untrusted: "AI 基线未过该层门槛，或条目之间的冲突还没定。",
  unfound: "库里有，但用槽位检索词检索时前 5 条里找不到，写稿时等于没有。",
  upcoming: "新版即将生效，先算勉强，写明生效日。",
};
// #1790 AC-gap-02（总成 6.0 第 4 条）：缺口状态与原因的唯一说法——缺口与补齐、项目全景准备度卡都用它，
// 字段取后端 reconcile.gap_status（status_label 四态之一、reason_label 四类原因）；待认可加标签（6.0 第 3 条 D2）
export function gapStatusText(g) {
  if (!g?.status_label) return "";
  return [g.status_label, g.reason_label, g.endorse_pending ? "待认可" : ""].filter(Boolean).join(" · ");
}
export const GAP_REASONS = Object.keys(REASONS).map((id) => ({ id, label: REASONS[id], text: GAP_REASON_TEXT[id] }));

// 页内类别筛选（键同 KbGaps.jsx GAP_KINDS 的 id，“”= 默认）
export const GAP_KIND_TEXT = {
  "": "要人补的缺口，按紧迫度 ÷ 预估工时排序，写明补完解锁几章。",
  pool: "规则挂不上、Agent 只给出中低置信候选的条目，确认挂哪个检查点后自动出池。",
  onto: "新增或修改控制项、检查点的提议，由专家认可、知识管理员核对后生效。",
  rev: "补齐过程中要人确认来源或手动下载原件的缺口。",
  archive: "180 天没有被引用的条目，知识管理员按批确认归档；归档只退出默认检索，不删除。",
};

// 投毒处置 5 步流程条（知识运营 › 投毒处置页签；与质量事件八步衔接：第 5 步之后按八步走影响评估、根因、纠正预防）
export const POISON_STEPS = [
  { id: "report", label: "发现", text: "知识专家、知识管理员、业务负责人报告疑点，或程序发现写给 AI 的指令、异常数值、提交过快。" },
  { id: "freeze", label: "冻结", text: "受影响条目当场冻结，停止被检索；已引用处按引用关系反查。" },
  { id: "propose", label: "核实处置", text: "知识管理员核实后提处置意见：清除、部分清除或恢复（判定误报）。" },
  { id: "approve", label: "审批", text: "业务负责人批准或驳回，提意见的人不能自己批。" },
  { id: "ledger", label: "记入质量事件", text: "批准后平台执行处置并记入质量事件，后续按八步做影响评估、根因与纠正预防。" },
];

// 后端状态（app/kb/poison.py STATUSES）→ 当前停在第几步（0 起）；closed 表示 5 步全部完成
export function poisonStep(status) {
  return { notice: 0, frozen: 2, proposed: 3, closed: POISON_STEPS.length }[status] ?? 0;
}
