// 六期 A130：驻场日报（示意 54 v4 m2-daily）——每天程序汇总，驻场期间替代周报，项目组内部看。
// 四个数字（今日访谈、新增资料、新增冲突、还缺资料）+ 场次累计线（计划 vs 已访，旁边一句结论）+ 明天 + 还缺资料 + 待确认项。
// 只写受访角色不写姓名；数据全部来自后端 GET /onsite/daily，不调模型。
// issue 1345：“发项目组”推到其他成员的“我的任务”（站内，不外发）；从卡片进来带 ?day=，打开即收卡。
import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api.js";
import { cumLines } from "../onsiteDaily.js";
import { EmptyState, StatusChip } from "./kit.jsx";
import { LoadFail, Loading } from "./common.jsx";

const W = 560, H = 150;

function Stat({ cap, num, sub, warn }) {
  return (
    <div className="pnl pad f1 mw0">
      <div className="cap">{cap}</div>
      <b className={`mono ind-big${warn ? " od-warn" : ""}`}>{num}</b>
      <div className="sub">{sub}</div>
    </div>
  );
}

function CumChart({ d }) {
  const l = cumLines(d.series, W, H);
  return (
    <section className="pnl pad" aria-label="场次累计">
      <div className="row g14">
        <b>场次累计</b>
        <span className="sub"><i className="od-lg" />计划 <i className="od-lg done" />已访</span>
      </div>
      {l ? (
        <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="场次累计线（计划与已访）">
          <polyline points={l.planned} fill="none" stroke="var(--tx3)" strokeWidth="2" strokeDasharray="6 4" />
          <polyline points={l.done} fill="none" stroke="var(--cyan)" strokeWidth="2" strokeLinejoin="round" />
        </svg>
      ) : null}
      <div className="sub tx2">{d.conclusion}</div>
    </section>
  );
}

export default function OnsiteDaily({ code, base }) {
  const [params] = useSearchParams();
  const [day, setDay] = useState(() => params.get("day") || "");
  const [d, setD] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState("");
  const push = async () => {
    setBusy(true); setErr(""); setSent("");
    try { const r = await api.pushOnsiteDaily(code, d.date); setSent(`已发项目组 ${r.recipients} 人（站内“我的任务”）`); load(); }
    catch (e) { setErr(typeof e.message === "string" ? e.message : "发送失败"); } finally { setBusy(false); }
  };
  const load = useCallback(async () => {
    setErr("");
    try { setD(await api.onsiteDaily(code, day)); } catch (e) { setErr(e.message || "加载失败"); }
  }, [code, day]);
  useEffect(() => { load(); }, [load]);

  if (!d) return err ? <LoadFail what="驻场日报" onRetry={load} /> : <Loading inline />;
  const iv = d.interviews;
  return (
    <section aria-label="驻场日报">
      <div className="row g14 mb12">
        <b>驻场日报 · {d.date.slice(5)} {d.weekday}</b>
        <span className="sub">每天程序汇总，驻场期间替代周报；项目组内部看</span>
        <span className="f1" />
        <button type="button" className="u-btn sm" onClick={() => setDay(d.prev)}>上一天</button>
        <button type="button" className="u-btn sm" onClick={() => setDay(d.next)}>下一天</button>
        {day && <button type="button" className="u-btn sm" onClick={() => setDay("")}>回到今天</button>}
        <button type="button" className="u-btn pri sm" disabled={busy} onClick={push}>发项目组</button>
      </div>
      {(sent || d.pushed) && (
        <div className="sub mb12" role="status">{sent || `已发项目组 ${d.pushed.recipients} 人 · ${d.pushed.sent_by}`}</div>
      )}
      {err && <div className="note-amber mb12">{err}</div>}
      <div className="row g14 mb12">
        <Stat cap="今日访谈" num={`${iv.today_done} / ${iv.today_total}`} sub={`累计 ${iv.done} / ${iv.total}`} />
        <Stat cap="新增资料" num={d.materials.today} sub={`累计 ${d.materials.total} 份`} />
        <Stat cap="新增冲突" num={d.conflicts.today} sub={`累计 ${d.conflicts.total}`} warn={d.conflicts.today > 0} />
        <Stat cap="还缺资料" num={d.missing.count} sub={d.missing.overdue ? `逾期 ${d.missing.overdue}` : "均未到期"} warn={d.missing.count > 0} />
      </div>
      <CumChart d={d} />
      <div className="row g14 mt6 od-top">
        <section className="pnl pad f1 mw0" aria-label="明天">
          <b>明天{d.tomorrow.date && ` ${d.tomorrow.date.slice(5)}`}</b>
          {d.tomorrow.sessions.length ? (
            <ul className="lst">
              {d.tomorrow.sessions.map((s) => <li key={`${s.start}-${s.role}`}><span className="mono">{s.start}</span> {s.role}</li>)}
            </ul>
          ) : <div className="sub">日程里后面没有访谈了</div>}
        </section>
        <section className="pnl pad f1 mw0" aria-label="还缺的资料">
          <div className="row g14"><b>还缺的资料</b><span className="f1" /><Link className="u-btn sm" to={`${base}/n2-run?tab=collect`}>资料回流基线</Link></div>
          {d.missing.items.length ? (
            <div className="tbl-wrap">
              <table aria-label="还缺的资料清单" className="tbl">
                <thead><tr><th align="left">资料</th><th align="left">提供人</th><th align="left">约定</th></tr></thead>
                <tbody>
                  {d.missing.items.map((m) => (
                    <tr key={m.name}><td>{m.name}</td><td>{m.provider}</td>
                      <td>{m.due_on ? m.due_on.slice(5) : "—"}{m.overdue && <> <StatusChip tone="danger">逾期</StatusChip></>}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <EmptyState title="资料都已回流">资料清单基线里没有未提供的项。</EmptyState>}
        </section>
      </div>
      <section className="pnl pad mt6" aria-label="待确认项">
        <b>会后待确认项 {d.pending_confirm.count}</b>
        {d.pending_confirm.count ? (
          <ul className="lst">
            {d.pending_confirm.meetings.map((m) => (
              <li key={m.meeting_id}>{m.kind_name} {m.count} 项 —— 在该会议“回收”页签下载离线确认表、导入客户回填后逐项应用</li>
            ))}
          </ul>
        ) : <div className="sub">已确认的会议里没有待定项</div>}
      </section>
    </section>
  );
}
