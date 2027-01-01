// issue 2032（60-v10 deletions）：资料删除页英雄区（两步分人担责步骤图 + 待终确认件数 + 终确认 / 退回）、
// 删除范围条形图（待删计数，按类）、删除记录表。只由已有接口数据算，不写死示意数字；审计员只读不出按钮。
import { useEffect, useState } from "react";
import { api, DELETION_COUNTS } from "../api.js";
import { SvgLabel } from "./charts.jsx";
import { mmdd } from "../fmt.js";

const who = (d) => (d.requested_by === "platform" ? "平台" : d.requested_by);
const ST_COLOR = { done: "var(--ok)", mine: "var(--amber)", wait: "var(--tx3)", bad: "var(--crim)" };

// 一件删除申请的四步：[名称, done|mine|wait|bad, 说明]
export function deletionSteps(d, readOnly) {
  const confirmed = d.status === "confirmed" || d.status === "done";
  const conf = d.status === "cancelled" ? ["bad", "已撤销"]
    : confirmed ? ["done", `${d.confirmed_by} ${mmdd(d.confirmed_at)}`.trim()]
      : readOnly ? ["wait", "待终确认"] : ["mine", "待你确认"];
  return [
    ["项目经理发起", "done", `${who(d)} ${mmdd(d.requested_at)}`.trim()],
    ["业务负责人终确认", ...conf],
    ["生成删除确认书", d.certificate_no ? "done" : "wait", d.certificate_no || "终确认后生成"],
    ["客户签收", "wait", d.certificate_no ? "待客户签收" : ""],
  ];
}

function StepsChart({ steps }) {
  const W = 560, step = W / steps.length;
  return (
    <svg className="ch" data-ch="steps" width={W} height={120} viewBox={`0 0 ${W} 120`} role="img" aria-label="两步分人担责">
      {steps.map(([name, st, note], i) => {
        const cx = step * i + step / 2;
        return (
          <g key={name} data-st={st}>
            {i > 0 && <line x1={cx - step + 18} y1={34} x2={cx - 18} y2={34} stroke="var(--ln)" strokeWidth={2} />}
            <circle cx={cx} cy={34} r={14} fill={st === "wait" ? "none" : ST_COLOR[st]} stroke={ST_COLOR[st]} strokeWidth={2} />
            <SvgLabel x={cx} y={70} fs={12} maxW={step - 10} max={1} textAnchor="middle" fill="var(--tx)">{name}</SvgLabel>
            {note && <SvgLabel x={cx} y={90} fs={11} maxW={step - 10} max={1} textAnchor="middle" fill="var(--tx3)">{note}</SvgLabel>}
          </g>
        );
      })}
    </svg>
  );
}

// issue 2583：没有待删计数时按全部类画 0 条（同演示 hbar），结论写“没有要删除的内容”，版面不随有无申请变
function ScopeChart({ counts }) {
  const has = Object.entries(DELETION_COUNTS).filter(([k]) => counts?.[k] > 0).map(([k, name]) => [k, name, counts[k]]);
  const rows = has.length ? has : Object.entries(DELETION_COUNTS).map(([k, name]) => [k, name, 0]);
  const max = Math.max(1, ...rows.map((r) => r[2])), W = 440, X0 = 120, rowH = 26;
  const total = rows.reduce((s, r) => s + r[2], 0);
  return (
    <>
      <svg className="ch" data-ch="hbar" width={W} height={rows.length * rowH + 8} viewBox={`0 0 ${W} ${rows.length * rowH + 8}`} role="img" aria-label="删除范围计数">
        {rows.map(([k, name, n], i) => {
          const y = 4 + i * rowH, w = Math.max(2, ((W - X0 - 50) * n) / max);
          return (
            <g key={k} data-k={k}>
              <SvgLabel x={0} y={y + 14} fs={12} maxW={X0 - 8} max={1} fill="var(--tx2)">{name}</SvgLabel>
              <rect x={X0} y={y + 3} width={w} height={14} rx={3} fill="var(--cyan)" />
              <text x={X0 + w + 6} y={y + 14} fontSize="11" fill="var(--tx2)">{n}</text>
            </g>
          );
        })}
      </svg>
      <div className="chartnote"><b>结论：</b>{has.length ? `${rows.length} 类共 ${total} 项在删除范围内，终确认后不可恢复；保留项以删除记录为准。` : "没有要删除的内容；发起删除后按以上各类计数。"}</div>
    </>
  );
}

