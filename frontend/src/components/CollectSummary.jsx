// 六期 工序 v2 E4（issue 1505）：现场调研 › 回收与汇总（总成 5.15.2～5.15.4；演示 v10 p59-onsite 回收页签）。
// hero = 四类回收进度环 + 累积到货曲线（左）+ 投放区（右，调用方传入，复用统一导入面板）；下方页签满宽：台账 / 问卷汇总 / 访谈汇总 / 观察汇总 / 追问清单；
// 底部“回收完成”关口逐条列满足与否和差什么。数据只取 GET /collect/summary、/collect/digests（唯一数据源，2.12）；
// 三类汇总程序拼装、审阅分级“免”、只读，异常（矛盾、未答）才标出来。图形用 SVG 属性，颜色只用 theme.css 令牌。
// #1647：顶部累积到货曲线 = 资料台账的 计划 / 实际 / 逾期（summary.arrival，按部门筛只换数据）；台账 只看逾期 / 待我确认 / 全部、
// 按来源 / 按部门 分组（数据取 GET /materials，与资料环同一口径）；关口每条未满足给“去处理 →”（去处 = 后端 go）。
import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api.js";
import { bjDayAfter, fmtTime } from "../localDate.js";
import { useVirtual } from "../speed.js";
import { LoadFail, Loading } from "./common.jsx";
import { askConfirm } from "./ConfirmDialog.jsx";
import ImportPanel from "./ImportPanel.jsx";
import { Drawer, EmptyState, RelLink, StatusChip } from "./kit.jsx";
import { CHART_H } from "./charts.jsx";

const px = (n) => `${n}px`;   // 虚拟化占位行高（只经自定义属性传，issue 1406 口径）

export const COLLECT_SUBS = [["ledger", "台账"], ["survey", "问卷汇总"], ["interview", "访谈汇总"], ["observe", "观察汇总"], ["asks", "追问清单"]];
const MAX_SCORE = 5;   // 问卷自评满分 5（与后端 collect_summary.score 一致）

function useLoad(fn, deps) {
  const [d, setD] = useState(null);
  const [bad, setBad] = useState(false);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const load = useCallback(() => { setBad(false); fn().then(setD).catch(() => setBad(true)); }, deps);
  useEffect(load, [load]);
  return [d, bad, load];
}

export function useCollectSummary(code) {
  return useLoad(() => api.collect.summary(code), [code]);
}

// 单个进度环：done / total，收齐为绿、未齐为青
export function Ring({ ring }) {
  const r = 24, c = 2 * Math.PI * r;
  const ratio = ring.total ? Math.min(1, ring.done / ring.total) : 0;
  const full = ring.total > 0 && ring.done >= ring.total;
  return (
    <div className="row g4" aria-label={`${ring.name}回收`}>
      <svg width="60" height="60" viewBox="0 0 60 60" role="img" aria-label={`${ring.name} ${ring.done}/${ring.total}`}>
        <circle cx="30" cy="30" r={r} fill="none" stroke="var(--s3)" strokeWidth="6" />
        <circle cx="30" cy="30" r={r} fill="none" stroke={full ? "var(--ok)" : "var(--cyan)"} strokeWidth="6"
          strokeDasharray={`${(ratio * c).toFixed(2)} ${c.toFixed(2)}`} transform="rotate(-90 30 30)" />
        <text x="30" y="34" textAnchor="middle" fontSize="12" fill="var(--tx)">{Math.round(ratio * 100)}%</text>
      </svg>
      <div><div className="cap">{ring.name}</div><b className="mono">{ring.done}/{ring.total}</b></div>
    </div>
  );
}

