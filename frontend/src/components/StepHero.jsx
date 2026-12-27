// issue 2008（60-v10 p59-* 逐屏对照）：工序页顶部英雄区（hero）——确认事项环 / 异议处理环（会议页）、取舍表决条（方案评审会）、
// 材料就绪条（启动材料）、交付件清单环（结项材料）、流水线步骤条（导入、严格保护摘要卡）。只由已有接口数据算，不写死示意数字。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Legend, Ring, SvgLabel } from "./charts.jsx";
import { delivName } from "../delivNames.js";

const nz = (parts) => parts.filter((p) => p.value > 0);
const part = (label, value, color) => ({ label, value, color });

// 会议结果环：kickoff = 启动会确认事项环（确认 / 改为 / 待定 → 离线确认表 / 记为变更）；mid = 中期汇报会异议处理环（K 类发现）
export function meetingParts(kind, items = []) {
  const n = (f) => items.filter(f).length;
  if (kind === "mid") {
    const k = items.filter((i) => i.category === "K");
    const m = (r) => k.filter((i) => i.result === r).length;
    return [part("接受", m("accept"), "var(--ok)"), part("改措辞", m("reword"), "var(--cyan)"),
      part("补证（进回收台账）", m("evidence"), "var(--tx2)"), part("待处理", k.filter((i) => !i.result).length, "var(--amber)")];
  }
  return [part("确认", n((i) => i.result === "confirm" && !i.as_change), "var(--ok)"), part("改为", n((i) => i.result === "change" && !i.as_change), "var(--cyan)"),
    part("待定 → 离线确认表", n((i) => i.result === "pending" && !i.as_change), "var(--amber)"), part("记为变更", n((i) => i.as_change), "var(--crim)"),
    part("未点", n((i) => !i.result && !i.as_change), "var(--s3)")];
}

const RING_CAP = { kickoff: "确认事项环", mid: "异议处理环 · 会上记的异议" };
const RING_NOTE = {
  kickoff: "会上定的写进项目全景，记为变更的进变更登记册；待定项会后进离线确认表。",
  mid: "处理完才能请客户确认；补证进回收台账，改措辞回写报告并标需更新。",
};

export function MeetingRing({ kind, items }) {
  if (!RING_CAP[kind]) return null;
  const parts = meetingParts(kind, items);
  const total = parts.reduce((s, p) => s + p.value, 0);
  if (!total) return null;
  return (
    <div className="pnl hero mb8" aria-label={RING_CAP[kind]}>
      <Ring parts={nz(parts)} center={total} label={`${RING_CAP[kind]} · ${total} 项`} />
      <div><div className="cap">{RING_CAP[kind]} · {total} 项</div><Legend parts={parts} /><div className="sub mt6">{RING_NOTE[kind]}</div></div>
    </div>
  );
}

// 方案评审会：取舍表决条。每道取舍题一行，选项横排；客户选定绿、未选灰、整题待定琥珀
export function VoteBars({ code }) {
  const [qs, setQs] = useState(null);
  useEffect(() => {
    let live = true;
    Promise.resolve().then(() => api.tradeoffs(code)).then((r) => { if (live) setQs(r?.questions || []); }).catch(() => { if (live) setQs([]); });
    return () => { live = false; };
  }, [code]);
  if (!qs?.length) return null;
  const rowH = 52, W = 560, X0 = 150;
  return (
    <div className="pnl hero mb8" aria-label="取舍表决条">
      <svg width={W} height={qs.length * rowH + 8} viewBox={`0 0 ${W} ${qs.length * rowH + 8}`} role="img" aria-label="取舍表决条">
        {qs.map((q, i) => {
          const y = 8 + i * rowH, opts = q.options || [], w = (W - X0) / (opts.length || 1);
          const pend = !q.choice;
          return (
            <g key={q.id}>
              <SvgLabel x={0} y={y + 16} fs={12} maxW={X0 - 10} max={2} fill="var(--tx2)">{q.title}</SvgLabel>
              {opts.map((o, j) => {
                const on = q.choice === o.key;
                return (
                  <g key={o.key || j}>
                    <rect x={X0 + j * w} y={y} width={w - 6} height={26} rx={6} fill={on ? "var(--ok)" : pend ? "var(--amber-d)" : "var(--s3)"} stroke={pend ? "var(--amber)" : "none"} />
                    <SvgLabel x={X0 + j * w + (w - 6) / 2} y={y + 17} fs={11} maxW={w - 12} max={1} textAnchor="middle" fill={on ? "var(--obs)" : pend ? "var(--amber)" : "var(--tx3)"}>{`${o.key || ""} ${o.text || ""}`.trim()}</SvgLabel>
                  </g>
                );
              })}
              <text x={X0} y={y + 42} fontSize="10" fill={pend ? "var(--amber)" : "var(--tx3)"}>{pend ? "待定 → 进离线确认表" : "客户选定，回流写进项目全景"}</text>
            </g>
          );
        })}
      </svg>
      <div>
        <div className="cap">取舍表决条 · {qs.length} 道</div>
        <div className="sub mt6">已选定 {qs.filter((q) => q.choice).length} · 待定 {qs.filter((q) => !q.choice).length}。方案评审会上取舍逐项表决，记录台一项一张卡；各部门对制度的批注导入后拆成单条意见，归入同一张意见处理表。</div>
      </div>
    </div>
  );
}