function confCell(d) {
  if (d.status === "pending") return <span className="u-chip c-a">待确认</span>;
  if (d.status === "cancelled") return <span className="u-chip c-n">已撤销</span>;
  return `${d.confirmed_by} ${mmdd(d.confirmed_at)}`.trim();
}

// rows：当前筛选下的删除申请；onOpen(id, back)：展开该申请（back = 退回，聚焦撤销理由）
// issue 2583（v10.2 版面门禁）：没有申请时也出英雄区步骤图与 删除范围 | 删除记录 两栏，只是全部“待”、计数为 0
export default function DeletionHero({ rows, readOnly, onOpen }) {
  const focus = rows.find((d) => d.status === "pending") || rows[0];
  const [counts, setCounts] = useState(null);
  const id = focus?.id, pending = focus?.status === "pending";
  useEffect(() => {
    let live = true;
    setCounts(null);
    if (!id) return undefined;
    if (!pending) { setCounts(focus.counts || {}); return undefined; }
    api.deletion(id).then((x) => { if (live) setCounts(x.pending_counts || {}); }).catch(() => { if (live) setCounts({}); });
    return () => { live = false; };
  }, [id, pending]); // eslint-disable-line react-hooks/exhaustive-deps
  const n = rows.filter((d) => d.status === "pending").length;
  const steps = focus ? deletionSteps(focus, readOnly) : [["项目经理发起", "wait", ""], ["业务负责人终确认", "wait", ""], ["生成删除确认书", "wait", ""], ["客户签收", "wait", ""]];
  return (
    <>
      <section className="pnl hero" aria-label="删除进度">
        <StepsChart steps={steps} />
        <div>
          <div className="cap">{focus ? `${focus.project_code} · 删除申请` : "没有删除申请"}</div>
          <div className="kpi-v">{n}</div>
          <div className="sub">件待终确认 · 发起人不能自己确认，终确认后生成删除确认书交客户签收</div>
          {!readOnly && pending && (
            <div className="row mt8">
              <button type="button" className="u-btn pri" onClick={() => onOpen(focus.id, false)}>终确认删除…</button>
              <button type="button" className="u-btn" disabled={focus.kind === "expiry"}
                title={focus.kind === "expiry" ? "保留期到期由平台发起，不能退回" : "退回项目经理：在申请里记一句理由并撤销"}
                onClick={() => onOpen(focus.id, true)}>退回</button>
            </div>
          )}
        </div>
      </section>
      <div className="g2c">
        <section className="pnl pad" aria-label="删除范围">
          <div className="sb"><h3 className="h2 fs3">删除范围</h3><span className="sub">{focus ? `${focus.project_code} · 计数` : "计数"}</span></div>
          {counts || !focus ? <ScopeChart counts={counts || {}} /> : <div className="sub">正在取计数</div>}
        </section>
        <section className="pnl pad" aria-label="删除记录">
          <h3 className="h2 fs3">删除记录</h3>
          <div className="tbl-wrap">
            <table className="u-tbl">
              <thead><tr><th>确认书</th><th>项目</th><th>发起</th><th>终确认</th><th>客户签收</th></tr></thead>
              <tbody>
                {rows.map((d) => (
                  <tr key={d.id}>
                    <td className="mono">{d.certificate_no || "—"}</td>
                    <td className="mono">{d.project_code}</td>
                    <td>{`${who(d)} ${mmdd(d.requested_at)}`.trim()}</td>
                    <td>{confCell(d)}</td>
                    <td>{d.certificate_no ? <span className="u-chip c-a">待客户签收</span> : "—"}</td>
                  </tr>
                ))}
                {!rows.length && <tr><td colSpan={5} className="sub">没有删除记录</td></tr>}
              </tbody>
            </table>
          </div>
          <div className="sub mt6">审计只记确认书编号、计数与哈希，不记客户原文。</div>
        </section>
      </div>
    </>
  );
}