// 累积到货曲线（#1647）：计划（约定日期累计，虚线）/ 实际（到货日累计，实线）/ 逾期（红点），横轴从最早日期到今天或最晚约定
const DAY_MS = 86400000;
export function arrivalLines(series, today, w = 460, h = 180, pad = 30) {
  const days = [...series.plan, ...series.actual].map((p) => p.day).concat(today ? [today] : []).sort();
  if (!series.total || !days.length) return null;
  const t0 = Date.parse(days[0]), span = Math.max(1, (Date.parse(days[days.length - 1]) - t0) / DAY_MS);
  const X = (d) => pad + ((Date.parse(d) - t0) / DAY_MS / span) * (w - 2 * pad);
  const Y = (n) => h - pad - (n / series.total) * (h - 2 * pad);
  const line = (pts) => (pts.length ? [`${X(pts[0].day).toFixed(1)},${Y(0).toFixed(1)}`, ...pts.map((p) => `${X(p.day).toFixed(1)},${Y(p.n).toFixed(1)}`)].join(" ") : "");
  const last = series.actual.length ? series.actual[series.actual.length - 1] : null;
  return { plan: line(series.plan), actual: line(series.actual), todayX: today ? X(today) : null, first: days[0], end: days[days.length - 1],
    lastPt: last ? { x: X(last.day), y: Y(last.n) } : null, top: Y(series.total), base: Y(0) };
}

export function ArrivalCurve({ arrival }) {
  const [dept, setDept] = useState("");
  const s = (dept && arrival.by_dept[dept]) || arrival.all;
  const AH = CHART_H.main;   // 总成 2.5 主图档
  const L = arrivalLines(s, arrival.today, 460, AH);
  return (
    <div aria-label="累积到货曲线">
      <div className="sb mb6"><span className="row g8"><span className="cap">累积到货曲线</span>
        <select aria-label="按部门筛" value={dept} onChange={(e) => setDept(e.target.value)}>
          <option value="">全部部门</option>{arrival.depts.map((d) => <option key={d} value={d}>{d}</option>)}
        </select></span>
        <span className="sub">已到 <b className="mono">{s.got}</b> / 应收 <b className="mono">{s.total}</b>{s.overdue > 0 && <> · 逾期 <b className="mono">{s.overdue}</b></>}</span></div>
      {!L ? <div className="sub">{s.total ? "还没有约定日期和到货。" : "资料台账还没有应收项。"}</div> : (
        <svg viewBox={`0 0 460 ${AH}`} width="100%" height={AH} role="img" aria-label="计划、实际与逾期">
          <line x1="30" y1={L.base} x2="430" y2={L.base} stroke="var(--ln)" />
          <line x1="30" y1={L.top} x2="430" y2={L.top} stroke="var(--ln)" strokeDasharray="2 3" />
          <text x="26" y={L.top + 4} fontSize="10" textAnchor="end" fill="var(--tx3)">{s.total}</text>
          {L.plan && <polyline aria-label="计划" fill="none" stroke="var(--tx3)" strokeWidth="1.5" strokeDasharray="4 4" points={L.plan} />}
          {L.actual && <polyline aria-label="实际" fill="none" stroke="var(--tx)" strokeWidth="2" points={L.actual} />}
          {L.todayX != null && <line x1={L.todayX} y1="16" x2={L.todayX} y2={L.base} stroke="var(--cyan)" strokeDasharray="2 3" />}
          {L.lastPt && Array.from({ length: s.overdue }, (_, i) => (
            <circle key={i} aria-label="逾期" cx={L.lastPt.x - i * 8} cy={Math.min(L.base - 4, L.lastPt.y + 10)} r="4" fill="var(--crim)" />))}
          <text x="30" y={AH - 4} fontSize="10" fill="var(--tx3)">{L.first.slice(5)}</text>
          <text x="430" y={AH - 4} fontSize="10" textAnchor="end" fill="var(--tx3)">{L.end.slice(5)}</text>
        </svg>)}
      <div className="row g14 sub"><span>┄ 计划</span><span>━ 实际</span><span className="c-r">● 逾期</span></div>
    </div>
  );
}

export function CollectHero({ sum, drop }) {
  return (
    <section className="pnl pad mb8 grid2" aria-label="回收进度">
      <div>
        <div className="row g14 wrap mb8" aria-label="回收进度环">{sum.rings.map((r) => <Ring key={r.key} ring={r} />)}</div>
        {sum.arrival && <ArrivalCurve arrival={sum.arrival} />}
      </div>
      <div aria-label="投放区">{drop}</div>
    </section>
  );
}

