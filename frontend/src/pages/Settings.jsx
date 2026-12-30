import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { serverNow } from "../localDate.js";
import { Legend, StackBars } from "../components/charts.jsx";
import { PASSWORD_PATH, useAuth } from "../auth.jsx";
import { LoadFail } from "../components/common.jsx";
import { PageHeader } from "../components/kit.jsx";
import { DensityToggle } from "../components/ListTools.jsx";
import ProxyPeriod from "../components/ProxyPeriod.jsx";

// 六期 A88 设置（平台整体设计总成决定 5）：个人设置人人可改；平台设置按角色显示，复用原有页面，路由与后端权限不变。
// 六期 C3（#918）：个人设置补通知方式、每日汇总、默认首页（只影响自己）；健康总览已对全体业务角色只读，不再设开关。
export const PERSONAL_SETTINGS = [
  { to: PASSWORD_PATH, label: "修改口令", desc: "口令有效期与复杂度按平台口令策略" },
];

// #2009（60-v10 个人设置 me）：原“平台设置”区块删去——保留期在底部账户区（跳 规则与阈值 › 交付规则，总成 2.3），资料删除在“我的项目”，设置页不再重复

function Item({ p }) {
  return (
    <li className="sb">
      <Link to={p.to} className="tx">{p.label}</Link>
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

// 六期 2009（60-v10 me）：近 7 天通知——要你动手（today 层）与推进（其余）分日堆叠；数据取通知中心已有列表，只数条数
const NT_COLOR = { act: "var(--amber)", go: "var(--cyan)" };
export function NotifyTrend() {
  const [items, setItems] = useState(null);
  useEffect(() => { api.notifications().then((r) => setItems(r.items || []), () => setItems(null)); }, []);
  if (!items) return null;
  const day0 = new Date(serverNow()); day0.setHours(0, 0, 0, 0);   // issue 2311：按服务器北京时间
  const days = [], act = Array(7).fill(0), go = Array(7).fill(0);
  for (let i = 6; i >= 0; i--) { const d = new Date(day0); d.setDate(d.getDate() - i); days.push(`${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`); }
  for (const n of items) {
    const i = 6 - Math.floor((day0.getTime() / 1000 + 86400 - (n.ts || 0)) / 86400);
    if (i >= 0 && i < 7) (n.layer === "today" ? act : go)[i] += 1;
  }
  const series = [{ key: "act", label: "要你动手", values: act, color: NT_COLOR.act }, { key: "go", label: "推进", values: go, color: NT_COLOR.go }];
  return (
    <section className="pnl pad" aria-label="近 7 天通知">
      <h2 className="h2">近 7 天通知</h2>
      <StackBars days={days} series={series} h={160} label={`近 7 天通知（${days[0]}～${days[6]}）`} />
      <div className="row wrap ai-s">
        <Legend parts={series.map((s) => ({ label: s.label, value: s.values.reduce((a, b) => a + b, 0), color: s.color }))} />
        <div className="sub">要你动手的才提醒，推进类只进通知中心。</div>
      </div>
    </section>
  );
}

export default function Settings() {
  return (
    <>
      <PageHeader cap="设置 · 所有人" title="设置" desc="个人设置人人可改，只影响自己" />
      <section className="pnl pad" aria-label="个人设置">
        <h2 className="h2">个人设置 <span className="xs t3">本人可改</span></h2>
        <ul className="lst">{PERSONAL_SETTINGS.map((p) => <Item key={p.label} p={p} />)}</ul>
        <div className="col g12 mt12"><Prefs /><ProxyPeriod /></div>
      </section>
      <NotifyTrend />
    </>
  );
}
