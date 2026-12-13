// 六期 A122 项目管理横线（页头“项目管理”进入）：关口预测时间线、周报（无例外自动定稿一键导出，有例外先看，#1240）、问题与风险、变更单候选、催收。
// 人只做两件事：看周报例外、批变更单（在需求页）；其余由平台按节点状态与会议回流现算（docs/项目交付整体框架.md 第二节横线）。
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { Loading } from "./common.jsx";
import { chaseGroups, gantt, timeline } from "../pmLine.js";
import { EmptyState } from "./kit.jsx";
import ClientFileBench from "./ClientFileBench.jsx";

const W = 640, H = 92;
const LEGEND = [["var(--tx3)", "计划"], ["var(--cyan)", "按期"], ["var(--amber)", "顺延"], ["var(--crim)", "落后"], ["var(--ok)", "已完成"]];

function Kpi({ label, value, tone }) {
  return (
    <div className="pnl pad" style={{ gap: 2 }}>
      <span className="cap">{label}</span>
      <span className="kpi-v" style={{ color: tone ? `var(--${tone})` : undefined }}>{value}</span>
    </div>
  );
}

// 关口预测：横向时间线，空心灰点 = 计划，实心点 = 预测（颜色见图例），两点间连线即顺延量；竖虚线 = 今天
export function Forecast({ plan }) {
  const t = timeline(plan, W);
  if (!t.points.length) return <EmptyState title="还没有带日期的里程碑">在启动包或合同要点卡写明周期与里程碑后自动出预测。</EmptyState>;
  return (
    <figure style={{ margin: 0 }} aria-label="关口预测时间线">
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img">
        <line x1={0} x2={W} y1={46} y2={46} stroke="var(--ln2)" />
        {t.ticks.map((k) => (
          <g key={k.x}><line x1={k.x} x2={k.x} y1={42} y2={50} stroke="var(--ln2)" />
            <text x={k.x} y={66} fill="var(--tx3)" fontSize="10" textAnchor="middle">{k.label}</text></g>
        ))}
        {t.today != null && <g><line x1={t.today} x2={t.today} y1={8} y2={74} stroke="var(--tx2)" strokeDasharray="3 3" />
          <text x={t.today} y={86} fill="var(--tx2)" fontSize="10" textAnchor="middle">今天</text></g>}
        {t.points.map((p) => (
          <g key={p.stage}>
            <title>{`${p.stage}：预计 ${p.label}${p.slip ? `，顺延 ${p.slip} 天` : ""}${p.reason ? `（${p.reason}）` : ""}`}</title>
            {p.predicted !== p.planned && <line x1={p.planned} x2={p.predicted} y1={46} y2={46} stroke={`var(--${p.tone})`} strokeWidth="3" />}
            <circle cx={p.planned} cy={46} r={5} fill="var(--s1)" stroke="var(--tx3)" strokeWidth="1.5" />
            <circle cx={p.predicted} cy={46} r={6} fill={`var(--${p.tone})`} />
            <text x={p.predicted} y={30} fill="var(--tx)" fontSize="11" textAnchor="middle">{p.stage}</text>
          </g>
        ))}
      </svg>
      <figcaption className="row sub wrap g12">
        {LEGEND.map(([c, n]) => <span key={n} className="row g4"><i style={{ width: 8, height: 8, borderRadius: "var(--r-1)", background: c, display: "inline-block" }} />{n}</span>)}
        {plan.blackouts?.length > 0 && <span>已避开客户不可用时段 {plan.blackouts.map((b) => `${b.from}～${b.to}`).join("、")}</span>}
      </figcaption>
    </figure>
  );
}

