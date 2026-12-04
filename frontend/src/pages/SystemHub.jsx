import { Link } from "react-router";
import { hasRole, isAuditor, isKnowledge, isSysAdmin, useAuth } from "../auth.jsx";
import { TopBar } from "../components/common.jsx";

// 五期 A52 系统 · 运行与审计（知识中心改版方案 v3.1 第三节）：排查与对账用的页面归拢到这里，不再占侧栏。
// 每张卡按角色显示，路由本身的权限不变。
export const SYSTEM_PAGES = [
  { to: "/indicators", label: "指标看板", desc: "交付与知识运营指标、自动化账本", show: (u) => hasRole(u, "project_lead") },
  { to: "/quality-incidents", label: "质量事件", desc: "泄漏应急、投毒事件、质量问题台账", show: (u) => hasRole(u, "project_lead") },
  { to: "/kb/batches", label: "入库批次", desc: "知识批次与按批次清除", show: (u) => hasRole(u, "knowledge_admin") },
  { to: "/kb/poison", label: "报告疑似投毒", desc: "条目疑似被故意写错时报告并冻结；负责人在此审批处置意见", show: (u) => isKnowledge(u) || hasRole(u, "project_lead") },
  { to: "/kb/sources", label: "来源登记", desc: "公开资料来源与采集状态", show: isKnowledge },
  { to: "/audit", label: "审计日志", desc: "只记长度、摘要哈希和命中类别，不记原文", show: isAuditor },
  { to: "/admin/models", label: "模型配置状态", desc: "模型绑定与网关状态", show: isSysAdmin },
  { to: "/admin/runtime-config", label: "运行层配置", desc: "门槛、开关、阈值；改动须填理由，敏感项二次确认", show: isSysAdmin },
  { to: "/admin/users", label: "用户与角色", desc: "账号、角色分配", show: isSysAdmin },
];

export function systemPagesFor(user) {
  return SYSTEM_PAGES.filter((p) => p.show(user));
}

export default function SystemHub() {
  const { user } = useAuth();
  const pages = systemPagesFor(user);
  return (
    <>
      <TopBar cap="排查与对账" title="系统 · 运行与审计" />
      <div className="sub">日常不用来这里：卡住、超时、异常会自动变成“我的任务”里的卡片。</div>
      <ul className="lst" aria-label="运行与审计页面">
        {pages.map((p) => (
          <li key={p.to} className="sb">
            <Link to={p.to} style={{ color: "var(--tx)" }}>{p.label}</Link>
            <span className="sub">{p.desc}</span>
          </li>
        ))}
        {pages.length === 0 && <li className="sub">你的角色没有可看的运行与审计页面</li>}
      </ul>
    </>
  );
}
