// 六期 v3.5 5.15（issue 1587）：现场调研三条界面——场次两段 + 收尾、取证矩阵、今日收工确认、今日进度摘要。
// 依据：总成 v3.5 5.15.1～5.15.6、附录 F.2～F.4 与 F.10（AC-p59-onsite-*），演示 v10 p59-onsite。
// 数据只取后端 /research/*（#1585）；挂点、要点整理由后端经网关排队，本页不调模型。审计、权限、收尾只给主问都由后端判。
// 严格保护项目后端不收速记文字：输入框只记标签与检查点。
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { api } from "../api.js";
import { optimistic, track, useVirtual } from "../speed.js";
import { useAuth } from "../auth.jsx";
import { downText, useModelStatus } from "../modelStatus.js";
import { usePrintPart } from "../printHead.js";
import { setOnDuty } from "../quiet.js";
import { CoFillEntry } from "./CoFill.jsx";
import { sessionSrc } from "./CollectSummary.jsx";
import { LoadFail, Loading, SaveFail } from "./common.jsx";
import { Drawer, EmptyState, RelLink, StatusChip, askConfirm } from "./kit.jsx";
import { SampleEntry } from "./SampleView.jsx";
import Survey from "./Survey.jsx";   // issue 1595：陪填在 场次 里全屏逐题（5.13.4），调研准备页不放
import { CARD_KEYS, CELL_LOOK, KIND_BADGE, NOTE_TAGS, ROW_TONE, collapseInterview, coverageGate, domainOf, filterRows, groupSessions,
  hotkeyTag, inputKey, pointSessionHref, recKey, SAMPLE_MATRIX, segmentsOf } from "../research.js";

const px = (n) => `${n}px`;   // 虚拟化占位行高（只经自定义属性传，issue 1406 口径）

const base = (code) => `/project/${encodeURIComponent(code)}`;
// issue 2034（v10 p59-onsite）：取证矩阵域分组行显示域名（v10 演示口径；不认识的前缀只显示编码）
const DOMAIN_NAME = { ORG: "组织与职责", CLS: "分类分级", PRC: "处理活动", RSK: "风险评估", SHR: "对外提供", PI: "个人信息" };
const typing = (el) => !!el && (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable);

function useLoad(fn, deps) {
  const [d, setD] = useState(null), [err, setErr] = useState("");
  const load = useCallback(() => {
    setErr("");
    return Promise.resolve().then(fn).then(setD).catch((e) => setErr(e?.message || "加载失败"));
  }, deps);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, [load]);
  return [d, err, load, setD];
}

// ---------- 格子图形：五态加形状（--ln2 空格、--cyan 空心圈 / 实心圈、--ok 勾、--crim 叉），待确认加虚线框 ----------
export function CellGlyph({ state, pending, manual, size = 16 }) {
  const lk = CELL_LOOK[state] || CELL_LOOK.none, c = size / 2;
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={lk.name + (pending ? "（含待确认）" : "") + (manual ? "（人改）" : "")}
      data-state={state}>
      {pending && <rect x="0.5" y="0.5" width={size - 1} height={size - 1} fill="none" stroke="var(--tx3)" strokeDasharray="2 2" />}
      {manual && <rect x="0.5" y="0.5" width={size - 1} height={size - 1} fill="none" stroke="var(--amber)" />}
      {lk.shape === "empty" && <rect x="3" y="3" width={size - 6} height={size - 6} fill="none" stroke={lk.color} />}
      {lk.shape === "ring" && <circle cx={c} cy={c} r={c - 4} fill="none" stroke={lk.color} strokeWidth="1.6" />}
      {lk.shape === "disc" && <circle cx={c} cy={c} r={c - 4} fill={lk.color} />}
      {lk.shape === "check" && <path d={`M4 ${c} L${c - 1} ${size - 4} L${size - 3} 4`} fill="none" stroke={lk.color} strokeWidth="2" />}
      {lk.shape === "cross" && <path d={`M4 4 L${size - 4} ${size - 4} M${size - 4} 4 L4 ${size - 4}`} stroke={lk.color} strokeWidth="2" />}
    </svg>
  );
}

// ---------- 总览主图：取证矩阵 ----------
function CountsBar({ counts, filter, onFilter }) {
  const keys = Object.keys(CELL_LOOK), total = keys.reduce((s, k) => s + (counts[k] || 0), 0) || 1;
  let x = 0;
  return (
    <div className="row mt8" aria-label="五态计数条">
      <svg width="240" height="10" viewBox="0 0 240 10" aria-hidden="true">
        {keys.map((k) => { const w = (counts[k] || 0) / total * 240, r = <rect key={k} x={x} y="0" width={w} height="10" fill={CELL_LOOK[k].color} />; x += w; return r; })}
      </svg>
      {keys.map((k) => (
        <button key={k} type="button" className={"u-btn sm" + (filter === k ? " pri" : "")} aria-pressed={filter === k}
          onClick={() => onFilter(filter === k ? "" : k)}>
          <CellGlyph state={k} size={12} /> {CELL_LOOK[k].name} {counts[k] || 0}
        </button>
      ))}
    </div>
  );
}

function CoverageBar({ cov, onUnmet }) {
  const g = coverageGate(cov);
  if (!g) return null;
  return (
    <div className="row mt8" aria-label="覆盖率条">
      <span className="sub">已证实 {cov.verified} / {cov.total} 行 · {g.pct}%</span>
      <svg width="240" height="12" viewBox="0 0 240 12" role="img" aria-label={`覆盖率 ${g.pct}%，关口 ${g.line}%`}>
        <rect x="0" y="3" width="240" height="6" fill="var(--s3)" />
        <rect x="0" y="3" width={Math.min(100, g.pct) * 2.4} height="6" fill={g.met ? "var(--ok)" : "var(--amber)"} />
        <line x1={g.line * 2.4} x2={g.line * 2.4} y1="0" y2="12" stroke="var(--tx)" strokeWidth="1.5" />
      </svg>
      <span className="sub">关口 {g.line}%{g.untouched ? ` · 未取证 ${g.untouched} 行` : ""}</span>
      {g.met ? <StatusChip tone="ok">取证覆盖率已满足</StatusChip>
        : <><StatusChip tone="warn">取证覆盖率未满足</StatusChip><button type="button" className="u-btn sm" onClick={onUnmet}>去处理 →</button></>}
    </div>
  );
}

