import { useEffect, useState } from "react";
import { api } from "../api.js";
import { axis, mmdd, teamRows, workText } from "../closeoutTeam.js";
import { bjDay } from "../localDate.js";
import { LoadFail, Loading } from "./common.jsx";

// issue 1531（A231，v10 p59-team）：成员时间线（加入、离开、换角色、转交自动记录，读成员事件这一个源）与每人作业汇总。
// 离开的人只标离开不删；客户接口人离任在下面“客户关键人”里标。
const FILTERS = [["all", "全部"], ["active", "在项目中"], ["left", "已离开"]];
const W = 980;
const X0 = 90;

// issue 2035（60-v10 p59-team “事件记录”）：同一份成员事件按时间倒序列出，最近 12 条
const EV = { join: "加入", leave: "离开", role: "换角色", handover: "转交" };
const EV_TONE = { join: "var(--cyan)", leave: "var(--tx3)", role: "var(--tx2)", handover: "var(--amber)" };
function Events({ people }) {
  const evs = (people || []).flatMap((p) => (p.events || []).map((e) => ({ ...e, who: p.display_name || p.username })))
    .sort((a, b) => String(b.at).localeCompare(String(a.at))).slice(0, 12);
  return (
    <section aria-label="事件记录" className="mt8">
      <h3 className="h3">事件记录</h3>
      {evs.length ? (
        <ul className="lst">{evs.map((e, i) => (
          <li key={`${e.at}-${e.who}-${i}`} className="row g8">
            <span className="mono sub">{mmdd(bjDay(e.at))}</span>
            <svg width="8" height="8" aria-hidden="true"><circle cx="4" cy="4" r="4" fill={EV_TONE[e.kind] || "var(--tx3)"} /></svg>
            <span>{e.who} {EV[e.kind] || e.kind}{e.kind === "handover" && e.to_user ? ` → ${e.to_user}` : ""}{e.kind === "role" && e.to_role ? ` · ${e.to_role}` : ""}</span>
          </li>))}</ul>
      ) : <div className="sub">还没有成员事件。</div>}
    </section>
  );
}

export default function TeamTimeline({ code }) {
  const [data, setData] = useState(null);
  const [fail, setFail] = useState(false);
  const [filter, setFilter] = useState("all");
  const load = () => api.team(code).then((x) => { setData(x); setFail(false); }).catch(() => setFail(true));
  useEffect(() => { load(); }, [code]);   // eslint-disable-line react-hooks/exhaustive-deps

  if (!data) return fail ? <LoadFail what="成员时间线" onRetry={load} /> : <Loading inline what="成员时间线" />;
  const rows = teamRows(data.people, filter);
  const today = data.today;
  const x = axis([...rows.flatMap((r) => [r.start, r.end, ...r.marks.map((m) => m.at)]), today], X0, W - 20);
  const H = 30 + rows.length * 28;
  return (
    <section className="pnl pad g6" aria-label="成员时间线">
      <div className="sb">
        <h2 className="h2">成员时间线</h2>
        <span className="sub">加入、离开、换角色、转交自动记录</span>
      </div>
      <div className="u-seg" role="group" aria-label="成员筛选">
        {FILTERS.map(([k, n]) => (
          <button key={k} type="button" className={filter === k ? "on" : ""} onClick={() => setFilter(k)}>{n}</button>
        ))}
      </div>
      {rows.length > 0 && (
        <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="成员在项目中的时段">
          <line x1={x(today)} y1={8} x2={x(today)} y2={H - 4} stroke="var(--tx3)" strokeDasharray="2 3" />
          <text x={x(today) + 3} y={H - 2} fill="var(--tx3)" fontSize="10">今天 {mmdd(today)}</text>
          {rows.map((r, i) => {
            const y = 14 + i * 28;
            const x1 = x(r.start);
            const x2 = x(r.end || today);
            return (
              <g key={r.username} data-member={r.username}>
                <text x={0} y={y + 12} fill="var(--tx2)" fontSize="12">{r.name}</text>
                <rect x={x1} y={y} width={Math.max(4, x2 - x1)} height={16} rx={4} fill={r.active ? "var(--cyan)" : "var(--s3)"} />
                {r.marks.map((m) => (
                  <g key={m.at + m.kind + m.label}>
                    <circle cx={x(m.at)} cy={y + 8} r={6} fill={m.kind === "handover" ? "var(--amber)" : "var(--tx2)"} stroke="var(--s1)" strokeWidth={2} />
                    <text x={x(m.at) + 9} y={y + 12} fill="var(--tx2)" fontSize="10">{m.label}</text>
                  </g>
                ))}
              </g>
            );
          })}
        </svg>
      )}
      <div className="tbl-wrap">
        <table className="tbl" aria-label="每人作业汇总">
          <thead><tr><th>成员</th><th>角色</th><th>在项目</th><th>作业汇总</th></tr></thead>
          <tbody>
            {data.people.filter((p) => rows.some((r) => r.username === p.username)).map((p) => (
              <tr key={p.username}>
                <td>{p.display_name}</td>
                <td>{p.active ? p.project_role : <span className="u-chip c-n">已离开</span>}</td>
                <td className="mono">{mmdd(teamRows([p])[0].start)} 起{p.active ? "" : ` · ${mmdd(teamRows([p])[0].end)} 离开`}</td>
                <td>{workText(p.counts)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length === 0 && <div className="sub">没有符合筛选的成员。</div>}
      <Events people={data.people} />
      <div className="sub">离开的人只标离开不删，作业记录照留；签署人换人时未签文件由新签署人重新确认。</div>
    </section>
  );
}
