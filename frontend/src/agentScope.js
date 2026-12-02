// “查看 Agent 运行情况”按键按角色可见（四期 A29，《平台规划刷新设计》2.2）。纯函数，接口权限以后端为准。
// 知识侧运行记录：知识管理员（可重跑、暂停来源）、咨询业务负责人（只读）；跨项目运行状态：咨询业务负责人（只看状态）；
// 五期 A75 补（负责人 11-27 界面只放人要做的事）：项目页里不再有按键和交付链运行面板，运行失败或卡住推卡到“我的任务”；
// 知识专家、顾问没有这个按键。
export function agentScopes(roles, inProject) {
  const r = new Set(roles || []);
  return {
    knowledge: r.has("knowledge_admin") || r.has("project_lead"),
    manageKnowledge: r.has("knowledge_admin"),
    portfolio: r.has("project_lead"),
    inProject: Boolean(inProject),
  };
}

export const showAgentButton = (s) => !s.inProject && (s.knowledge || s.portfolio);