// issue 1816（AC-p59-onsite-collect-08，5.13.5 动作表“放行（回收完成）”）：项目经理、六条全满足才可点，确认框 → 关口快照，
// 项目进分析段（中期材料解锁）；未满足时按钮置灰并列缺项；能不能点由后端 allowed_actions 给（唯一口径）。
export function CollectGate({ gate, base, code, onReleased }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const unmet = gate.conditions.filter((c) => !c.ok);
  const ok = gate.conditions.length > 0 && !unmet.length;   // issue 2329（总成 2.12 ②）：状态只由条件逐条实算
  const can = (gate.allowed_actions || []).includes("release");
  const go = async () => {
    if (!(await askConfirm({ title: "放行回收完成关口？", risk: "放行后记下关口快照，中期材料解锁；取证矩阵格子不能再改。", okText: "放行" }))) return;
    setBusy(true); setMsg("");
    try { onReleased?.(await api.collect.release(code)); } catch (e) { setMsg(e.detail?.message || e.message || "放行失败"); } finally { setBusy(false); }
  };
  return (
    <section className="pnl pad mt8" aria-label="回收完成关口">
      <div className="sb mb8"><b>调研 → 分析：{gate.name}</b>
        {gate.released ? <StatusChip tone={ok ? "ok" : "warn"}>{ok ? "已放行" : "已放行 · 条件被推翻，需更新"}</StatusChip>
          : ok ? <StatusChip tone="ok">已满足</StatusChip> : <StatusChip tone="warn">未满足 {unmet.length} 条</StatusChip>}</div>
      <ul className="lst">
        {gate.conditions.map((c) => (
          <li key={c.key} className="sb" aria-label={`关口条件 ${c.label}`}>
            <span>{c.label}{!c.ok && c.missing.length > 0 && <span className="sub"> · {c.missing.join("；")}</span>}</span>
            <span className="row g8">
              {c.ok ? <StatusChip tone="ok">满足</StatusChip> : <StatusChip tone="warn">未满足</StatusChip>}
              {!c.ok && c.go && base && <RelLink to={`${base}/${c.go}`}>去处理</RelLink>}
            </span>
          </li>
        ))}
      </ul>
      {gate.released ? (
        <div className="sub mt8" aria-label="放行记录">{gate.released.by} 于 {fmtTime(gate.released.at)} 放行 · 条件清单 <span className="mono">{gate.released.hash}</span></div>
      ) : code && (
        <div className="row g8 mt8">
          <button type="button" className="u-btn pri" disabled={busy || !can} onClick={go}
            title={can ? "" : gate.blocked_reason || "六条全部满足才能放行"}>放行（回收完成）</button>
          {!can && <span className="sub" aria-label="不能放行原因">{unmet.length ? `还差：${unmet.map((c) => c.label).join("；")}` : gate.blocked_reason}</span>}
        </div>
      )}
      {msg && <div className="err mt8" role="alert">{msg}</div>}
    </section>
  );
}