// issue 1333（54-v4 f-plan，负责人 12-12 拍板 C）：W1～Wn 甘特。绿 = 已完成、青 = 进行中、红 = 落后、灰 = 未开始；斜纹 = 客户不可用时段
export function Gantt({ plan }) {
  const g = gantt(plan);
  if (!g.rows.length) return <EmptyState title="还没有带日期的里程碑">在启动包或合同要点卡写明周期与里程碑后自动排出甘特。</EmptyState>;
  const LW = 120, RH = 26, GW = 640, cw = (GW - LW) / g.weeks;
  const lines = [...g.rows.map((r) => ({ ...r, key: r.stage })), ...g.blackouts.map((b, i) => ({ ...b, key: `b${i}`, stage: "客户不可用", hatch: true }))];
  const h = RH * (lines.length + 1);
  return (
    <svg viewBox={`0 0 ${GW} ${h}`} width="100%" role="img" aria-label="甘特图">
      <defs><pattern id="gantt-hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect width="4" height="8" fill="var(--ln2)" /></pattern></defs>
      <text x={0} y={17} fill="var(--tx3)" fontSize="11">节点</text>
      {Array.from({ length: g.weeks }, (_, i) => (
        <text key={i} x={LW + cw * i + cw / 2} y={17} fill={i === g.today ? "var(--tx)" : "var(--tx3)"} fontSize="11" textAnchor="middle">W{i + 1}</text>))}
      {g.today != null && <rect x={LW + cw * g.today} y={RH} width={cw} height={h - RH} fill="var(--s2)" />}
      {lines.map((r, i) => (
        <g key={r.key}>
          <title>{r.hatch ? `客户不可用 ${r.label}` : `${r.stage}：预计 ${r.predicted} 结束${r.slip ? `，顺延 ${r.slip} 天` : ""}`}</title>
          <text x={0} y={RH * (i + 1) + 17} fill="var(--tx2)" fontSize="12">{r.hatch ? `客户不可用 ${r.label}` : r.stage}</text>
          <rect data-stage={r.hatch ? undefined : r.stage} x={LW + cw * r.from + 2} y={RH * (i + 1) + 6} width={cw * r.span - 4} height={RH - 12}
            rx={3} fill={r.hatch ? "url(#gantt-hatch)" : `var(--${r.tone})`} />
        </g>))}
    </svg>
  );
}

function Weekly({ code }) {
  const [draft, setDraft] = useState(null);
  const [text, setText] = useState("");
  const [error, setError] = useState(null);
  useEffect(() => {
    api.pmWeekly(code).then((w) => { setDraft(w); setText(w.text); }).catch(setError);
  }, [code]);
  if (!draft) return <Loading error={error} />;
  return (
    <div className="pad" style={{ padding: 0 }}>
      <textarea aria-label="周报正文" value={text} onChange={(e) => setText(e.target.value)} rows={14}
        style={{ width: "100%", background: "var(--s2)", color: "var(--tx)", border: "1px solid var(--ln2)", borderRadius: "var(--r-1)", padding: 10, font: "inherit", fontSize: "var(--fs-5)" }} />
      <div className="sub">{draft.note}</div>
      <ClientFileBench code={code} kind="weekly" title="周报" base={text} onAdopt={setText}
        onEdit={() => document.querySelector("textarea[aria-label='周报正文']")?.focus()}
        exportLabel={draft.auto_final ? "已自动定稿，直接导出（自动登记）" : `看过例外（${draft.exceptions ?? 0} 项），导出（自动登记）`} onExport={() => api.pmWeeklyExport(code, text)}>
        <button className="u-btn sm" type="button" onClick={() => setText(draft.text)}>恢复平台草稿</button>
      </ClientFileBench>
    </div>
  );
}

function Panel({ title, n, children }) {
  return (
    <section className="pnl pad">
      <div className="row"><span className="cap">{title}</span>{n != null && <span className="sub" style={{ marginLeft: "auto" }}>{n}</span>}</div>
      {children}
    </section>
  );
}