function CellDrawer({ code, cell, asks, onClose, onChange }) {
  const [d, err, load] = useLoad(() => api.research.cell(code, cell.checkpoint, cell.source), [code, cell.checkpoint, cell.source]);
  const [msg, setMsg] = useState("");
  const mine = (asks || []).filter((a) => a.checkpoint === cell.checkpoint);
  const set = async (state) => {
    setMsg("");
    try { await api.research.setCell(code, { checkpoint: cell.checkpoint, source: cell.source, state }); await load(); onChange(); }
    catch (e) { setMsg(`没保存上 · ${e.message || "请重试"}`); }
  };
  return (
    <Drawer title={`取证矩阵 · ${cell.checkpoint} × ${cell.name}`} onClose={onClose}>
      <div className="row"><CellGlyph state={cell.state} pending={cell.pending} manual={cell.manual} /> {CELL_LOOK[cell.state]?.name}</div>
      {err && <LoadFail what="格子来源" onRetry={load} />}
      {!d && !err && <Loading inline />}
      {d && (d.refs.length
        ? <ul className="lst" aria-label="全部来源">{d.refs.map((r) => <li key={r.ref}><span className="mono">{r.ref}</span> {r.kind}{r.result ? ` · ${r.result}` : ""}{r.status ? ` · ${r.status}` : ""}</li>)}</ul>
        : <div className="sub">该来源对这个检查点还没有任何记录。</div>)}
      {(cell.state === "none" || cell.state === "conflict") && (
        <section aria-label="生成的追问">
          <h3 className="h3">追问（程序按缺口自动生成，派到下一场）</h3>
          {mine.length
            ? <ul className="lst">{mine.map((a) => <li key={a.id}><span className="mono">{a.code}</span> {a.kind_name} · {a.dept || "—"} · {a.written ? "书面追问表" : "下一场会前"}</li>)}</ul>
            : <div className="sub">矩阵变化时程序重算；还没生成的会在下一次重算时派到该部门下一场，没有后续场次进书面追问表。</div>}
        </section>
      )}
      <section aria-label="改格子状态">
        <h3 className="h3">改状态（人改高亮，可恢复）</h3>
        <div className="row">
          {Object.keys(CELL_LOOK).map((k) => <button key={k} type="button" className="u-btn sm" onClick={() => set(k)}>{CELL_LOOK[k].name}</button>)}
          {d?.manual && <button type="button" className="u-btn sm" onClick={() => set(null)}>恢复程序判定</button>}
        </div>
        {msg && <div className="sub" role="alert">{msg}</div>}
      </section>
    </Drawer>
  );
}

export function EvidenceMatrix({ code }) {
  const [d, err, load] = useLoad(() => api.research.matrix(code), [code]);
  const [asks, , loadAsks] = useLoad(() => api.research.asks(code).then((r) => r.asks), [code]);
  if (err) return <LoadFail what="取证矩阵" onRetry={load} />;
  if (!d) return <Loading what="取证矩阵" />;
  // 附录 F.2 空态：一句“这页做什么”+ 第一步 + 看示例（BANK-A，只读静态数据，不调后端、不进计数）
  if (!d.rows.length) return (
    <section className="pnl pad" aria-label="取证矩阵">
    <h2 className="h2">取证矩阵</h2>
    <EmptyState title="还没有检查点进入取证矩阵"
      action={<div className="row"><RelLink to={`${base(code)}/n2-prep`}>去调研准备 →</RelLink>
        <SampleEntry what="取证矩阵"><MatrixView d={SAMPLE_MATRIX} readOnly /></SampleEntry></div>}>
      这页按检查点 × 来源看取证进度。先在 调研准备 定好调研范围，开第一场访谈或收回问卷后这里按检查点 × 来源出格子。</EmptyState>
    </section>);
  return <MatrixView d={d} code={code} asks={asks} onChange={() => { load(); loadAsks(); }} />;
}

// readOnly：示例用，格子不开抽屉、不改任何数据
function MatrixView({ d, code, asks, onChange, readOnly = false }) {
  const [filter, setFilter] = useState(""), [open, setOpen] = useState(false), [fold, setFold] = useState({}), [cell, setCell] = useState(null);
  const v = collapseInterview(d.columns, d.rows, open);
  const rows = filterRows(v.rows, filter);
  const groups = [];
  for (const r of rows) {
    const g = domainOf(r.checkpoint), last = groups[groups.length - 1];
    if (last?.g === g) last.rows.push(r); else groups.push({ g, rows: [r] });
  }
  const name = (key) => d.columns.find((c) => c.key === key)?.name || v.columns.find((c) => c.key === key)?.name || key;
  // issue 2195（总成 2.7）：分组标题行与检查点行摊平后一起切片，超 100 行只渲染可见窗口
  const flat = groups.flatMap(({ g, rows: rs }) => [{ g, n: rs.length }, ...(fold[g] ? [] : rs.map((r) => ({ r })))]);
  const vr = useVirtual(flat.length, { rowH: 40, height: 640 });
  const span = v.columns.length + 2;
  return (
    <section className="pnl pad" aria-label="取证矩阵">
      <div className="row"><h2 className="h2">取证矩阵</h2><span className="sub">{d.rows.length} 个检查点 × 来源 · 点格子看来源，未取证 / 矛盾的追问自动派到下一场</span></div>
      <CountsBar counts={d.counts} filter={filter} onFilter={setFilter} />
      <CoverageBar cov={d.coverage} onUnmet={() => setFilter("unmet")} />
      {filter && <div className="row mt8"><span className="sub">{filter === "unmet" ? "只看未达行" : `只看含“${CELL_LOOK[filter].name}”的行`} · {rows.length} 行</span>
        <button type="button" className="u-btn sm" onClick={() => setFilter("")}>清除筛选</button></div>}
      {!rows.length ? <div className="sub mt8">没有符合条件的检查点 · 清除筛选</div> : (
        <div className="tbl-wrap" {...vr.box}>
          <table className="tbl">
            <thead><tr><th>检查点</th>{v.columns.map((c) => (
              <th key={c.key}>{c.group === "interview" && (v.folded || open) && d.columns.filter((x) => x.group === "interview").length > 5
                ? <button type="button" className="btn-plain" onClick={() => setOpen(!open)} title={v.folded ? "展开各部门" : "折叠为一列"}>{c.name}{v.folded ? " ▸" : ""}</button>
                : c.name}</th>))}<th>行状态</th></tr></thead>
            <tbody>
              {vr.padTop > 0 && <tr aria-hidden="true" className="vpad" style={{ "--vpad": px(vr.padTop) }} />}
              {flat.slice(vr.start, vr.end).map(({ g, n, r }) => (!r
                ? <tr key={`g-${g}`}><td colSpan={span}>
                  <button type="button" className="btn-plain" aria-expanded={!fold[g]} onClick={() => setFold({ ...fold, [g]: !fold[g] })}>{fold[g] ? "▸" : "▾"} {g}{DOMAIN_NAME[g] ? ` ${DOMAIN_NAME[g]}` : ""}</button>
                  <span className="sub"> {n} 个检查点</span></td></tr>
                : <tr key={r.checkpoint}>
                    <td className="mono">{r.checkpoint}{r.open_asks ? <span className="sub"> · 待追问 {r.open_asks}</span> : null}{r.waived ? <span className="sub"> · 已放弃 / 转后补</span> : null}</td>
                    {r.cells.map((c) => (
                      <td key={c.source}>
                        {c.folded
                          ? <button type="button" className="btn-plain" title="展开访谈各部门" onClick={() => setOpen(true)}><CellGlyph state={c.state} pending={c.pending} /></button>
                          : <button type="button" className="btn-plain" title={`${r.checkpoint} × ${name(c.source)}：${CELL_LOOK[c.state]?.name}`}
                            onClick={() => { if (!readOnly) setCell({ ...c, checkpoint: r.checkpoint, name: name(c.source) }); }}>
                            <CellGlyph state={c.state} pending={c.pending} manual={c.manual} /></button>}
                      </td>))}
                    <td><StatusChip tone={ROW_TONE[r.state]}>{r.state_name}</StatusChip></td>
                  </tr>))}
              {vr.padBottom > 0 && <tr aria-hidden="true" className="vpad" style={{ "--vpad": px(vr.padBottom) }} />}
            </tbody>
          </table>
        </div>
      )}
      <div className="row mt8 sub" aria-label="图例">{Object.keys(CELL_LOOK).map((k) => <span key={k} className="row"><CellGlyph state={k} size={12} />{CELL_LOOK[k].name}</span>)}<span>虚线框 = 含待确认要点（关口只算已确认）</span></div>
      {cell && <CellDrawer code={code} cell={cell} asks={asks} onClose={() => setCell(null)} onChange={onChange} />}
    </section>
  );
}

