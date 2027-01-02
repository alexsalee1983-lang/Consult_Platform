import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { api } from "../api.js";
import { serverNow } from "../localDate.js";
import { Legend, StackBars } from "../components/charts.jsx";
import { PASSWORD_PATH, ROLE_NAMES, useAuth } from "../auth.jsx";
import { FRONTEND_SHA } from "../version.js";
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

export const NOTIFY_MODES = [
  { key: "urgent", label: "只推“今天必须”和超时升级" },
  { key: "all", label: "每张卡都推送" },
];

// issue 2621（v10.2 me）：键值两列——姓名、角色、口令、默认首页、通知、界面密度、版本；通知方式与每日汇总是实际功能，保留可改
const short = (sha) => (sha ? String(sha).slice(0, 7) : "");
export function versionText(ver) {
  const be = short(ver?.sha);
  return `前端 ${short(FRONTEND_SHA) || "dev"} · 后端 ${be || "—"}`;
}

function Prefs() {
  const { user, savePrefs, refresh } = useAuth();
  const nav = useNavigate();
  const [msg, setMsg] = useState("");
  const [ver, setVer] = useState(null);
  useEffect(() => { api.version().then(setVer, () => setVer(null)); }, []);
  const p = user?.prefs;
  const retry = () => refresh?.().catch(() => {});   // 可忽略：重试失败时仍停在本提示，可再点重试
  const save = async (change) => {
    setMsg("保存中…");
    try { await savePrefs(change); setMsg("已保存"); } catch (e) { setMsg(e.message || "保存失败"); }
  };
  const name = user?.displayName || user?.username || "";
  const roles = (user?.roles || []).map((r) => ROLE_NAMES[r] || r).join("、") || "—";
  return (
    <>
      <dl className="dl-kv g12" aria-label="个人信息">
        <div><dt className="t3">姓名</dt><dd>{name || "—"}</dd></div>
        <div><dt className="t3">角色</dt><dd>{roles}</dd></div>
        <div><dt className="t3">口令</dt><dd>
          <button type="button" className="u-btn sm" onClick={() => nav(PASSWORD_PATH)}>修改口令</button>
          <span className="sub"> {PERSONAL_SETTINGS[0].desc}</span>
        </dd></div>
        {p && p.home_options.length > 0 && (
          <div><dt className="t3">默认首页</dt><dd>
            <span className="u-seg" role="group" aria-label="默认首页">
              {p.home_options.map((o) => (
                <button key={o.key} type="button" className={p.home_page === o.key ? "on" : undefined} aria-pressed={p.home_page === o.key}
                  onClick={() => p.home_page !== o.key && save({ home_page: o.key })}>{o.label}</button>
              ))}
            </span>
            <span className="sub"> 登录后先打开这一页</span>
          </dd></div>
        )}
        <div><dt className="t3">通知</dt><dd>
          <div className="sub">站内通知中心（单一推送通道）；超时 3 个工作日提醒</div>
          {p ? (
            <fieldset aria-label="通知" className="fs0 col g6">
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
            </fieldset>
          ) : <LoadFail what="个人偏好" onRetry={retry} />}
        </dd></div>
        <div><dt className="t3">界面密度</dt><dd><DensityToggle label="界面密度" /></dd></div>
        <div><dt className="t3">版本</dt><dd>{versionText(ver)}</dd></div>
      </dl>
      {msg && <span className="sub" role="status">{msg}</span>}
    </>
  );
}

// 六期 2009（60-v10 me）：近 7 天通知——要你动手（today 层）与推进（其余）分日堆叠；只数条数
// issue 2628：优先用后端 week（分日计数，不受列表截断）；老后端没给时按通知列表自己数
const NT_COLOR = { act: "var(--amber)", go: "var(--cyan)" };
function countWeek(items) {
  const day0 = new Date(serverNow()); day0.setHours(0, 0, 0, 0);   // issue 2311：按服务器北京时间
  const days = [], act = Array(7).fill(0), go = Array(7).fill(0);
  for (let i = 6; i >= 0; i--) { const d = new Date(day0); d.setDate(d.getDate() - i); days.push(`${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`); }
  for (const n of items) {
    const i = 6 - Math.floor((day0.getTime() / 1000 + 86400 - (n.ts || 0)) / 86400);
    if (i >= 0 && i < 7) (n.layer === "today" ? act : go)[i] += 1;
  }
  return { days, act, go };
}

export function NotifyTrend() {
  const [res, setRes] = useState(null);
  useEffect(() => { api.notifications().then((r) => setRes(r || {}), () => setRes(null)); }, []);
  if (!res) return null;
  const { days, act, go } = res.week?.days?.length === 7 ? { days: res.week.days, act: res.week.action, go: res.week.progress } : countWeek(res.items || []);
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
      <PageHeader cap="账户区 · 本人可改" title="个人设置" />
      <div className="ch-pair c-2-1">
        <section className="pnl pad" aria-label="个人设置">
          <Prefs />
          <div className="mt12"><ProxyPeriod /></div>
        </section>
        <NotifyTrend />
      </div>
    </>
  );
}