// 流水线步骤条：steps = [[名称, done|mine|wait|bad, 说明]]
const STEP_CLS = { done: "c-g", mine: "c-a", wait: "c-n", bad: "c-r" };
export function Steps({ steps, label }) {
  return (
    <div className="row g8 wrap" role="list" aria-label={label}>
      {steps.map(([name, st, note], i) => (
        <span key={name} role="listitem" className="row g6" data-st={st}>
          {i > 0 && <span className="sub" aria-hidden="true">→</span>}
          <span className={`u-chip ${STEP_CLS[st] || "c-n"}`}>{name}</span>
          {note && <span className="sub">{note}</span>}
        </span>
      ))}
    </div>
  );
}

// 启动材料：材料就绪条（按依赖顺序；启动会 PPT 汇总前面几份）
export function readyRows(d, tabs) {
  const signed = !!d?.export?.ready;
  const doubts = d?.rail?.doubts?.length || 0;
  const have = new Set((d?.items || []).map((x) => x.key));
  return tabs.map((t) => {
    if (signed) return [t.name, "done", "已定稿"];
    if (t.key === "confirm") return [t.name, doubts ? "mine" : "wait", doubts ? `存疑 ${doubts} 项待你补` : "待内部评审"];
    if (t.key === "qa") return [t.name, "wait", "Agent 起草 · 待内部评审"];
    return [t.name, have.has(t.key) ? "wait" : "bad", have.has(t.key) ? "已生成 · 待内部评审" : "等前置"];
  });
}

export function ReadyBar({ d, tabs }) {
  const rows = readyRows(d, tabs);
  const done = rows.filter((r) => r[1] === "done").length;
  return (
    <div className="pnl pad mb8" aria-label="材料就绪条">
      <div className="sb"><span className="cap">材料就绪条 · {done}/{rows.length} 已定稿</span></div>
      <Steps steps={rows} label="材料就绪顺序" />
      <div className="sub mt6">材料按依赖顺序排，启动会 PPT 汇总前面几份；内部评审签字后全部定稿，确认单、授权书签回即满足关口 ①。</div>
    </div>
  );
}

// 结项材料：交付件清单环（已签署 / 待审核 / 起草中 / 未开始）+ 验收单模板
const DELIV_ST = [["signed", "已签署", "var(--ok)"], ["review", "待审核", "var(--amber)"], ["drafting", "起草中", "var(--cyan)"], ["not_started", "未开始", "var(--s3)"]];
export function delivParts(list = []) {
  const live = list.filter((d) => !d.dropped);
  return DELIV_ST.map(([k, label, color]) => part(label, live.filter((d) => (k === "not_started" ? !DELIV_ST.slice(0, 3).some(([s]) => s === d.status) : d.status === k)).length, color));
}

export function DelivRing({ code }) {
  const [p, setP] = useState(null);
  useEffect(() => {
    let live = true;
    Promise.resolve().then(() => api.project(code)).then((r) => { if (live) setP(r); }).catch(() => { if (live) setP(null); });
    return () => { live = false; };
  }, [code]);
  const list = (p?.deliverables || []).filter((d) => !d.dropped);
  if (!list.length) return null;
  const parts = delivParts(list);
  const open = list.filter((d) => d.status !== "signed");
  return (
    <div className="pnl hero mb8" aria-label="交付件清单环">
      <Ring parts={nz(parts)} center={list.length} label={`交付件清单环 · ${list.length} 份`} />
      <div>
        <div className="cap">交付件清单环 · {list.length} 份</div>
        <Legend parts={parts} />
        <div className="kpis mt8">
          <div className="u-kpi"><span className="cap">交付件</span><div className="n">{list.length}</div><div className="d">本项目合同约定</div></div>
          <div className="u-kpi"><span className="cap">已签署</span><div className="n">{parts[0].value}</div><div className="d">内部签署完成</div></div>
          <div className="u-kpi"><span className="cap">未完成</span><div className="n">{open.length}</div><div className="d">{open.slice(0, 2).map((d) => delivName(d.code, d.title)).join("、") || "—"}</div></div>
          <div className="u-kpi"><span className="cap">验收单</span><div className="n">模板</div><div className="d">公司模板库 · 生效版</div></div>
        </div>
      </div>
    </div>
  );
}