// ---------- 总览右侧：今日进度摘要（程序出，不调模型、不审、不外发） ----------
export function DailySummaryCard({ code }) {
  const [d, err, load] = useLoad(() => api.research.daily(code), [code]);
  const [copied, setCopied] = useState(false);
  if (err) return <LoadFail what="今日进度摘要" onRetry={load} />;
  if (!d) return <Loading what="今日进度摘要" />;
  const copy = async () => { try { await navigator.clipboard.writeText(d.text); setCopied(true); } catch { setCopied(false); } };
  return (
    <section className="pnl pad" aria-label="今日进度摘要">
      <div className="row"><h2 className="h2">今日进度摘要</h2><span className="sub">{d.day}</span></div>
      <ul className="lst">
        <li>场次 {d.sessions} 场</li>
        <li>要点 认 {d.points.confirmed} / 改 {d.points.edited} / 删 {d.points.deleted}</li>
        <li>已证实 {d.verified} / {d.total} 行 · 矛盾 {d.conflicts} 行 · 未取证 {d.untouched} 行</li>
        <li>新追问 {d.new_asks} · 新应收 {d.new_receivables}</li>
        <li>下一调研日 {d.next_day || "无"}{d.next_day ? ` · ${d.next_sessions} 场` : ""}</li>
      </ul>
      <div className="row"><button type="button" className="u-btn sm" onClick={copy}>复制</button>{copied && <span className="sub" role="status">已复制</span>}</div>
    </section>
  );
}