// 回收台账（#1647，演示 v10 p59Ledger）：只看逾期 / 待我确认（默认）· 逾期 · 待我确认 · 全部；按来源 / 按部门 分组。
// 待我确认 = 已收未传（客户已交、等顾问上传对位）；来源 = 资料清单 或 场次收尾的应收（R-场次-序号）
// issue 1816：加“待导入”（未提供 / 被退回 / 已收未传，即还要导入的；总览“应收待导入 N 份”带 f=todo 进来）
export const LEDGER_FILTERS = [["focus", "只看逾期 / 待我确认"], ["over", "逾期"], ["mine", "待我确认"], ["todo", "待导入"], ["all", "全部"]];
const MINE = (x) => x.status === "offline";
const TODO = (x) => ["missing", "blocked", "offline"].includes(x.status);
const PICK = { focus: (x) => x.overdue || MINE(x), over: (x) => x.overdue, mine: MINE, todo: TODO, all: () => true };
// 催办：逾期或临期（约定日期不晚于明天）且仍未提供 / 被退回（与后端 materials.nudge 同口径）
export const canNudge = (x, tomorrow = bjDayAfter(1)) => ["missing", "blocked"].includes(x.status) && !!x.due_on && x.due_on <= tomorrow;
// 场次编号（与后端台账 source、应收行号 R-场次-序号 同一口径，2.12 ③）：场次角标“应收 N”链到 ?tab=collect&src=该编号
export const sessionSrc = (seq) => `S-${String(seq).padStart(2, "0")}`;
export function ledgerView(items, f = "focus", g = "src") {
  const counts = Object.fromEntries(LEDGER_FILTERS.map(([k]) => [k, items.filter(PICK[k]).length]));
  const key = (x) => (g === "dept" ? x.provider || "未指定部门" : x.source ? `场次 ${x.source}` : "资料清单");
  const groups = new Map();
  for (const x of items.filter(PICK[f] || PICK.focus)) groups.set(key(x), [...(groups.get(key(x)) || []), x]);
  return { counts, groups: [...groups.entries()] };
}

function ledgerChip(x) {
  if (x.overdue) return <StatusChip tone="danger">逾期</StatusChip>;
  if (MINE(x)) return <StatusChip tone="warn">待我确认</StatusChip>;
  if (x.status === "stored") return <StatusChip tone="ok">已收</StatusChip>;
  if (x.status === "blocked") return <StatusChip tone="danger">{x.status_name}</StatusChip>;
  if (x.status === "substitute") return <StatusChip>{x.status_name}</StatusChip>;
  return <StatusChip tone="info">待客户</StatusChip>;
}

const CHANNELS = [["im", "即时消息"], ["email", "邮件"], ["phone", "电话"]];

// 催办弹框（AC-p59-onsite-collect-12）：选渠道 → 程序生成通知文本（复制，平台不外发），台账行记“已催 MM-DD”
function NudgeDrawer({ code, row, onDone, onClose }) {
  const [ch, setCh] = useState("im");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const gen = async () => {
    setBusy(true); setMsg("");
    try { const r = await api.nudgeMaterial(code, row.code, ch); setText(r.text); onDone(); } catch (e) { setMsg(e.message || "没有生成，请重试"); } finally { setBusy(false); }
  };
  const copy = () => Promise.resolve().then(() => navigator.clipboard.writeText(text)).then(() => setMsg("通知文本已复制；平台不外发，请经公司渠道发出")).catch(() => setMsg("复制失败，请手动选中文本复制"));
  return (
    <Drawer title={`催办 ${row.code}`} onClose={onClose}>
      <div aria-label="催办">
        <div className="sub mb8">{row.name} · 约定 {row.due_on}</div>
        {!text ? (
          <div className="row g8">
            <select aria-label="催办渠道" value={ch} onChange={(e) => setCh(e.target.value)}>
              {CHANNELS.map(([k, n]) => <option key={k} value={k}>{n}</option>)}
            </select>
            <button type="button" className="u-btn pri sm" disabled={busy} onClick={gen}>生成通知文本</button>
          </div>
        ) : (
          <>
            <textarea className="inp" rows={8} readOnly aria-label="通知文本" value={text} />
            <button type="button" className="u-btn sm mt6" onClick={copy}>复制</button>
          </>
        )}
        {msg && <div className="sub mt6" role="status">{msg}</div>}
      </div>
    </Drawer>
  );
}