// part：all = 全部（旧横线）；plan = 交付管理 › 计划与人日；change = 交付管理 › 变更（六期 A171）
export default function PmLine({ code, part = "all" }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [dev, setDev] = useState(null);
  const load = useCallback(() => { api.pm(code).then(setD).catch(setError); }, [code]);
  useEffect(load, [load]);
  // issue 1333：人日偏差（issue 1298，超 0.5 天）只在“问题与风险”冒一行，工时不统计、不展示
  useEffect(() => { if (part === "plan") api.mandays(code).then((m) => setDev(m?.deviation?.over ? m.deviation : null), () => setDev(null)); }, [code, part]);
  if (!d) return <Loading error={error} />;
  const { plan, issues, change_orders: co, chase, summary } = d;
  const fin = summary.finish;
  const late = fin.predicted && fin.planned && fin.predicted > fin.planned;
  const showPlan = part !== "change", showChange = part !== "plan";
  const chasePanel = (
    <Panel title="催收" n={chase.contact ? `催收对象：${chase.contact}` : "催收对象待启动会回流"}>
      {chaseGroups(chase.items).map((g) => (
        <div key={g.kind}>
          <div className="row"><b>{g.kind}</b><span className="sub">{g.items.length} 项{g.overdue ? `，逾期 ${g.overdue}` : ""}</span></div>
          <ul className="lst">{g.items.map((x, i) => (
            <li key={i} style={{ color: x.overdue ? "var(--crim)" : undefined }}>
              {x.what}{x.due && <span className="sub"> · {x.due}{x.overdue ? " 已逾期" : " 到期"}</span>}
            </li>))}
          </ul>
        </div>
      ))}
    </Panel>
  );
  const issuePanel = (
    <Panel title="问题与风险" n={issues.items.length}>
      {issues.items.length ? <ul className="lst">{issues.items.map((x, i) => (
        <li key={i}><span className="u-chip" style={{ background: x.kind === "risk" ? "var(--crim-d)" : "var(--amber-d)", color: x.kind === "risk" ? "var(--crim)" : "var(--amber)" }}>
          {x.kind === "risk" ? "风险" : "问题"}</span> {x.text}</li>))}</ul> : <EmptyState title="没有问题与风险">访谈、会议里提出的问题和风险会自动记到这里。</EmptyState>}
    </Panel>
  );
  const changePanel = (
    <Panel title="变更单候选" n={<Link to={`/project/${encodeURIComponent(code)}/change`}>去确认（交付管理 › 变更）</Link>}>
      {co.items.length ? <ul className="lst">{co.items.map((x) => (
        <li key={x.id}><span className="u-chip c-c">{x.status_name}</span> {x.request}
          <span className="sub"> · {x.source}{x.weeks ? ` · +${x.weeks} 周` : ""}</span></li>))}</ul> : <EmptyState title="没有变更单候选">客户提出超出合同范围的要求时，平台会生成候选，在 交付管理 › 变更 确认。</EmptyState>}
      <div className="sub">{co.note}</div>
    </Panel>
  );
  return (
    <div className="desk">
      <div className="kpis">
        {showPlan && <Kpi label="预计结束" value={fin.predicted || "未排期"} tone={late ? "amber" : "cyan"} />}
        {showChange && <Kpi label="问题 / 风险" value={`${summary.issues} / ${summary.risks}`} tone={summary.risks ? "crim" : undefined} />}
        {part === "all" && <Kpi label="变更单候选" value={summary.change_candidates} tone={summary.change_candidates ? "vio" : undefined} />}
        {showPlan && <Kpi label="催收（逾期）" value={`${summary.chase_total}（${summary.chase_overdue}）`} tone={summary.chase_overdue ? "crim" : undefined} />}
      </div>
      {part === "plan" && (
        <>
          <Panel title="计划" n={`第 ${plan.week} 周 · ${plan.phase}阶段 · 来源 ${plan.source}`}><Gantt plan={plan} /></Panel>
          <div className="kpis">
            <section className="pnl pad" aria-label="关口预测"><span className="cap">关口预测</span>
              {plan.milestones.filter((m) => m.predicted).map((m) => (
                <div key={m.stage} className="sub">{m.stage}：预计 {m.predicted}{m.status === "done" ? " 已完成" : ""}
                  {m.slip_days > 0 && <span className={m.status === "late" ? "c-r" : "c-a"}>，顺延 {m.slip_days} 天{m.reason ? `（${m.reason}）` : ""}</span>}</div>))}
            </section>
            <section className="pnl pad" aria-label="问题与风险"><span className="cap">问题与风险</span>
              {dev && <div className="c-a" aria-label="人日偏差">{dev.text}</div>}
              {issues.items.map((x, i) => <div key={i} className="sub">{x.kind === "risk" ? "风险" : "问题"}：{x.text}</div>)}
              {!dev && !issues.items.length && <div className="sub">没有问题与风险</div>}
            </section>
            <section className="pnl pad" aria-label="工时"><span className="cap">工时</span>
              <div className="sub">不统计（Q12）；人日偏差超过 0.5 天才在“问题与风险”提醒</div>
            </section>
          </div>
        </>
      )}
      {part === "all" && (
        <Panel title="主计划与关口预测" n={`第 ${plan.week} 周 · ${plan.phase}阶段 · 来源 ${plan.source}`}>
          <Forecast plan={plan} />
          {plan.milestones.filter((m) => m.reason).map((m) => <div key={m.stage} className="sub">{m.stage}：{m.reason}</div>)}
        </Panel>
      )}
      {part === "all" && (
        <div className="grid-main">
          <Panel title="周报（按节点状态生成，无例外自动定稿）"><Weekly code={code} /></Panel>
          <div className="desk">{chasePanel}{issuePanel}{changePanel}</div>
        </div>
      )}
      {part === "plan" && (
        <div className="grid-main">
          <Panel title="周报（按节点状态生成，无例外自动定稿）"><Weekly code={code} /></Panel>
          <div className="desk">{chasePanel}</div>
        </div>
      )}
      {part === "change" && issuePanel}
    </div>
  );
}
