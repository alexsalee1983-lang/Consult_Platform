// 六期 A217（issue 1504，60-v7 驾驶舱 › 进度泳道 › 调整计划）：计划层延期唯一入口。
// 进度泳道：各段当前计划实条 + 基线虚影（基线不动，改的是当前计划）；“可能延期”预警卡直达向导。
// 四步向导：① 选原因和起点 → ② 程序算两个方案（整体顺延 / 压缩后续）→ ③ 看影响 → ④ 确认。
// 没超合同只改当前计划；超合同自动登记变更并出客户确认文本。已改期会议出新版通知文本，平台只出文本、不发送。
// 深链：?adjust=1&from=YYYY-MM-DD&reason=client&days=N（日程页拖出段窗口、会议改期、回收顺延时带起点跳来）。
import { useCallback, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { api } from "../api.js";
import { LoadFail } from "./common.jsx";

export const STEPS = ["选原因与起点", "两个方案", "看影响", "确认"];
const W = 600, ROW = 22, LEFT = 96;

const day = (s) => Date.parse(`${s}T00:00:00Z`) / 86400000;
const md = (s) => (s ? s.slice(5) : "—");

// 两日期之间的工作日数（周一至周五，不含起点含终点）；日程页改期跳调整计划时带上顺延天数
export function workdaysBetween(a, b) {
  let n = 0;
  for (let t = day(a) + 1; t <= day(b); t += 1) { const w = new Date(t * 86400000).getUTCDay(); if (w > 0 && w < 6) n += 1; }
  return n;
}

// 深链到驾驶舱 › 进度泳道 › 调整计划（A187 约定：状态进地址）
export const adjustHref = (code, from, days, reason = "client") =>
  `/project/${encodeURIComponent(code)}?adjust=1&reason=${reason}&from=${from}${days > 0 ? `&days=${Math.min(days, 60)}` : ""}`;

// 泳道坐标：基线与当前计划合并取时间范围
export function laneScale(base, cur) {
  const all = [...base, ...cur];
  const lo = Math.min(...all.map((s) => day(s.start)));
  const hi = Math.max(...all.map((s) => day(s.end))) + 1;
  const k = (W - LEFT - 8) / Math.max(hi - lo, 1);
  return (s) => LEFT + (day(s) - lo) * k;
}

// issue 2002（60-v10 drawSwim）：段状态着色（待客户空心框）；mine/client 段默认展开、其余收起；点段标签 ▾/▸ 切换，只存组件状态不记忆。
export const LANE_STATE = { done: "已完成", mine: "待你处理", draft: "起草中", client: "待客户", wait: "等前置" };
export const autoOpen = (st) => st === "mine" || st === "client";
// 泳道行：段行后跟展开的子工序行；open 是用户点过的覆盖（段 key → 是否展开）
export function laneRows(d, open = {}) {
  const rows = [];
  d.baseline.forEach((b) => {
    const c = d.current.find((s) => s.key === b.key) || b;
    const subs = c.subs || b.subs || [];
    const st = c.state || b.state || "";
    const on = subs.length > 0 && (b.key in open ? open[b.key] : autoOpen(st));
    rows.push({ seg: b, c, st, subs, on });
    if (on) subs.forEach((x, i) => rows.push({ sub: x, parent: c, i, key: `${b.key}:${i}` }));
  });
  return rows;
}
const SUB = 18;

function Lanes({ d }) {
  const [open, setOpen] = useState({});
  const nav = useNavigate();
  if (!d.baseline.length) return <div className="sub">主计划还没有带日期的里程碑，先在交付设置里排好计划</div>;
  const x = laneScale(d.baseline, d.current);
  const unit = x("1970-01-02") - x("1970-01-01");             // 一天的宽度：段尾画到当天结束
  const rows = laneRows(d, open);
  let y = 4;
  const ys = rows.map((r) => { const v = y; y += r.seg ? ROW : SUB; return v; });
  const h = y + 18;
  const tx = x(d.today);
  const wd = (a, b) => Math.max(x(b) + unit - x(a), 2);
  const flip = (k, cur) => setOpen((o) => ({ ...o, [k]: !cur }));
  return (
    <svg className="lanes" viewBox={`0 0 ${W} ${h}`} role="img" aria-label="进度泳道">
      {rows.map((r, k) => {
        const yy = ys[k];
        if (r.sub) {
          const s = r.sub, a = s.start || r.parent.start, e = s.end || r.parent.end;
          const go = () => s.to && nav(s.to);
          return (
            <a key={r.key} href={s.to || undefined} data-sub={r.key} data-st={s.state} aria-label={`${s.name}${LANE_STATE[s.state] ? ` · ${LANE_STATE[s.state]}` : ""}`}
              data-to={s.to} className="ptr" onClick={(ev) => { ev.preventDefault(); go(); }}>{/* issue 2033（v10 drawSwim）：子工序是真链接，点段进节点 */}
              <text className="lane-tx lane-subtx" x="16" y={yy + 12}>{s.name}</text>
              <rect className={`lane-cur lane-sub ls-${s.state}`} x={x(a)} y={yy + 4} width={wd(a, e)} height="9" rx="2" />
            </a>
          );
        }
        const { seg: b, c, st, subs, on } = r;
        return (
          <g key={b.key} data-seg={b.key} data-st={st || undefined} data-open={subs.length ? String(on) : undefined}>
            {subs.length > 0
              ? <text className="lane-tx ptr" x="4" y={yy + 14} role="button" tabIndex={0} aria-expanded={on} aria-label={`${b.name}（${on ? "收起" : "展开"}子工序）`}
                onClick={() => flip(b.key, on)} onKeyDown={(ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); flip(b.key, on); } }}>{on ? "▾ " : "▸ "}{b.name}</text>
              : <text className="lane-tx" x="4" y={yy + 14}>{b.name}</text>}
            <rect className={`lane-cur${st ? ` ls-${st}` : ""}`} data-cur x={x(c.start)} y={yy + 4} width={wd(c.start, c.end)} height="12" rx="2">
              {LANE_STATE[st] && <title>{LANE_STATE[st]}</title>}
            </rect>
            <rect className="lane-base" data-base x={x(b.start)} y={yy + 2} width={wd(b.start, b.end)} height="16" rx="2" />
          </g>
        );
      })}
      {tx >= LEFT && tx <= W && (
        <g data-today>
          <line className="lane-today" x1={tx} x2={tx} y1="0" y2={h - 14} />
          <text className="lane-tx lane-todaytx" x={tx} y={h - 3} textAnchor="middle">今天 {md(d.today)}</text>
        </g>
      )}
    </svg>
  );
}

