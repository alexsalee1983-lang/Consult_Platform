import { Link } from "react-router";
import { hasRole, isSysAdmin, PASSWORD_PATH, useAuth } from "../auth.jsx";
import { PageHeader, StatusChip } from "../components/kit.jsx";

// 六期 A88 设置（平台整体设计总成决定 5）：个人设置人人可改；平台设置按角色显示，复用原有页面，路由与后端权限不变。
// 通知方式、默认首页后端还没有支持，先只放修改口令（列为后续）。
export const PERSONAL_SETTINGS = [
  { to: PASSWORD_PATH, label: "修改口令", desc: "口令有效期与复杂度按平台口令策略" },
];

const lead = (u) => hasRole(u, "project_lead");
// to 为空表示只读说明（该角色没有对应页面的权限）
export const PLATFORM_SETTINGS = [
  { to: "/admin/users", label: "用户与角色", desc: "账号、角色分配", show: isSysAdmin },
  { to: "/admin/models", label: "模型配置", desc: "模型绑定与网关状态", show: isSysAdmin },
  { to: "/admin/runtime-config", label: "运行层门槛与开关", desc: "门槛、开关、阈值；改动须填理由，敏感项生成负责人审批卡", show: isSysAdmin },
  { to: "/settings/rules", label: "规则与阈值", desc: "规则集 r# 版本；改动写理由，负责人审批后生效（知识管理员可提议）；敏感设置的审批卡也在这里",
    show: (u) => lead(u) || hasRole(u, "knowledge_admin") },
  { label: "保留期", desc: "项目资料验收后默认保留 6 个月（0～24 个月），在项目“设置 · 验收与保留期”登记；到期删除计划见资料删除",
    show: (u) => lead(u) || isSysAdmin(u), link: (u) => (lead(u) ? "/deletions" : "") },
];

export function platformSettingsFor(user) {
  return PLATFORM_SETTINGS.filter((p) => p.show(user)).map((p) => ({ ...p, to: p.link ? p.link(user) : p.to }));
}

function Item({ p }) {
  return (
    <li className="sb">
      {p.to ? <Link to={p.to} style={{ color: "var(--tx)" }}>{p.label}</Link> : <span className="row" style={{ gap: 6 }}>{p.label}<StatusChip>只读</StatusChip></span>}
      <span className="sub">{p.desc}</span>
    </li>
  );
}

export default function Settings() {
  const { user } = useAuth();
  const platform = platformSettingsFor(user);
  return (
    <>
      <PageHeader cap="账户与平台" title="设置" desc="个人设置人人可改；平台设置按角色显示" />
      <section className="pnl pad" aria-label="个人设置">
        <h2 className="h2">个人设置</h2>
        <ul className="lst">{PERSONAL_SETTINGS.map((p) => <Item key={p.label} p={p} />)}</ul>
      </section>
      {platform.length > 0 && (
        <section className="pnl pad" aria-label="平台设置">
          <h2 className="h2">平台设置</h2>
          <ul className="lst">{platform.map((p) => <Item key={p.label} p={p} />)}</ul>
        </section>
      )}
    </>
  );
}