// 导入这份（AC-p59-onsite-collect-12）：统一导入抽屉（同 ImportPanel），预选该台账行——没对上编号的资料归入这一行
function ImportRowDrawer({ code, row, onDone, onClose }) {
  const [msg, setMsg] = useState("");
  const intake = async (r) => {
    const ev = (r.results || []).find((x) => x.result === "stored" && x.evidence_code && !x.item_code);
    try {
      if (ev) await api.markMaterial(code, row.code, { status: "stored", note: "", evidence_code: ev.evidence_code });
      setMsg(ev ? `${ev.evidence_code} 已归入 ${row.code}` : "已导入；文件已按编号对位");
    } catch (e) { setMsg(e.message || "归入失败"); }
    onDone();
  };
  return (
    <Drawer title={`导入这份 · ${row.code}`} onClose={onClose}>
      <div className="sub mb8" aria-label="预选台账行">预选：<span className="mono">{row.code}</span> {row.name}（没对上编号的资料归入这一行）</div>
      <ImportPanel code={code} onChanged={onDone} onIntake={intake} />
      {msg && <div className="sub mt6" role="status">{msg}</div>}
    </Drawer>
  );
}

export function Ledger({ code }) {
  const [v, bad, load] = useLoad(() => api.materials(code), [code]);
  const [sp, setSp] = useSearchParams();
  const [f, setF] = useState(() => (sp.get("f") in PICK ? sp.get("f") : "focus"));   // issue 1816：总览“应收待导入”带 f=todo
  const [g, setG] = useState("src");
  const [pop, setPop] = useState(null);   // {kind: "nudge" | "import", row}
  const src = sp.get("src");   // issue 1811：场次角标“应收 N”进来只看来源 = 本场（5.15.6）
  const clearSrc = () => setSp((cur) => { const n = new URLSearchParams(cur); n.delete("src"); return n; });
  const items = v?.items || [];
  const { counts, groups } = src ? ledgerView(items.filter((x) => x.source === src), "all", g) : ledgerView(items, f, g);
  // issue 2195（总成 2.7）：分组标题行与台账行摊平后一起切片，超 100 行只渲染可见窗口
  const flat = groups.flatMap(([name, rows]) => [{ name, n: rows.length }, ...rows.map((x) => ({ x }))]);
  const vr = useVirtual(flat.length, { rowH: 40, height: 640 });
  if (bad) return <LoadFail what="回收台账" onRetry={load} />;
  if (!v) return <Loading inline />;
  const tomorrow = bjDayAfter(1);
  return (
    <section className="pnl pad mb8" aria-label="回收台账">
      <div className="sb mb8 wrap"><b>台账</b>
        <span className="row g8 wrap">
          <span className="u-seg" role="tablist" aria-label="台账筛选">{LEDGER_FILTERS.map(([k, n]) => (
            <button key={k} type="button" role="tab" aria-selected={f === k} className={f === k ? "on" : ""} onClick={() => setF(k)}>{n}<em>{counts[k]}</em></button>))}</span>
          <span className="u-seg" role="tablist" aria-label="台账分组">{[["src", "按来源"], ["dept", "按部门"]].map(([k, n]) => (
            <button key={k} type="button" role="tab" aria-selected={g === k} className={g === k ? "on" : ""} onClick={() => setG(k)}>{n}</button>))}</span>
        </span></div>
      {src && <div className="row g8 mb8 sub" aria-label="只看本场应收">只看 场次 {src} 的应收<button type="button" className="u-btn sm" onClick={clearSrc}>清除</button></div>}
      {groups.length ? (
        <div className="tbl-wrap" {...vr.box}>
          <table className="tbl" aria-label="回收台账清单">
            <thead><tr><th align="left">编号</th><th align="left">名称</th><th align="left">{g === "dept" ? "来源" : "提供部门"}</th><th align="left">约定</th><th align="left">状态</th><th align="left">操作</th></tr></thead>
            <tbody>
              {vr.padTop > 0 && <tr aria-hidden="true" className="vpad" style={{ "--vpad": px(vr.padTop) }} />}
              {flat.slice(vr.start, vr.end).map(({ name, n, x }) => (!x
                ? <tr key={`g-${name}`} className="grp"><td colSpan={6}><b>{name}</b> <span className="sub mono">{n}</span></td></tr>
                : <tr key={x.code}><td className="mono">{x.code}</td><td>{x.name}</td>
                  <td>{g === "dept" ? (x.source ? `场次 ${x.source}` : "资料清单") : x.provider || "—"}</td>
                  <td className="mono">{x.due_on ? x.due_on.slice(5) : "—"}</td>
                  <td>{ledgerChip(x)}{x.nudged_on && <span className="sub mono" aria-label={`${x.code} 已催`}> 已催 {x.nudged_on.slice(5)}</span>}</td>
                  <td className="row g4">
                    {TODO(x) && <button type="button" className="u-btn sm" disabled={!!v.refusal} onClick={() => setPop({ kind: "import", row: x })}>导入这份</button>}
                    {canNudge(x, tomorrow) && <button type="button" className="u-btn sm" onClick={() => setPop({ kind: "nudge", row: x })}>催办</button>}
                  </td></tr>))}
              {vr.padBottom > 0 && <tr aria-hidden="true" className="vpad" style={{ "--vpad": px(vr.padBottom) }} />}
            </tbody>
          </table>
        </div>
      ) : <EmptyState title={f === "all" ? "台账还没有应收项" : f === "todo" ? "没有待导入的项" : "没有逾期或待我确认的项"}>{f === "all" ? "资料清单、问卷勾“有证据”和场次收尾的应收会自动进台账。" : "切到“全部”看全部应收。"}</EmptyState>}
      <div className="sub mt8">逾期的自动进项目经理的“我的任务”，催收在本页“导入回收”栏起草，审过后登记已发；逾期或临期的行也可单行“催办”（生成通知文本复制，平台不外发）。</div>
      {pop?.kind === "nudge" && <NudgeDrawer code={code} row={pop.row} onDone={load} onClose={() => setPop(null)} />}
      {pop?.kind === "import" && <ImportRowDrawer code={code} row={pop.row} onDone={load} onClose={() => setPop(null)} />}
    </section>
  );
}