function Steps({ at }) {
  return (
    <ol className="row g6 wrap" aria-label="步骤">
      {STEPS.map((s, i) => (
        <li key={s} className={`u-chip ${i < at ? "c-g" : i === at ? "c-a" : "c-n"}`} aria-current={i === at ? "step" : undefined}>{i + 1} {s}</li>
      ))}
    </ol>
  );
}

function Impact({ p, kept }) {
  const im = p.impact;
  return (
    <ul className="lst g4" aria-label="影响预览">
      <li>会议 <b className="mono">{im.meetings}</b> 场改期 · 材料截止 <b className="mono">{im.materials}</b> 项 · 台账截止 <b className="mono">{im.ledger}</b> 项 · 任务 <b className="mono">{im.tasks}</b> 项随动</li>
      <li>验收节点：{im.acceptance_moved ? <span className="tx-a">移动</span> : "不动"} · 付款节点：{im.payment_moved ? <span className="tx-a">移动</span> : "不动"}</li>
      <li>预计完成 {im.end} · {im.over_contract ? <span className="tx-r">超合同工期 {im.contract_slip_workdays} 个工作日</span> : "不超合同工期"}</li>
      {im.preread_short > 0 && <li className="tx-a">{im.preread_short} 场会预读期低于规则（会前 5 个工作日）</li>}
      {p.items.filter((r) => r.moved && r.kind === "meeting").map((r) => (
        <li key={r.key} className="sub">{r.name}：{md(r.old)} → {md(r.new)}{r.material_cutoff ? ` · 材料截止 ${md(r.material_cutoff)}` : ""}</li>
      ))}
      {kept.length > 0 && <li className="sub">已逾期的 {kept.length} 项台账不顺延，保留逾期记录</li>}
    </ul>
  );
}

