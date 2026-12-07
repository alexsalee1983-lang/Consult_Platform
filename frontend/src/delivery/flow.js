// 六期 A99 交付工序骨架（docs/项目交付整体框架.md 第二、六、七节与 14.2，示意 36、39）：6 阶段 21 节点，
// 按“会议为锚”归到立项 + 5 场客户会的会前 / 会上 / 会后。纯函数，只用项目、全景、定制项“需更新”已有字段，不新增接口；
// 节点页先指向现有页面（输入 / 需求 / 分析 / 输出四页降为“项目资料”，不删）。界面不出现交付链内部编号（第十二节第 1 条）。
// 后续 A100～A122 各自把节点页做实，只改本表的 to，不改骨架。

// 阶段：gate 是全景关口名（产品配置的 STAGES），立项没有关口
export const STAGES = [
  { id: "s0", name: "立项", gate: "" },
  { id: "s1", name: "启动", gate: "启动" },
  { id: "s2", name: "调研", gate: "调研" },
  { id: "s3", name: "分析", gate: "分析" },
  { id: "s4", name: "设计", gate: "设计" },
  { id: "s5", name: "验收结项", gate: "验收" },
];

// 客户会议（项目左栏上半，14.2）：立项 + 5 场会
export const MEETINGS = [
  { id: "m0", name: "立项" },
  { id: "m1", name: "启动会" },
  { id: "m2", name: "现场访谈" },
  { id: "m3", name: "中期汇报" },
  { id: "m4", name: "方案评审" },
  { id: "m5", name: "结项汇报" },
];
export const PHASES = { pre: "会前", in: "会上", post: "会后" };

// 工作页骨架四类（第六节第三级）
export const KINDS = { doc: "文稿", list: "清单", qa: "问答", field: "现场" };

// 21 节点：no 序号、stage 阶段、meet 归哪场会、phase 会前 / 会上 / 会后、kind 工作页类型、meeting 是否客户会议节点、
// gate 是否关口节点、d 关联交付件（内部编号，只用于取状态，不显示）、to 现在落在哪一页（相对项目根）
export const NODES = [
  { no: 1, stage: "s0", meet: "m0", phase: "pre", kind: "list", name: "新建项目与合同导入", to: "input#stage-contract" },
  { no: 2, stage: "s0", meet: "m0", phase: "pre", kind: "list", name: "知识预检", to: "" },
  { no: 3, stage: "s1", meet: "m1", phase: "pre", kind: "doc", name: "启动包（会前）", d: ["D1"], to: "kickoff" },
  { no: 4, stage: "s1", meet: "m1", phase: "post", kind: "qa", meeting: true, name: "启动会回流与刷新", d: ["D1"], to: "requirements#stage-classify" },
  { no: 5, stage: "s1", meet: "m1", phase: "post", kind: "list", gate: true, name: "授权书签回", to: "input#stage-contract" },
  { no: 6, stage: "s2", meet: "m2", phase: "pre", kind: "doc", name: "调研准备", d: ["D2"], to: "deliverables/D2" },
  { no: 7, stage: "s2", meet: "m2", phase: "pre", kind: "list", name: "资料与自评回收", to: "input#stage-prep" },
  { no: 8, stage: "s2", meet: "m2", phase: "in", kind: "field", meeting: true, name: "现场访谈与观察", to: "survey" },
  { no: 9, stage: "s2", meet: "m2", phase: "post", kind: "qa", name: "访谈后补充", to: "analysis" },
  { no: 10, stage: "s2", meet: "m3", phase: "pre", kind: "list", name: "调研事实清单与客户确认", d: ["D3"], to: "deliverables/D3" },
  { no: 11, stage: "s3", meet: "m3", phase: "pre", kind: "list", name: "差距判定", to: "analysis" },
  { no: 12, stage: "s3", meet: "m3", phase: "pre", kind: "doc", name: "差距分析报告", d: ["D4"], to: "deliverables/D4" },
  { no: 13, stage: "s3", meet: "m3", phase: "post", kind: "qa", meeting: true, name: "中期汇报与回流", d: ["D4"], to: "deliverables/D4" },
  { no: 14, stage: "s4", meet: "m4", phase: "pre", kind: "qa", name: "方案取舍", to: "analysis" },
  { no: 15, stage: "s4", meet: "m4", phase: "pre", kind: "doc", name: "目标方案与实施路线图", d: ["D5", "D7"], to: "deliverables/D5" },
  { no: 16, stage: "s4", meet: "m4", phase: "pre", kind: "doc", name: "制度包", d: ["D6"], to: "deliverables/D6" },
  { no: 17, stage: "s4", meet: "m4", phase: "post", kind: "qa", meeting: true, name: "方案评审与回流", d: ["D5", "D6", "D7"], to: "deliverables/D5" },
  { no: 18, stage: "s5", meet: "m5", phase: "pre", kind: "doc", meeting: true, name: "结项汇报", d: ["D8"], to: "deliverables/D8" },
  { no: 19, stage: "s5", meet: "m5", phase: "post", kind: "list", name: "验收", to: "settings" },
  { no: 20, stage: "s5", meet: "m5", phase: "post", kind: "list", name: "数据处置与归档", to: "settings" },
  { no: 21, stage: "s5", meet: "m5", phase: "post", kind: "qa", name: "复盘与沉淀", to: "settings" },
];

const CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳㉑";
export const circled = (no) => CIRCLED[no - 1] || String(no);
// 界面名：节点编号 + 中文名（如“⑫ 差距分析报告”）
export const label = (n) => `${circled(n.no)} ${n.name}`;

// 节点状态 → 显示（七节第 7 条 + v1.1 视觉规范：点 + 文字，不单靠颜色）；颜色走 theme.css 令牌类
export const STATE = {
  ok: ["已完成", "c-g"],    // 人做完且 Agent 审完
  warn: ["待你处理", "c-a"],  // 待人
  blk: ["阻断", "c-r"],
  cur: ["进行中", "c-c"],
  todo: ["未到", "c-n"],
  skip: ["本项目不做", "c-n"],
};

// 阶段状态：按全景关口（done / cur / 其余未到）；立项在项目建好后即完成。没有全景时全部未到。
export function stageStates(pano) {
  const cols = pano?.columns || [];
  const byName = Object.fromEntries(cols.map((c) => [c.name, c.status]));
  const allDone = cols.length > 0 && !pano.current;
  return Object.fromEntries(STAGES.map((s) => {
    if (!s.gate) return [s.id, cols.length ? "done" : "todo"];
    if (allDone && s.gate in byName) return [s.id, "done"];
    const st = byName[s.gate];
    return [s.id, st === "done" ? "done" : st === "cur" ? "cur" : "todo"];
  }));
}

// 需更新：定制项接口 needs_update（{交付件: [章号]}）挂到含该交付件的节点；摘要只写节点名与章号
export function staleOf(n, needs) {
  const seqs = [...new Set((n.d || []).flatMap((c) => needs?.[c] || []))].sort((a, b) => a - b);
  return seqs.length ? `上游定制项有变更，第 ${seqs.join("、")} 章需更新` : "";
}

// 21 节点的状态。输入：项目（交付件状态）、全景（关口、节点 blk）、定制项 needs_update、知识预检（有未推的缺口时 ② 待人）。
// 规则：交付件全签 → 已完成；全景节点阻断 → 阻断；有待签署 → 待你处理；起草中或关口已过仍未签 → 进行中；
// 其余随阶段（已过 → 已完成、当前 → 进行中、未到 → 未到）。
// 产品没有的交付件（或定制项整份去掉的）→ 本项目不做。
export function flowNodes({ p, pano, needs, precheckPending = false }) {
  const ss = stageStates(pano);
  const ds = Object.fromEntries((p?.deliverables || []).map((d) => [d.code, d]));
  const blk = new Set((pano?.nodes || []).filter((x) => x.type === "deliverable" && x.status === "blk").map((x) => x.id.slice("deliv:".length)));
  return NODES.map((n) => {
    const sst = ss[n.stage];
    const mine = (n.d || []).map((c) => ds[c]).filter((d) => d && !d.dropped);
    let state = sst === "done" ? "ok" : sst === "cur" ? "cur" : "todo";
    if (n.d && p && mine.length === 0) state = "skip";
    else if (mine.length) {
      if (mine.every((d) => d.status === "signed")) state = "ok";
      else if (mine.some((d) => blk.has(d.code))) state = "blk";
      else if (mine.some((d) => d.status === "review")) state = "warn";
      else if (state === "ok" || mine.some((d) => d.status === "drafting")) state = "cur";   // 关口已过但还没签、或已起草
    }
    if (n.no === 2 && precheckPending) state = "warn";
    const stale = state === "skip" ? "" : staleOf(n, needs);
    return { ...n, label: label(n), state, stale };
  });
}

// 当前所在会议：第一个还有未完成节点（不含不做的）的会；全部完成时落在最后一场
export function currentMeeting(nodes) {
  const m = MEETINGS.find((x) => nodes.some((n) => n.meet === x.id && !["ok", "skip"].includes(n.state)));
  return (m || MEETINGS[MEETINGS.length - 1]).id;
}

// 下一个客户会议节点（首页“下一个客户会议与关口”）：第一个未完成的会议节点
export const nextMeetingNode = (nodes) => nodes.find((n) => n.meeting && !["ok", "skip"].includes(n.state)) || null;

// 节点链接：相对项目根；“” 是项目首页
export const nodeHref = (base, n) => (n.to ? `${base}/${n.to}` : base);

// 项目资料（页头，不在主路径；原输入 / 需求 / 分析 / 输出四页降到这里）与项目管理
export const MATERIALS = [
  ["input#stage-contract", "合同要点卡与授权台账"],
  ["input#stage-prep", "客户文件"],
  ["settings", "通讯录与成员"],
  ["requirements", "定制项与决定"],
  ["analysis", "判断台"],
  ["output", "交付件总览"],
];
export const MANAGEMENT = [
  ["pm", "计划与周报"],
  ["requirements#stage-classify", "变更单"],
  ["settings", "项目设置"],
];