// ---------- 今日收工确认：按检查点分组，认 / 改 / 删，全部认（只含高把握），矛盾并排 ----------
export function DayConfirm({ code, session, onChange }) {
  const [d, err, load] = useLoad(() => api.research.points(code, session, "draft"), [code, session]);
  const [edit, setEdit] = useState(null), [text, setText] = useState(""), [reason, setReason] = useState(""), [msg, setMsg] = useState("");
  const run = useCallback(async (fn) => {
    setMsg("");
    try { await fn(); await load(); onChange?.(); } catch (e) { setMsg(`没保存上 · ${e.message || "请重试"}`); }
  }, [load, onChange]);
  const all = useCallback(() => run(() => api.research.confirmAll(code, session)), [run, code, session]);
  useEffect(() => {
    const k = (e) => { if (e.shiftKey && (e.key === "Y" || e.key === "y") && !typing(e.target)) { e.preventDefault(); all(); } };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [all]);
  if (err) return <LoadFail what="收工确认" onRetry={load} />;
  if (!d) return <Loading what="收工确认" />;
  const byId = new Map(d.groups.flatMap((g) => g.points).map((p) => [p.id, p]));
  const act = (p, body) => run(() => api.research.point(code, p.id, { rev: p.rev, ...body }));
  return (
    <section className="pnl pad" aria-label="今日收工确认">
      <div className="row">
        <h2 className="h2">今日要点待确认 {d.pending}</h2>
        {d.pending > 0 && <button type="button" className="u-btn pri sm" onClick={all} title="Shift+Y">全部认（只含高把握）</button>}
      </div>
      {msg && <div className="sub" role="alert">{msg}</div>}
      {!d.pending ? <EmptyState title="没有待确认的要点">收尾后程序把速记整理成要点，整理完会出现在这里。</EmptyState> : d.groups.map((g) => (
        <div key={g.checkpoint} className="mt8" role="group" aria-label={`检查点 ${g.checkpoint}`}>
          <div className="mono sub">{g.checkpoint || "未挂点"}</div>
          <ul className="lst">
            {g.points.map((p) => {
              const other = p.evidence_state === "conflict" ? (p.conflict_with || []).map((id) => byId.get(id)).filter(Boolean) : [];
              return (
                <li key={p.id} data-point={p.code}>
                  <div className="row">
                    <span className="mono">{p.code}</span>
                    <StatusChip tone={p.evidence_state === "conflict" ? "danger" : p.evidence_state === "said" ? "info" : "ok"}>{p.evidence_state_name}</StatusChip>
                    {edit === p.id
                      ? <input aria-label="改要点" maxLength={80} value={text} onChange={(e) => setText(e.target.value)} />
                      : <span>{p.statement}</span>}
                    <span className="sub">{p.dept}{p.role_layer ? ` · ${p.role_layer}` : ""}{p.agent_made ? " · Agent 整理" : ""}</span>
                  </div>
                  <div className="row sub">
                    来源场次 {(p.sessions || []).map((sid) => <RelLink key={sid} to={pointSessionHref(code, sid)}>场次 {sid}</RelLink>)}
                    {p.merged_from > 1 && <>合并自 {p.merged_from} 条 <button type="button" className="u-btn sm" onClick={() => act(p, { action: "split" })}>拆开</button></>}
                  </div>
                  {other.length > 0 ? (
                    <div className="row" aria-label="矛盾并排">
                      {other.map((o) => <span key={o.id} className="sub">对方 <span className="mono">{o.code}</span> {o.dept}：{o.statement}</span>)}
                      <button type="button" className="u-btn sm" onClick={() => act(p, { action: "keep" })}>保留矛盾（进追问）</button>
                      <input aria-label="以某方为准的理由" maxLength={200} placeholder="理由（一句）" value={reason} onChange={(e) => setReason(e.target.value)} />
                      <button type="button" className="u-btn sm" disabled={!reason.trim()} onClick={() => act(p, { action: "prefer", prefer: p.id, reason })}>以本条为准</button>
                    </div>
                  ) : (
                    <div className="row">
                      {edit === p.id
                        ? <><button type="button" className="u-btn pri sm" disabled={!text.trim()} onClick={() => { setEdit(null); act(p, { action: "edit", statement: text }); }}>改并认</button>
                          <button type="button" className="u-btn sm" onClick={() => setEdit(null)}>取消</button></>
                        : <><button type="button" className="u-btn pri sm" onClick={() => act(p, { action: "confirm" })}>认</button>
                          <button type="button" className="u-btn sm" onClick={() => { setEdit(p.id); setText(p.statement); }}>改</button>
                          <button type="button" className="u-btn sm" onClick={() => act(p, { action: "delete" })}>删</button></>}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </section>
  );
}

// ---------- 场次：会前 / 会上（会上末尾“收尾”） ----------
function Pre({ code, s, strict, onSubmitted }) {
  const [msg, setMsg] = useState({});
  const offline = async () => {   // issue 1789（AC-p59-onsite-06）：场次页只导出离线记录表，导入只在 回收 页签
    setMsg({});
    try { await api.research.offlineXlsx(code, s.id); setMsg({ ok: "已下载离线记录表（带隐藏场次编号），填好后到 回收 页签导入" }); }
    catch (e) { setMsg({ err: e.message || "导出失败" }); }
  };
  // issue 2526（总成 5.13.3 会前 ④“打印 / 离线包”）：按本场次导出离线包（提纲与观察表 Word + 离线记录表 Excel，导出即外发登记）；严格保护不导出
  const pack = async () => {
    setMsg({});
    try { await api.research.sessionPack(code, s.id); setMsg({ ok: "已导出本场离线包（提纲与观察表、离线记录表），已自动外发登记" }); }
    catch (e) { setMsg({ err: e.message || "导出失败" }); }
  };
  return (
    <section aria-label="会前">
      <h3 className="h3">本场先确认 · {s.first_confirm.length} 题（由取证矩阵缺口自动生成）</h3>
      {s.first_confirm.length
        ? <ul className="lst">{s.first_confirm.map((a) => <li key={a.id}><span className="mono">{a.code}</span> {a.kind_name} · {a.checkpoint}{a.text ? ` · ${a.text}` : ""}</li>)}</ul>
        : <div className="sub">本场没有遗留追问。</div>}
      {s.kind === "interview" && s.status === "planned" && <CoFillEntry code={code} session={s} onSubmitted={onSubmitted} />}
      <div className="row g8 mt8">
        <span className="sub f1">问卷汇总切片与本场提纲在 调研准备；离线记录一律从 回收 页签导入。</span>
        {s.kind !== "tech" && <button type="button" className="u-btn sm" onClick={offline}>下载离线记录表</button>}
        <button type="button" className="u-btn sm" disabled={strict} onClick={pack}>导出离线包</button>
      </div>
      {strict && <div className="sub mt6" role="note">严格保护资料不出现场，不导出离线包，用现场工具带回摘要卡。</div>}
      {msg.ok && <div className="sub ok-msg mt6" role="status">{msg.ok}</div>}
      {msg.err && <div className="err sub mt6" role="alert">{msg.err}</div>}
    </section>
  );
}

// issue 1867（F.5）：T 转交其他部门 = 切到“待追问·转其他部门”并聚焦部门框；输入框内 Alt+1～5 改标签、Alt+C 改挂点
function NoteBox({ code, s, card, checkpoints, onAdded }) {
  const [tag, setTag] = useState("fact"), [text, setText] = useState(""), [msg, setMsg] = useState("");
  const [dept, setDept] = useState(""), [cp, setCp] = useState(""), [cpOpen, setCpOpen] = useState(false);
  const box = useRef(null), deptBox = useRef(null);
  useEffect(() => {
    const k = (e) => {
      if (typing(e.target) || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
      if (e.key === "t" || e.key === "T") { e.preventDefault(); setTag("ask"); setTimeout(() => deptBox.current?.focus(), 0); return; }
      const t = hotkeyTag(e.key);
      if (t) { e.preventDefault(); setTag(t); box.current?.focus(); }
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, []);
  const save = async () => {
    const v = text.trim();
    if (!v) return;
    setMsg("");
    const body = { tag, text: tag === "lead" ? "" : v, card_id: card?.id ?? null, ...(tag === "lead" ? { lead_name: v } : {}),
      ...(cp ? { checkpoint: cp } : {}), ...(tag === "ask" && dept.trim() ? { to_dept: dept.trim() } : {}) };
    try { await api.research.note(code, s.id, body); setText(""); setCp(""); onAdded(); } catch (e) { setMsg(`没保存上 · ${e.message || "请重试"}`); }
  };
  const onKey = (e) => {
    const a = inputKey(e);
    if (a?.tag) { e.preventDefault(); setTag(a.tag); return; }
    if (a?.anchor) { e.preventDefault(); if (checkpoints.length) setCpOpen(true); return; }
    if (e.key === "Escape") { e.currentTarget.blur(); return; }
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); save(); }
  };
  return (
    <section aria-label="速记">
      <div className="row" role="radiogroup" aria-label="速记标签">
        {NOTE_TAGS.map((t, i) => (
          <button key={t.key} type="button" role="radio" aria-checked={tag === t.key} className={"u-btn sm" + (tag === t.key ? " pri" : "")}
            onClick={() => setTag(t.key)}>{i + 1} {t.name}</button>))}
      </div>
      <div className="row mt8">
        <input ref={box} aria-label="速记" maxLength={tag === "lead" ? 120 : 500} value={text}
          placeholder={tag === "lead" ? "只记文件名，不记内容" : "写一句，Enter 保存；Agent 自动挂检查点"}
          onChange={(e) => setText(e.target.value)} onKeyDown={onKey} />
        <button type="button" className="u-btn sm" onClick={save}>记</button>
        {cpOpen
          ? <select aria-label="本条挂检查点" autoFocus value={cp} onBlur={() => setCpOpen(false)}
            onChange={(e) => { setCp(e.target.value); setCpOpen(false); box.current?.focus(); }}>
            <option value="">（Agent 自动挂）</option>
            {checkpoints.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
          : cp ? <span className="sub">本条挂 {cp}</span> : null}
        {checkpoints.length > 0 && <span className="sub">当前题卡 {card?.checkpoint || card?.label || "—"}</span>}
      </div>
      {tag === "ask" && (
        <div className="row mt6">
          <input ref={deptBox} aria-label="转交部门" maxLength={64} value={dept} placeholder="转交哪个部门（留空 = 本部门追问）"
            onChange={(e) => setDept(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); box.current?.focus(); } }} />
        </div>)}
      {msg && <div className="sub" role="alert">{msg}</div>}
    </section>
  );
}

function AnchorChip({ code, s, item, checkpoints, onChange, locked }) {
  const [open, setOpen] = useState(false);
  const label = item.checkpoint ? item.checkpoint : "未挂点";
  const tone = !item.checkpoint || item.checkpoint_by === "default" ? "muted" : item.checkpoint_by === "user" ? "ok" : "info";
  const by = item.checkpoint_by === "default" ? "默认" : item.checkpoint_by === "user" ? "人改" : item.checkpoint ? "Agent" : "";
  if (open) {
    return (
      <select aria-label="改挂检查点" autoFocus value={item.checkpoint} onBlur={() => setOpen(false)}
        onChange={async (e) => { setOpen(false); try { await api.research.anchor(code, s.id, item.id, e.target.value, item.rev); onChange(); } catch { onChange(); } }}>
        <option value="">（未挂点）</option>
        {checkpoints.map((c) => <option key={c} value={c}>{c}</option>)}
      </select>
    );
  }
  return (
    <button type="button" className="btn-plain" disabled={locked} title={locked ? "已收尾" : "Agent 挂的检查点，点击改"} onClick={() => setOpen(true)}>
      <StatusChip tone={tone}>{label}{by ? ` · ${by}` : ""}</StatusChip>
    </button>
  );
}

// issue 1867（5.13.3“+ 临时加卡”、F.5 键 A）：会上临时加卡，须挂检查点或标“新发现”；卡标“临时”，收尾时一并锁定。
// 严格保护项目不收卡片文字：只挂检查点或标新发现（标题由后端给占位）。
function AddCard({ code, s, checkpoints, strict, onAdded, onClose }) {
  const used = new Set(s.items.filter((i) => i.kind === "card").map((i) => i.checkpoint));
  const free = checkpoints.filter((c) => !used.has(c));
  const [cp, setCp] = useState(free.length ? "" : "new"), [label, setLabel] = useState(""), [msg, setMsg] = useState("");
  const isNew = cp === "new";
  const add = async () => {
    if (!cp) { setMsg("先挂检查点，或标“新发现”"); return; }
    if (isNew && !strict && !label.trim()) { setMsg("新发现要写一句标题"); return; }
    setMsg("");
    const body = { kind: "card", temp: true, ...(isNew ? { new_find: true } : { checkpoint: cp }), ...(strict ? {} : { label: label.trim() }) };
    try { const r = await api.research.mark(code, s.id, body); onAdded(r?.id); } catch (e) { setMsg(`没加上 · ${e.message || "请重试"}`); }
  };
  const esc = (e) => { if (e.key === "Escape") { e.preventDefault(); onClose(); } else if (e.key === "Enter") { e.preventDefault(); add(); } };
  return (
    <section className="pnl pad mt8" aria-label="临时加卡">
      <div className="row g8">
        <select aria-label="临时卡挂点" autoFocus value={cp} onChange={(e) => setCp(e.target.value)} onKeyDown={esc}>
          <option value="">选检查点…</option>
          {free.map((c) => <option key={c} value={c}>{c}</option>)}
          <option value="new">新发现（不挂检查点）</option>
        </select>
        {!strict && <input aria-label="临时卡标题" maxLength={64} value={label} placeholder={isNew ? "一句话写新发现" : "题卡标题（可空，默认检查点）"}
          onChange={(e) => setLabel(e.target.value)} onKeyDown={esc} />}
        <button type="button" className="u-btn pri sm" onClick={add}>加卡</button>
        <button type="button" className="u-btn sm" onClick={onClose}>取消</button>
      </div>
      {strict && <div className="sub mt6">严格保护项目不记卡片文字，只挂检查点或标新发现。</div>}
      {msg && <div className="sub" role="alert">{msg}</div>}
    </section>
  );
}

function Wrap({ code, s, onDone }) {
  const [w, err, load] = useLoad(() => api.research.wrapView(code, s.id), [code, s.id]);
  const [recv, setRecv] = useState(null), [drop, setDrop] = useState({}), [msg, setMsg] = useState("");
  const opened = useRef(0);   // 六期 F.11（#1844）：打开收尾一屏的时刻，完成时报用时（只报毫秒数）
  useEffect(() => { if (w) { setRecv(w.receivables.map((r) => ({ ...r }))); opened.current = Date.now(); } }, [w]);
  if (err) return <LoadFail what="收尾" onRetry={load} />;
  if (!w || !recv) return <Loading what="收尾" />;
  const done = async () => {
    if (!(await askConfirm({ title: "完成收尾？", risk: "应收进回收台账、没问完的转追问、速记锁定（之后只能追加更正）；完成后不能撤销。", okText: "完成收尾" }))) return;
    setMsg("");
    try {
      const elapsed = opened.current ? Math.min(3600000, Math.max(0, Date.now() - opened.current)) : null;
      await api.research.wrap(code, s.id, {
        receivables: recv.map((r) => ({ name: r.name, due_on: r.due_on || null })),
        unasked: w.unasked.map((u) => ({ item_id: u.item_id, drop: !!drop[u.item_id] })), elapsed_ms: elapsed });
      if (elapsed != null) track("/project/:code/onsite/wrap", "main", elapsed);
      onDone();
    } catch (e) { setMsg(`没保存上 · ${e.message || "请重试"}`); }
  };
  return (
    <section className="pnl pad mt8" aria-label="收尾">
      <h3 className="h3">收尾 · 一屏三块</h3>
      <h4>① 应收 · {recv.length} 份</h4>
      {recv.length ? (
        <div className="tbl-wrap">
          <table className="tbl"><thead><tr><th>资料</th><th>检查点</th><th>截止</th></tr></thead>
            <tbody>{recv.map((r, i) => (
              <tr key={r.source}><td>{r.name}</td><td className="mono">{r.checkpoint || "—"}</td>
                <td><input type="date" aria-label={`${r.name} 截止`} value={r.due_on || ""}
                  onChange={(e) => setRecv(recv.map((x, j) => (j === i ? { ...x, due_on: e.target.value } : x)))} /></td></tr>))}
            </tbody></table>
        </div>) : <div className="sub">本场没有证据线索和需补证的题卡。</div>}
      <h4>② 没问完 · {w.unasked.length} 题 → {w.next_session ? `本部门下一场（场次 ${w.next_session}）会前` : "书面追问表"}</h4>
      {w.unasked.length ? <ul className="lst">{w.unasked.map((u) => (
        <li key={u.item_id}><label className="row"><input type="checkbox" checked={!drop[u.item_id]} onChange={(e) => setDrop({ ...drop, [u.item_id]: !e.target.checked })} />
          {u.label || u.checkpoint}</label>{drop[u.item_id] && <span className="sub">不再问</span>}</li>))}</ul>
        : <div className="sub">提纲都问到了。</div>}
      <h4>③ 要点</h4>
      <div className="sub">{w.points_hint}</div>
      {msg && <div className="sub" role="alert">{msg}</div>}
      <div className="row mt8"><button type="button" className="u-btn pri" onClick={done}>完成收尾</button></div>
    </section>
  );
}

function SessionView({ code, sid, checkpoints, onChange, tier }) {
  const [s, err, load, setS] = useLoad(() => api.research.session(code, sid), [code, sid]);
  const [seg, setSeg] = useState("");
  const [cardFail, setCardFail] = useState(null);   // issue 2194：{ msg, retry } 题卡结论没保存上
  const sRef = useRef(s);
  sRef.current = s;   // 回滚点取提交时的当前值（重试时闭包里的 s 可能已旧）
  const [wrap, setWrap] = useState(false);
  const [hints, setHints] = useState(true);
  const [curId, setCurId] = useState(null), [adding, setAdding] = useState(false);
  usePrintPart("dept", s?.dept || "");   // issue 1785（F.8）：打印页眉印本场部门
  const user = useAuth()?.user;
  // 总成附录 F.6（issue 1732）：本人是进行中场次的主问或记录人时通知自动勿扰
  const duty = !!s && (s.status === "live" || s.status === "wrap_pending") && !!user?.username && [s.lead, s.scribe].includes(user.username);
  useEffect(() => { if (s) setOnDuty(`${code}:${s.id}`, duty); }, [code, s, duty]);
  const sidKey = s ? `${code}:${s.id}` : "";
  useEffect(() => () => { if (sidKey) setOnDuty(sidKey, false); }, [sidKey]);   // 离开场次页即撤销值守
  if (err) return <LoadFail what="场次" onRetry={load} />;
  if (!s) return <Loading what="场次" />;
  const segs = segmentsOf(s.kind);
  const cur = segs.some(([k]) => k === seg) ? seg : (s.status === "planned" ? segs[0][0] : segs[segs.length - 1][0]);
  const reload = () => { load(); onChange(); };
  const step = async (k) => { try { await api.research.step(code, s.id, k); reload(); } catch { reload(); } };
  const live = s.status === "live" || s.status === "wrap_pending";
  const notes = s.items.filter((i) => i.kind === "note"), cards = s.items.filter((i) => i.kind === "card");
  const card = cards.find((c) => c.id === curId) || cards.find((c) => !c.key) || cards[0] || null;
  // issue 2194（总成 2.7）：证实 / 推翻 / 部分 / 需补证 乐观更新——题卡先亮，失败回滚并给“没保存上 · 原因 · 重试”
  const markCard = (c, k) => {
    const body = c.temp || c.new_find ? { kind: "card", item_id: c.id, result: k } : { kind: "card", checkpoint: c.checkpoint, result: k, label: c.label };
    setCardFail(null);
    return optimistic({
      prev: sRef.current, set: setS, page: `/project/${code}/n2-run`, action: "card.mark",
      apply: (x) => ({ ...x, items: x.items.map((i) => (i.id === c.id ? { ...i, key: k } : i)) }),
      commit: async () => { await api.research.mark(code, s.id, body); },
    }).then((r) => { if (r.ok) load(); else setCardFail({ msg: r.message, retry: () => markCard(c, k) }); });
  };
  const onRec = (a) => {
    if (a.mark && card) markCard(card, a.mark);
    else if (a.move && cards.length) {
      const i = Math.max(0, cards.indexOf(card));
      setCurId(cards[Math.min(cards.length - 1, Math.max(0, i + a.move))].id);
    } else if (a.add && s.kind === "interview") setAdding(true);
  };
  return (
    <section className="pnl pad" aria-label={`场次 ${s.seq}`}>
      <div className="row">
        <h2 className="h2">场次 {s.seq} · {s.kind_name} · {s.dept || "—"}</h2>
        <StatusChip tone={s.status === "confirmed" ? "ok" : s.status === "points_pending" || s.status === "wrap_pending" ? "warn" : "muted"}>{s.status_name}</StatusChip>
        <span className="sub">{s.day || ""}{s.lead ? ` · 主问 ${s.lead}` : ""}{s.scribe ? ` · 记录 ${s.scribe}` : ""}</span>
        <span className="u-seg" role="tablist" aria-label="场次分段">
          {segs.map(([k, n]) => <button key={k} type="button" role="tab" aria-selected={cur === k} className={cur === k ? "on" : ""} onClick={() => setSeg(k)}>{n}</button>)}
        </span>
      </div>
      {cur === "pre" && <Pre code={code} s={s} strict={tier === "strict"} onSubmitted={reload} />}
      {cur === "in" && (
        <>
          <div className="row mt8">
            {s.status === "planned" && <button type="button" className="u-btn pri sm" onClick={() => step("start")}>开始本场</button>}
            {s.status === "live" && <button type="button" className="u-btn sm" onClick={() => step("end")}>会上结束</button>}
            {live && <button type="button" className="u-btn sm" aria-pressed={wrap} onClick={() => setWrap(!wrap)} title="Ctrl+Enter">收尾</button>}
          </div>
          {!live && s.status !== "planned" && <div className="sub mt8">场次已收尾，速记已锁定，只能追加更正。</div>}
          {/* 总成附录 F.8（issue 1785）：记录台三栏——题卡 / 速记框 / Agent 提示栏，1366 宽下同时可见，提示栏可收起 */}
          <div className={"rec3" + (s.kind !== "interview" ? " noside" : hints ? "" : " fold")} aria-label="记录台">
          <div className="rec3-c">
          {cards.length > 0 ? (
            <section aria-label="题卡">
              <ul className="lst">{cards.map((c) => (
                <li key={c.id} className="row" aria-current={c === card ? "true" : undefined}>
                  <button type="button" className="btn-plain" title="设为当前题卡（W / S 切换）" onClick={() => setCurId(c.id)}>
                    {c === card ? <b>{c.label || c.checkpoint}</b> : (c.label || c.checkpoint)}</button>
                  {c.temp && <StatusChip tone="warn">临时</StatusChip>}
                  {c.new_find && <StatusChip tone="info">新发现</StatusChip>}
                  {CARD_KEYS.map(([k, n]) => <button key={k} type="button" className={"u-btn sm" + (c.key === k ? " pri" : "")} disabled={!live} aria-pressed={c.key === k}
                    onClick={() => markCard(c, k)}>{n}</button>)}
                </li>))}</ul>
              <SaveFail msg={cardFail?.msg} onRetry={cardFail?.retry} />
            </section>) : <div className="sub">本场没有题卡。</div>}
          {live && s.kind === "interview" && (adding
            ? <AddCard code={code} s={s} checkpoints={checkpoints} strict={tier === "strict"} onClose={() => setAdding(false)}
              onAdded={(id) => { setAdding(false); if (id) setCurId(id); load(); }} />
            : <button type="button" className="u-btn sm mt8" title="A" onClick={() => setAdding(true)}>+ 临时加卡</button>)}
          </div>
          <div className="rec3-c">
          {s.kind === "interview" && s.status === "live" && <CoFillEntry code={code} session={s} live onSubmitted={reload} />}
          {s.kind === "interview" && live && <NoteBox code={code} s={s} card={card} checkpoints={checkpoints} onAdded={load} />}
          {notes.length > 0 && (
            <ul className="lst mt8" aria-label="速记列表">{notes.map((n) => (
              <li key={n.id} className="row" data-note={n.seq}>
                <StatusChip tone="info">{n.name}</StatusChip>
                <span>{n.key === "lead" ? n.lead_name : n.text}{n.to_dept ? ` → ${n.to_dept}` : ""}</span>
                <AnchorChip code={code} s={s} item={n} checkpoints={checkpoints} locked={n.locked} onChange={load} />
              </li>))}</ul>)}
          {s.kind === "interview" && !notes.length && live && <div className="sub mt8">还没有速记。写一句，按 1～5 归类；Agent 自动挂检查点，点检查点可改。</div>}
          </div>
          {s.kind === "interview" && <AgentHints open={hints} onToggle={() => setHints(!hints)} strict={tier === "strict"} live={live} />}
          </div>
          {live && wrap && <Wrap code={code} s={s} onDone={() => { setWrap(false); reload(); }} />}
        </>
      )}
      <WrapHotkey on={live} onWrap={() => setWrap(true)} />
      <RecHotkeys on={live && cur === "in" && !adding} onKey={onRec} />
    </section>
  );
}

// 总成 5.12.8 / 附录 F.8（issue 1785）：场次会上右侧 Agent 提示栏。只在顾问笔记本显示、离线不可用、严格保护项目关闭；
// 只出建议，不写记录、不改状态（采纳的追问由顾问自己记到卡上）。可收起，收起后速记框变宽。
function AgentHints({ open, onToggle, strict, live }) {
  const ms = useModelStatus();
  const offline = typeof navigator !== "undefined" && navigator.onLine === false;
  const state = strict ? "严格保护项目关闭 Agent 提示栏。"
    : offline ? "离线时不可用；联网后自动恢复。"
      : ms.unavailable ? downText(ms.queued)
        : live ? "调研访谈 Agent 按受访人刚说的内容提示追问；只出建议，不写记录、不改状态，采纳的追问自己记到卡上。"
          : "场次进行中才给追问提示。";
  return (
    <aside className="rec3-c rec3-hint" aria-label="Agent 提示栏">
      <div className="row">
        {open && <b>Agent 提示</b>}
        <button type="button" className="u-btn sm" aria-expanded={open} onClick={onToggle} title={open ? "收起提示栏" : "展开提示栏"}>{open ? "收起" : "提示"}</button>
      </div>
      {open && <div className="sub mt8" role="status">{state}</div>}
    </aside>
  );
}

// issue 1867（F.5）：记录台键位，只在本场进行中、焦点不在输入框时生效；收尾后（!live）整组卸载即锁定
function RecHotkeys({ on, onKey }) {
  const ref = useRef(onKey);
  ref.current = onKey;
  useEffect(() => {
    if (!on) return undefined;
    const k = (e) => {
      if (typing(e.target) || document.querySelector(".cf-layer")) return;
      const a = recKey(e);
      if (a && !a.transfer) { e.preventDefault(); ref.current(a); }
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [on]);
  return null;
}

function WrapHotkey({ on, onWrap }) {
  useEffect(() => {
    if (!on) return undefined;
    const k = (e) => { if (e.ctrlKey && e.key === "Enter") { e.preventDefault(); onWrap(); } };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [on, onWrap]);
  return null;
}

// 场次页签（5.13.3）：左场次列表按日期 / 部门分组，每行类型标识、部门、角色层、状态与两个角标；右选中场次两段。
// ?kind=tech 来自旧“验证”路由，只看技术验证；?view=fill 陪填问卷，?view=points 收工确认
// 总成附录 F.12 第 3 条（issue 1769）：v3.5 前旧访谈纪要原样只读；调研段内每份可点一次“从旧纪要整理要点”，
// 后端经网关排队出待确认要点进收工确认，用过即隐藏；不自动拆要点。
function LegacyNotes({ code, lg, onDone }) {
  const [busy, setBusy] = useState(""), [msg, setMsg] = useState("");
  const run = async (ev) => {
    setBusy(ev); setMsg("");
    try { const r = await api.research.legacyPoints(code, ev); onDone(r?.session?.id); }
    catch (e) { setMsg(e?.message || "提交失败"); }
    finally { setBusy(""); }
  };
  return (
    <div className="mt8" role="region" aria-label={lg.label}>
      <div className="cap">{lg.label}（只读）</div>
      <ul className="lst">
        {lg.items.map((x) => (
          <li key={x.code}>
            <span className="u-chip">{lg.label}</span>{" "}
            <b>{x.code}</b> {x.title} · {x.role || "—"}{x.day ? ` · ${x.day}` : ""}
            <details><summary className="sub">看原文（{x.chars} 字）</summary><div className="ev-text">{x.content}</div></details>
            {x.used_session ? <button type="button" className="btn-plain" onClick={() => onDone(x.used_session)}>已整理 → 收工确认</button>
              : lg.can_points && <button type="button" className="u-btn sm" disabled={!!busy} onClick={() => run(x.code)}>{busy === x.code ? "排队中…" : "从旧纪要整理要点"}</button>}
          </li>))}
      </ul>
      {lg.can_points && <div className="sub">每份只能整理一次，要点由调研访谈 Agent 出草稿，进收工确认逐条认 / 改 / 删。</div>}
      {msg && <div className="sub" role="alert">{msg}</div>}
    </div>
  );
}

export function SessionsTab({ code, tier }) {
  const [params, setParams] = useSearchParams();
  const [d, err, load] = useLoad(() => api.research.sessions(code), [code]);
  const [mx] = useLoad(() => api.research.matrix(code).then((m) => m.rows.map((r) => r.checkpoint)).catch(() => []), [code]);
  const [by, setBy] = useState("date");
  const sid = Number(params.get("s")) || null;
  const view = params.get("view");
  const kind = KIND_BADGE[params.get("kind")] ? params.get("kind") : "";
  const go = (patch) => setParams((cur) => { const n = new URLSearchParams(cur); for (const [k, v] of Object.entries(patch)) { if (v == null) n.delete(k); else n.set(k, String(v)); } return n; });
  if (err) return <LoadFail what="场次" onRetry={load} />;
  if (!d) return <Loading what="场次" />;
  if (view === "fill") return <Survey code={code} tier={tier} />;
  const lg = d.legacy?.items?.length ? d.legacy : null;
  const legacyDone = (mid) => { load(); if (mid) go({ s: mid, view: "points" }); };
  if (!d.sessions.length && !lg) return <EmptyState title="还没有场次">在 调研准备 › 日程 排访谈、观察或技术验证后，场次出现在这里作为记录入口。</EmptyState>;
  const pick = d.sessions.find((x) => x.id === sid) || null;
  const groups = groupSessions(d.sessions, by, kind);
  return (
    <div className="row" aria-label="场次页签">
      <div className="pnl pad">
        <div className="row g14 mb8">
          <b>场次</b>
          <span className="u-seg" role="group" aria-label="场次分组">
            {[["date", "按日期"], ["dept", "按部门"]].map(([k, n]) => (
              <button key={k} type="button" className={by === k ? "on" : ""} aria-pressed={by === k} onClick={() => setBy(k)}>{n}</button>))}
          </span>
        </div>
        {kind && <div className="sub mb8">只看{KIND_BADGE[kind].name} · <button type="button" className="btn-plain" onClick={() => go({ kind: null })}>看全部</button></div>}
        <div aria-label="场次卡">
          {groups.map((g) => (
            <div key={g.key} role="group" aria-label={g.label}>
              <div className="cap mt6">{g.label}</div>
              <ul className="lst">
                {g.items.map((s) => (
                  <li key={s.id} aria-current={pick?.id === s.id ? "true" : undefined}>
                    <span className={`u-chip ${KIND_BADGE[s.kind]?.tone || ""}`}>{KIND_BADGE[s.kind]?.name || s.kind_name}</span>{" "}
                    <button type="button" className="btn-plain" onClick={() => go({ s: s.id, view: null })}>
                      场次 {s.seq} · {by === "dept" ? s.day || "未定日期" : s.dept || "—"}{s.role_layer ? ` · ${s.role_layer}` : ""}
                    </button>
                    <StatusChip tone={s.status === "confirmed" ? "ok" : s.status === "cancelled" ? "muted" : "warn"}>{s.status_name}</StatusChip>
                    {s.points_pending > 0 && <button type="button" className="u-btn sm" onClick={() => go({ s: s.id, view: "points" })}><span className="dot a" /> 要点待确认 {s.points_pending}</button>}
                    {s.receivables > 0 && <RelLink to={`${base(code)}/n2-run?tab=collect&src=${sessionSrc(s.seq)}`}><span className="dot c" /> 应收 {s.receivables}</RelLink>}
                  </li>))}
              </ul>
            </div>))}
        </div>
        <div className="sub mt8"><button type="button" className="btn-plain" onClick={() => go({ view: "fill" })}>陪填问卷（客户没自评时，全屏逐题）</button></div>
        {lg && <LegacyNotes code={code} lg={lg} onDone={legacyDone} />}
      </div>
      <div className="f1">
        {view === "points" ? <DayConfirm code={code} session={sid} onChange={load} />
          : pick ? <SessionView key={pick.id} code={code} sid={pick.id} checkpoints={mx || []} onChange={load} tier={tier} />
            : <div className="pnl pad sub">选一场开始记录；“要点待确认 N”进收工确认，“应收 N”进回收台账。</div>}
      </div>
    </div>
  );
}

// 页头动作（v10 ACTS.onsite，三个页签都在）：导出填写表 = 资料清单填写表（Excel，带隐藏编号）；催办逾期 = 起草催收（审后在回收页签登记已发）；
// 打开离线记录页 = 去场次页签，按场下载离线记录表（导入只在回收页签）
export function OnsiteActs({ code, onTab }) {
  const [msg, setMsg] = useState({});
  const run = (fn, ok) => Promise.resolve().then(fn).then(() => setMsg({ ok })).catch((e) => setMsg({ err: e?.message || "没有完成，请重试" }));
  return (
    <div className="row g8 mb8" aria-label="现场调研动作">
      <button type="button" className="u-btn sm" onClick={() => run(() => api.clientMaterialsXlsx(code), "已下载资料清单填写表（Excel，带隐藏编号），导回在回收页签")}>导出填写表</button>
      <button type="button" className="u-btn sm" onClick={() => run(() => api.chaseMaterials(code), "已起草逾期催收，到回收页签审过后登记已发（平台不外发）")}>催办逾期</button>
      <button type="button" className="u-btn sm" title="离线记录表按场次下载，填好后在回收页签导入" onClick={() => onTab("sess")}>打开离线记录页</button>
      {msg.ok && <span className="sub ok-msg" role="status">{msg.ok}</span>}
      {msg.err && <span className="err sub" role="alert">{msg.err}</span>}
    </div>
  );
}

// 总览 · 场次完成（v10 p59OvSess）：按日期列各场，已回录（已确认）计数；改期在调研准备 › 日程
export function SessionsDone({ code }) {
  const [d, err, load] = useLoad(() => api.research.sessions(code), [code]);
  const list = d?.sessions || [];
  const done = list.filter((x) => x.status === "confirmed").length;
  const groups = groupSessions(list, "date");
  return (
    <section className="pnl pad f1 mw0" aria-label="场次完成">
      <div className="row"><h2 className="h2">场次完成</h2>{d && <span className="sub">{done} / {list.length} 已回录</span>}</div>
      {err ? <LoadFail what="场次" onRetry={load} /> : !d ? <Loading what="场次" /> : !list.length ? <div className="sub">还没有场次。</div> : (
        <ul className="lst">{groups.map((g) => (
          <li key={g.key}><span className="mono">{g.label}</span> {g.items.map((x) => `场次 ${x.seq}${x.dept ? ` ${x.dept}` : ""}${x.status === "confirmed" ? "" : `（${x.status_name || "未回录"}）`}`).join(" · ")}</li>))}
        </ul>)}
      <div className="sub mt6">场次改期在 <RelLink to={`${base(code)}/n2-prep?tab=cal`}>调研准备 › 日程</RelLink>；逐场详情看 <RelLink to={`${base(code)}/n2-run?tab=sess`}>场次</RelLink>。</div>
    </section>
  );
}

// 总览 · 今日收工确认（v10 p59Shut）：表 标签 | 要点 | 检查点 | 认 / 改 / 删，全部认（N）；矛盾的去场次收工确认并排处理；认过的进事实清单草稿
export function ShutConfirm({ code, d, onChange }) {
  const [edit, setEdit] = useState(null), [text, setText] = useState(""), [msg, setMsg] = useState("");
  const navigate = useNavigate();
  const run = async (fn) => { setMsg(""); try { await fn(); onChange(); } catch (e) { setMsg(`没保存上 · ${e?.message || "请重试"}`); } };
  const act = (p, body) => run(() => api.research.point(code, p.id, { rev: p.rev, ...body }));
  const rows = (d?.groups || []).flatMap((g) => g.points.map((p) => ({ ...p, cp: g.checkpoint })));
  return (
    <section className="pnl pad f1 mw0" aria-label="今日收工确认">
      <div className="row"><h2 className="h2">今日收工确认</h2><span className="sub">要点待确认 {d?.pending ?? "—"}</span></div>
      {msg && <div className="sub" role="alert">{msg}</div>}
      {!d ? <div className="sub">收尾后程序把速记整理成要点，整理完会出现在这里。</div> : !rows.length ? <div className="sub">今天没有待确认的要点。</div> : (
        <div className="tbl-wrap">
          <table className="tbl" aria-label="今日要点">
            <thead><tr><th align="left">标签</th><th align="left">要点</th><th align="left">检查点</th><th /></tr></thead>
            <tbody>{rows.map((p) => (
              <tr key={p.id}>
                <td><StatusChip tone={p.evidence_state === "conflict" ? "danger" : p.evidence_state === "said" ? "info" : "ok"}>{p.evidence_state_name}</StatusChip></td>
                <td>{edit === p.id ? <input aria-label="改要点" maxLength={80} value={text} onChange={(e) => setText(e.target.value)} /> : p.statement}</td>
                <td className="mono">{p.cp || "未挂点"}</td>
                <td>{p.evidence_state === "conflict"
                  ? <button type="button" className="u-btn sm" title="矛盾要点在场次收工确认里并排处理" onClick={() => navigate(`${base(code)}/n2-run?tab=sess&view=points`)}>去确认</button>
                  : edit === p.id
                    ? <><button type="button" className="u-btn pri sm" disabled={!text.trim()} onClick={() => { setEdit(null); act(p, { action: "edit", statement: text }); }}>改并认</button>
                      <button type="button" className="u-btn sm" onClick={() => setEdit(null)}>取消</button></>
                    : <><button type="button" className="u-btn pri sm" onClick={() => act(p, { action: "confirm" })}>认</button>
                      <button type="button" className="u-btn sm" onClick={() => { setEdit(p.id); setText(p.statement); }}>改</button>
                      <button type="button" className="u-btn sm" onClick={() => act(p, { action: "delete" })}>删</button></>}</td>
              </tr>))}
            </tbody>
          </table>
        </div>)}
      <div className="row mt8">
        {d?.pending > 0 && <button type="button" className="u-btn pri sm" title="只认高把握的要点" onClick={() => run(() => api.research.confirmAll(code, null))}>全部认（{d.pending}）</button>}
        <span className="sub">认过的进事实清单草稿 · <RelLink to={`${base(code)}/n3-report?part=facts`}>中期材料 › 事实清单</RelLink></span>
      </div>
    </section>
  );
}

// 总览：待你处理（收工确认、逾期催办）+ 主图取证矩阵 + 场次完成 / 今日收工确认 + 右侧今日进度摘要
export function ResearchOverview({ code }) {
  const [d, , load] = useLoad(() => api.research.points(code, null, "draft").catch(() => null), [code]);
  const navigate = useNavigate();
  const b = `${base(code)}/n2-run`;
  return (
    <>
      <div className="pnl pad row g8" role="note" aria-label="待你处理">
        <span>今日要点待确认 {d?.pending ?? 0}</span>
        <RelLink to={`${b}?tab=sess&view=points`}>去确认</RelLink>
        <span className="sub">|</span>
        <span>回收逾期的资料</span>
        <button type="button" className="u-btn sm" title="到回收台账逾期行逐条生成通知文本（平台不外发）" onClick={() => navigate(`${b}?tab=collect&v=ledger&f=over`)}>生成催办文本</button>
        <span className="f1" />
        <RelLink to={`${b}?tab=collect`}>回收页签</RelLink>
      </div>
      <div className="row mt8">
        <div className="f1"><EvidenceMatrix code={code} /></div>
        <DailySummaryCard code={code} />
      </div>
      <div className="row g14 mt8">
        <SessionsDone code={code} />
        <ShutConfirm code={code} d={d} onChange={load} />
      </div>
    </>
  );
}
