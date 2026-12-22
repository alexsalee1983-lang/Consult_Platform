import { useState } from "react";
import { Link } from "react-router";
import { hasRole, isSysAdmin, PASSWORD_PATH, useAuth } from "../auth.jsx";
import { LoadFail } from "../components/common.jsx";
import { PageHeader, StatusChip } from "../components/kit.jsx";
import { DensityToggle } from "../components/ListTools.jsx";
import ProxyPeriod from "../components/ProxyPeriod.jsx";

// 六期 A88 设置（平台整体设计总成决定 5）：个人设置人人可改；平台设置按角色显示，复用原有页面，路由与后端权限不变。
// 六期 C3（#918）：个人设置补通知方式、每日汇总、默认首页（只影响自己）；健康总览已对全体业务角色只读，不再设开关。
export const PERSONAL_SETTINGS = [
  { to: PASSWORD_PATH, label: "修改口令", desc: "口令有效期与复杂度按平台口令策略" },
];

const lead = (u) => hasRole(u, "project_lead");
// to 为空表示只读说明（该角色没有对应页面的权限）
export const PLATFORM_SETTINGS = [
  // #968（54-v4 第 4 条）：系统管理员的用户、模型、运行配置在左栏“系统 › 平台管理”四页签，设置里不再重复
  // 规则与阈值移到账户区（54-v4 定稿，#917），不在设置页列
  // 六期 A151（走查 LD24）：保留期只读说明，不再落到删除队列；删除队列单独一项
  { label: "保留期", desc: "项目资料验收后默认保留 6 个月（0～24 个月），在项目“结项汇报 › 收尾”登记；到期前 30 天提醒，到期由平台发起删除申请",
    show: (u) => lead(u) || isSysAdmin(u) },
  { to: "/projects?tab=deletions", label: "资料删除", desc: "删除确认队列与删除记录导出", show: lead },
];

export function platformSettingsFor(user) {
  return PLATFORM_SETTINGS.filter((p) => p.show(user)).map((p) => ({ ...p, to: p.link ? p.link(user) : p.to }));
}

function Item({ p }) {
  return (
    <li className="sb">
      {p.to ? <Link to={p.to} className="tx">{p.label}</Link> : <span className="row g6">{p.label}<StatusChip>只读</StatusChip></span>}
      <span className="sub">{p.desc}</span>
    </li>
  );
}

export const NOTIFY_MODES = [
  { key: "urgent", label: "只推“今天必须”和超时升级" },
  { key: "all", label: "每张卡都推送" },
];

function Prefs() {
  const { user, savePrefs, refresh } = useAuth();
  const [msg, setMsg] = useState("");
  const p = user?.prefs;
  if (!p) return <LoadFail what="个人偏好" onRetry={() => refresh?.().catch(() => {})} />;   // 可忽略：重试失败时仍停在本提示，可再点重试
  const save = async (change) => {
    setMsg("保存中…");
    try { await savePrefs(change); setMsg("已保存"); } catch (e) { setMsg(e.message || "保存失败"); }
  };
  return (
    <>
      <fieldset aria-label="通知" className="fs0 col g6">
        <legend className="tx">通知</legend>
        {NOTIFY_MODES.map((m) => (
          <label key={m.key} className="row g6">
            <input type="radio" name="notify_mode" value={m.key} checked={p.notify_mode === m.key}
              onChange={() => save({ notify_mode: m.key })} />{m.label}
          </label>
        ))}
        <label className="row g6">
          <input type="checkbox" name="notify_digest" checked={p.notify_digest}
            onChange={(e) => save({ notify_digest: e.target.checked })} />其余每天一封汇总（08:30）
        </label>
        <span className="sub">推送在左栏“我的任务”角标上；其余待办在“我的任务”里照常可见</span>
      </fieldset>
      {p.home_options.length > 0 && (
        <label className="row" aria-label="默认首页">
          <span className="tx">默认首页</span>
          <select className="sm" value={p.home_page}
            onChange={(e) => save({ home_page: e.target.value })}>
            {p.home_options.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
          </select>
          <span className="sub">登录后先打开这一页</span>
        </label>
      )}
      <div className="row g6">
        <span className="tx">界面密度</span><DensityToggle label="界面密度" />
        <span className="sub">只改表格与清单的行距，记在本机，全平台一个开关</span>
      </div>
      {msg && <span className="sub" role="status">{msg}</span>}
    </>
  );
}

export default function Settings() {
  const { user } = useAuth();
  const platform = platformSettingsFor(user);
  return (
    <>
      <PageHeader cap="设置 · 所有人" title="设置" desc="账户与平台：个人设置人人可改，只影响自己；平台设置按角色显示" />
      <section className="pnl pad" aria-label="个人设置">
        <h2 className="h2">个人设置</h2>
        <ul className="lst">{PERSONAL_SETTINGS.map((p) => <Item key={p.label} p={p} />)}</ul>
        <div className="col g12 mt12"><Prefs /><ProxyPeriod /></div>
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