export function Wizard({ code, d, init, onClose, onDone }) {
  const [at, setAt] = useState(0);
  const [f, setF] = useState({ reason: init.reason || "client", origin: init.origin || d.today, days: init.days || 5 });
  const [pv, setPv] = useState(null);
  const [choice, setChoice] = useState("");
  const [res, setRes] = useState(null);
  const [err, setErr] = useState("");
  const run = (fn, ok) => { setErr(""); fn().then(ok, (e) => setErr(e?.message || "没有完成")); };
  const calc = () => run(() => api.planAdjustPreview(code, f), (b) => { setPv(b); setChoice(b.recommend); setAt(1); });
  const confirm = () => run(() => api.planAdjustConfirm(code, { ...f, choice }), (b) => { setRes(b); onDone?.(); });
  const plan = pv?.plans?.[choice];
  return (
    <div className="pnl pad mt8" role="dialog" aria-label="调整计划 · 四步">
      <div className="row g8"><b>调整计划 · 四步</b><span className="f1" /><button className="u-btn sm ghost" onClick={onClose}>关闭</button></div>
      <Steps at={res ? 4 : at} />
      {err && <div className="err">{err}</div>}
      {at === 0 && (
        <div className="row g8 wrap mt8">
          <label className="sub">原因
            <select className="in" aria-label="原因" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })}>
              {Object.entries(d.reasons).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select></label>
          <label className="sub">起点<input className="in" type="date" aria-label="起点" value={f.origin} onChange={(e) => setF({ ...f, origin: e.target.value })} /></label>
          <label className="sub">顺延工作日<input className="in" type="number" min="1" max="60" aria-label="顺延工作日" value={f.days} onChange={(e) => setF({ ...f, days: Number(e.target.value) })} /></label>
          <span className="f1" />
          <button className="u-btn pri sm" onClick={calc} disabled={!f.origin || !(f.days >= 1)}>下一步：程序算两个方案</button>
        </div>
      )}
      {at === 1 && pv && (
        <>
          <div className="tbl-wrap">
            <table className="tbl" aria-label="两个方案">
              <thead><tr><th>方案</th><th>预计完成</th><th>合同工期 {md(pv.contract_end)}</th><th>压不下的工作日</th><th /></tr></thead>
              <tbody>{["postpone", "compress"].map((k) => { const p = pv.plans[k]; return (
                <tr key={k} data-plan={k}>
                  <td><label><input type="radio" name="choice" aria-label={p.label} checked={choice === k} onChange={() => setChoice(k)} /> {p.label}</label>
                    {pv.recommend === k && <span className="u-chip c-c">建议</span>}</td>
                  <td className="mono">{p.end}</td>
                  <td>{p.over_contract ? <span className="tx-r">超 {p.contract_slip_workdays} 个工作日</span> : "不超"}</td>
                  <td className="mono">{p.remaining_slip_workdays}</td>
                  <td className="sub">会议 {p.impact.meetings} · 台账 {p.impact.ledger} · 任务 {p.impact.tasks}</td>
                </tr>); })}</tbody>
            </table>
          </div>
          <div className="row g6 mt8"><button className="u-btn sm" onClick={() => setAt(0)}>上一步</button><span className="f1" />
            <button className="u-btn pri sm" onClick={() => setAt(2)}>下一步：看影响</button></div>
        </>
      )}
      {at === 2 && plan && (
        <>
          <div className="mt8"><b>{plan.label}</b> · {pv.reason_label} · 起点 {md(pv.origin)} · 顺延 {pv.days} 个工作日</div>
          <Impact p={plan} kept={pv.overdue_kept} />
          <div className="row g6 mt8"><button className="u-btn sm" onClick={() => setAt(1)}>上一步</button><span className="f1" />
            <button className="u-btn pri sm" onClick={() => setAt(3)}>下一步：确认</button></div>
        </>
      )}
      {at === 3 && plan && !res && (
        <>
          <div className="mt8" aria-label="确认说明">{plan.over_contract
            ? "超出合同工期：确认后改当前计划，并自动登记一条变更（工期影响）、出客户确认文本；客户确认后在变更登记册升基线版本。"
            : "没超合同工期：只改当前计划，基线不动，泳道显示基线虚影。"}</div>
          <div className="sub">材料截止 = 会议日 − 规则天数，自动随动；已外发的日程与通知出新版通知文本（只出文本，不发送）。</div>
          <div className="row g6 mt8"><button className="u-btn sm" onClick={() => setAt(2)}>上一步</button><span className="f1" />
            {d.can_edit ? <button className="u-btn pri sm" onClick={confirm}>确认采用：{plan.label}</button>
              : <span className="sub">只有本项目项目经理能确认</span>}</div>
        </>
      )}
      {res && (
        <div className="mt8" aria-label="结果">
          <div>{res.repeat ? "这次调整已确认过，没有重复记录" : `已更新为计划 v${res.version.version}`}
            {res.version.change_order && <>；已登记变更 {res.version.change_order.reg_code}</>}</div>
          {res.client_text && <label className="sub">客户确认文本<textarea className="in" readOnly rows="3" aria-label="客户确认文本" value={res.client_text} /></label>}
          {res.notices?.length > 0 && (
            <details open><summary>新版通知文本 {res.notices.length} 条（由人发出）</summary>
              <ul className="lst g4">{res.notices.map((t) => <li key={t} className="sub">{t}</li>)}</ul></details>
          )}
        </div>
      )}
    </div>
  );
}