// 问卷汇总雷达：每个控制项一轴，值 = 平均自评 / 满分
export function radarPoints(rows, cx = 110, cy = 100, rad = 80) {
  const n = rows.length;
  return rows.map((r, i) => {
    const a = (i * 2 * Math.PI) / n - Math.PI / 2, k = Math.min(1, r.avg / MAX_SCORE);
    return { x: cx + Math.cos(a) * rad * k, y: cy + Math.sin(a) * rad * k, ax: cx + Math.cos(a) * rad, ay: cy + Math.sin(a) * rad, label: r.control };
  });
}

function Radar({ rows }) {
  if (rows.length < 3) return null;
  const pts = radarPoints(rows);
  return (
    <svg width={CHART_H.main} height={CHART_H.main} viewBox="0 0 220 200" role="img" aria-label="问卷汇总雷达">
      {pts.map((p) => <line key={p.label} x1="110" y1="100" x2={p.ax} y2={p.ay} stroke="var(--ln)" />)}
      <polygon points={pts.map((p) => `${p.ax.toFixed(1)},${p.ay.toFixed(1)}`).join(" ")} fill="none" stroke="var(--ln)" />
      <polygon points={pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ")} fill="var(--cyan)" fillOpacity="0.25" stroke="var(--cyan)" />
    </svg>
  );
}

function SurveyDigest({ d }) {
  const { radar, conflicts, unanswered } = d;
  if (!radar.length && !unanswered.length) return <EmptyState title="还没有问卷结果">问卷回收或陪填后程序自动汇总。</EmptyState>;
  return (
    <section className="pnl pad" aria-label="问卷汇总">
      <div className="row g14 wrap">
        <Radar rows={radar} />
        <div className="f1">
          <div className="row g14 mb8">
            <span className="sub">控制项 <b className="mono">{radar.length}</b></span>
            <span className="sub">矛盾 <b className="mono">{conflicts.length}</b></span>
            <span className="sub">不清楚 / 未答 <b className="mono">{unanswered.length}</b></span>
          </div>
          <div className="tbl-wrap">
          <table className="tbl" aria-label="控制项自评">
            <thead><tr><th align="left">控制项</th><th align="left">平均自评</th><th align="left">份数</th></tr></thead>
            <tbody>{radar.map((r) => <tr key={r.control}><td>{r.control}</td><td className="mono">{r.avg}</td><td className="mono">{r.n}</td></tr>)}</tbody>
          </table>
          </div>
        </div>
      </div>
      {conflicts.length > 0 && (
        <div className="mt8" aria-label="矛盾项"><div className="cap">矛盾项（部门间自评相差 ≥2，已转追问）</div>
          <ul className="lst">{conflicts.map((x) => <li key={x.qid}><span className="mono">{x.qid}</span> · {x.control} <StatusChip tone="danger">部门间矛盾</StatusChip></li>)}</ul></div>)}
      {unanswered.length > 0 && (
        <div className="mt8" aria-label="未答项"><div className="cap">不清楚 / 未答（已转追问）</div>
          <ul className="lst">{unanswered.map((x) => <li key={`${x.qid}-${x.dept}`}><span className="mono">{x.qid}</span> · {x.control} · {x.dept || "—"}</li>)}</ul></div>)}
    </section>
  );
}

function InterviewDigest({ groups }) {
  if (!groups.length) return <EmptyState title="还没有访谈要点">场次收工确认后，要点按检查点聚合到这里，并进事实清单草稿。</EmptyState>;
  return (
    <section className="pnl pad" aria-label="访谈汇总">
      <div className="tbl-wrap">
      <table className="tbl" aria-label="访谈要点按检查点">
        <thead><tr><th align="left">检查点</th><th align="left">要点（部门）</th><th align="left">取证</th></tr></thead>
        <tbody>{groups.map((g) => g.points.map((p, i) => (
          <tr key={p.code}>{i === 0 && <td rowSpan={g.points.length}>{g.checkpoint}</td>}
            <td>{p.statement}<span className="sub"> · {p.dept || "—"}</span></td>
            <td>{p.state === "conflict" ? <StatusChip tone="danger">{p.state_name}</StatusChip> : <span className="sub">{p.state_name || "—"}</span>}</td></tr>)))}
        </tbody>
      </table>
      </div>
    </section>
  );
}

function ObserveDigest({ rows, names }) {
  if (!rows.length) return <EmptyState title="还没有观察记录">观察、技术验证场次回录后按检查点汇总到这里。</EmptyState>;
  const keys = Object.keys(names);
  return (
    <section className="pnl pad" aria-label="观察汇总">
      <div className="tbl-wrap">
      <table className="tbl" aria-label="观察结果按检查点">
        <thead><tr><th align="left">检查点</th>{keys.map((k) => <th key={k} align="left">{names[k]}</th>)}</tr></thead>
        <tbody>{rows.map((r) => <tr key={r.checkpoint}><td>{r.checkpoint}</td>{keys.map((k) => <td key={k} className="mono">{r.counts[k] || 0}</td>)}</tr>)}</tbody>
      </table>
      </div>
    </section>
  );
}

export function CollectDigest({ code, kind }) {
  const [d, bad, load] = useLoad(() => api.collect.digests(code), [code]);
  if (bad) return <LoadFail what="汇总" onRetry={load} />;
  if (!d) return <Loading inline />;
  if (kind === "survey") return <SurveyDigest d={d.survey} />;
  if (kind === "interview") return <InterviewDigest groups={d.interview} />;
  return <ObserveDigest rows={d.observe} names={d.result_names || {}} />;
}

export function SubTabs({ sub, onSub, counts = {} }) {
  return (
    <div className="mb8"><span className="u-seg" role="tablist" aria-label="回收与汇总页签">
      {COLLECT_SUBS.map(([k, n]) => (
        <button key={k} type="button" role="tab" aria-selected={sub === k} className={sub === k ? "on" : ""} onClick={() => onSub(k)}>
          {n}{counts[k] != null && <em>{counts[k]}</em>}
        </button>))}
    </span></div>
  );
}