export default function PlanAdjust({ code }) {
  const [d, setD] = useState(null);
  const [fail, setFail] = useState(false);
  const [sp, setSp] = useSearchParams();
  const load = useCallback(() => { setFail(false); api.planAdjust(code).then(setD, () => setFail(true)); }, [code]);
  useEffect(load, [load]);
  const open = sp.get("adjust") === "1";
  const init = { origin: sp.get("from") || "", reason: sp.get("reason") || "", days: Number(sp.get("days")) || 0 };
  const go = (q) => { const n = new URLSearchParams(sp); Object.entries({ adjust: "1", ...q }).forEach(([k, v]) => n.set(k, v)); setSp(n); };
  const close = () => { const n = new URLSearchParams(sp); ["adjust", "from", "reason", "days"].forEach((k) => n.delete(k)); setSp(n, { replace: true }); };
  const w = d?.warning;
  return (
    <section className="pnl pad mt8" aria-label="进度泳道">
      <div className="row g8"><h3 className="h2">进度泳道</h3>
        {d && <span className="sub">计划 v{d.version} · 实条为当前计划，虚框为基线 · 有要你做的段自动展开，其余收起；收起不记忆</span>}
        <span className="f1" />
        {d && <button className="u-btn sm" disabled={!d.baseline.length} title={d.baseline.length ? undefined : "主计划还没有带日期的里程碑"} onClick={() => go({})}>调整计划</button>}
      </div>
      {fail && <LoadFail what="进度泳道" onRetry={load} />}
      {w && (
        <div className="pnl pad mt6 row g8" aria-label="可能延期">
          <span className="u-chip c-a">可能延期</span><span className="f1">{w.text}</span>
          <button className="u-btn sm" data-deeplink={`adjust=1&reason=${w.reason}&from=${w.origin}`} onClick={() => go({ reason: w.reason, from: w.origin })}>调整计划</button>
        </div>
      )}
      {d && <div className="mt6"><Lanes d={d} /></div>}
      {d?.chartnote && <div className="chartnote" aria-label="泳道结论"><b>结论：</b>{d.chartnote}</div>}
      {d && open && d.baseline.length > 0 && <Wizard key={sp.toString()} code={code} d={d} init={init} onClose={close} onDone={load} />}
    </section>
  );
}
