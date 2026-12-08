import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { NoPermission, hasRole, isKnowledge, useAuth } from "../auth.jsx";
import { api } from "../api.js";
import { Loading, TopBar } from "../components/common.jsx";

// 六期 A138 缺口与补齐（#990，54-v4 知识中心 › 缺口与补齐；规格 #952 第三节）：
// 顶部四数（未补缺口 · 卡在人身上 · 本周补齐 · 平均补齐时长，负责人 12-08 定）+ 产品 / 行业 / 地区筛选整页联动；
// 流向图（缺口池 → Agent 自动补 / 卡在人身上 → 审核发布中 → 本周补齐）与可写率累积线（实线已发生、虚线按当前补齐速度预计）；
// “卡在人身上”清单按 紧迫度 ÷ 预估工时 排序，写明补完解锁几章或离解锁还差几项，“去处理”进我的任务。
// 待挂载池、本体变更、知识审批不单设页，是本页的类别筛选（?kind=pool / onto / rev，旧入口改道到这里）；
// 健康总览点格跳本页并只显示该格（?cell=产品:域）。数据只取 /api/kb/gaps/board 与 /api/kb/health/link-pool。
export const GAP_KINDS = [
  { id: "", label: "卡在人身上" },
  { id: "pool", label: "待挂载池" },
  { id: "onto", label: "本体变更" },
  { id: "rev", label: "知识审批" },
];
const REVIEW_FIX = new Set(["来源确认", "手动下载"]);
const FILTERS = [["product", "产品"], ["industry", "行业"], ["region", "地区"]];

export function canSeeGaps(user) {
  return isKnowledge(user) || hasRole(user, "project_lead");
}

export function unlockText(r) {
  if (r.remaining > 0) return `离解锁还差 ${r.remaining} 项`;
  return r.chapters > 0 ? `补完解锁 ${r.chapters} 章` : "补完即重算格子";
}

function Kpis({ k }) {
  const cells = [
    ["未补缺口", k.open, undefined],
    ["卡在人身上", k.human, "var(--amber)"],
    ["本周补齐", k.done_week, "var(--ok)"],
    ["平均补齐时长", k.avg_days == null ? "—" : `${k.avg_days} 天`, undefined],
  ];
  return (
    <div className="kpis" aria-label="缺口四数">
      {cells.map(([label, v, color]) => (
        <div key={label} className="pnl pad">
          <div className="kpi-v" style={color ? { color } : undefined}>{v}</div>
          <div className="sub">{label}</div>
        </div>
      ))}
    </div>
  );
}

function Flow({ f }) {
  return (
    <section className="pnl pad" aria-label="缺口流向">
      <b>缺口去哪了</b> <span className="sub">— 多数自动补，琥珀色才要人</span>
      <svg viewBox="0 0 760 200" role="img" aria-label={`缺口池 ${f.pool}，自动补 ${f.agent}，卡在人身上 ${f.human}，审核发布中 ${f.review}，本周补齐 ${f.done_week}`}
        style={{ width: "100%", height: "auto", marginTop: 8 }}>
        <path d="M150,70 C200,70 200,60 250,60" stroke="var(--cyan)" strokeOpacity=".35" strokeWidth="34" fill="none" />
        <path d="M150,100 C200,100 200,150 250,150" stroke="var(--amber)" strokeOpacity=".35" strokeWidth="20" fill="none" />
        <path d="M420,60 L480,60" stroke="var(--cyan)" strokeOpacity=".35" strokeWidth="16" fill="none" />
        <path d="M420,150 C450,150 450,80 480,80" stroke="var(--amber)" strokeOpacity=".25" strokeWidth="8" fill="none" />
        <path d="M630,70 L660,70" stroke="var(--ok)" strokeOpacity=".4" strokeWidth="18" fill="none" />
        <rect x="10" y="40" width="140" height="90" rx="8" fill="var(--s3)" stroke="var(--ln2)" />
        <text x="22" y="66" fill="var(--tx2)" fontSize="13">缺口池</text>
        <text x="22" y="104" fill="var(--tx)" fontSize="24" fontWeight="700">{f.pool}</text>
        <rect x="250" y="30" width="170" height="64" rx="8" fill="var(--cyan-d)" stroke="var(--cyan)" />
        <text x="262" y="54" fill="var(--tx2)" fontSize="13">Agent 自动补</text>
        <text x="262" y="82" fill="var(--cyan)" fontSize="22" fontWeight="700">{f.agent}</text>
        <text x="306" y="82" fill="var(--tx3)" fontSize="12">采集 {f.collecting} · 其他 {f.other}</text>
        <rect x="250" y="118" width="170" height="64" rx="8" fill="var(--amber-d)" stroke="var(--amber)" />
        <text x="262" y="142" fill="var(--tx2)" fontSize="13">卡在人身上</text>
        <text x="262" y="170" fill="var(--amber)" fontSize="22" fontWeight="700">{f.human}</text>
        <text x="306" y="170" fill="var(--tx3)" fontSize="12">↓ 见下方清单</text>
        <rect x="480" y="40" width="150" height="64" rx="8" fill="var(--s3)" stroke="var(--ln2)" />
        <text x="492" y="64" fill="var(--tx2)" fontSize="13">审核发布中</text>
        <text x="492" y="92" fill="var(--tx)" fontSize="22" fontWeight="700">{f.review}</text>
        <rect x="660" y="40" width="92" height="64" rx="8" fill="var(--ok-d)" stroke="var(--ok)" />
        <text x="672" y="64" fill="var(--tx2)" fontSize="13">本周补齐</text>
        <text x="672" y="92" fill="var(--ok)" fontSize="22" fontWeight="700">{f.done_week}</text>
      </svg>
    </section>
  );
}

// 可写率累积线：实线 = 已发生（快照），虚线 = 按当前补齐速度预计到验收线；数据不足时只说明，不画虚线
export function trendGeometry(trend, w = 440, h = 150) {
  const pts = (trend?.points || []).filter((p) => p.rate != null);
  const target = trend?.target ?? 70;
  const y = (v) => +(h - 10 - (Math.max(0, Math.min(100, v)) / 100) * (h - 20)).toFixed(1);
  const span = trend?.eta ? w * 0.62 : w - 20;
  const x = (i) => +(20 + (pts.length > 1 ? (i / (pts.length - 1)) * (span - 20) : 0)).toFixed(1);
  const solid = pts.map((p, i) => `${x(i)},${y(p.rate)}`).join(" ");
  const last = pts.length ? [x(pts.length - 1), y(pts[pts.length - 1].rate)] : null;
  const dashed = last && trend?.eta ? `${last[0]},${last[1]} ${w - 20},${y(target)}` : "";
  return { solid, dashed, last, targetY: y(target), target, rate: pts.length ? pts[pts.length - 1].rate : null };
}

function Trend({ trend }) {
  const g = trendGeometry(trend);
  return (
    <section className="pnl pad" aria-label="可写率趋势">
      <b>可写率</b> <span className="sub">— 实线已发生，虚线按当前补齐速度预计；验收线 {g.target}%{trend?.eta ? `，预计 ${trend.eta} 达标` : ""}</span>
      {g.last ? (
        <svg viewBox="0 0 440 170" role="img" aria-label="可写率累积线" style={{ width: "100%", height: "auto", marginTop: 8 }}>
          <line x1="20" y1={g.targetY} x2="430" y2={g.targetY} stroke="var(--tx3)" strokeDasharray="3 4" />
          <text x="330" y={g.targetY - 6} fill="var(--tx3)" fontSize="12">验收线 {g.target}%</text>
          <polyline points={g.solid} fill="none" stroke="var(--cyan)" strokeWidth="2.5" />
          {g.dashed && <polyline data-testid="eta-line" points={g.dashed} fill="none" stroke="var(--cyan)" strokeWidth="2" strokeDasharray="5 4" opacity=".6" />}
          <circle cx={g.last[0]} cy={g.last[1]} r="4" fill="var(--cyan)" />
          <text x={g.last[0] - 14} y={g.last[1] - 10} fill="var(--tx)" fontSize="13">{g.rate}%</text>
          <text x="20" y="166" fill="var(--tx3)" fontSize="12">{(trend.points[0]?.date || "").slice(5)}</text>
          <text x={g.last[0] - 14} y="166" fill="var(--tx3)" fontSize="12">今天</text>
        </svg>
      ) : <div className="sub" style={{ marginTop: 8 }}>每日快照还不够，暂无趋势。</div>}
    </section>
  );
}

function GapRows({ rows }) {
  if (!rows.length) return <div className="sub">当前筛选下没有卡在人身上的缺口。</div>;
  return (
    <div style={{ overflowX: "auto" }}>
      <table className="tbl" aria-label="卡在人身上">
        <thead><tr><th>格子（产品 × 控制域）</th><th>缺什么</th><th>补法</th><th>谁</th><th>卡了</th><th>为谁急</th><th>补完解锁</th><th /></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td><b>{r.cell ? r.cell.replace(":", " × ") : "—"}</b></td>
              <td>{r.what.length ? r.what.join("、") : r.key}{r.layer && <span className="sub"> · {r.layer}</span>}</td>
              <td><span className="chip c-a">{r.fix}</span></td>
              <td>{r.who}</td>
              <td style={r.waited_days >= 7 ? { color: "var(--crim)" } : undefined}>{r.waited_days} 天{r.waited_days >= 7 ? " 逾期" : ""}</td>
              <td className="sub">{r.demand ? `${r.demand} 个项目要用` : "—"}{r.need_by ? ` · ${r.need_by.slice(5)} 前` : ""}</td>
              <td>{unlockText(r)}</td>
              <td><Link to="/my-tasks">去处理</Link></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function OntoCard({ c, expert, onDone }) {
  const [objective, setObjective] = useState("");
  const [err, setErr] = useState("");
  const decide = (decision) => api.kbDecideOntologyChange(c.ref_id, decision, objective).then(onDone)
    .catch((e) => setErr(e.message || "提交失败"));
  return (
    <div className="pnl pad" style={{ marginTop: 8 }}>
      <b>{c.title}</b>
      <div className="sub">{c.reason}</div>
      <div className="sub">候选映射：{(c.mapping || []).map((m) => `${m.id}（${m.count}）`).join("、") || "—"} · 例子：{(c.titles || []).join("、")}</div>
      {expert ? (
        <div className="row" style={{ gap: 8, marginTop: 6, flexWrap: "wrap" }}>
          <input className="sm" aria-label="检查点目标" placeholder="检查点目标（认可时必填，至少 4 个字）" value={objective}
            onChange={(e) => setObjective(e.target.value)} style={{ minWidth: 260 }} />
          <button type="button" className="btn sm" onClick={() => decide("accept")}>认可</button>
          <button type="button" className="btn sm" onClick={() => decide("dismiss")}>不采纳</button>
        </div>
      ) : <div className="sub">等知识专家认可</div>}
      {err && <div role="alert" className="err">{err}</div>}
    </div>
  );
}

function PoolEntry({ e, onDone }) {
  const [pick, setPick] = useState(e.candidates[0] || "");
  const [err, setErr] = useState("");
  return (
    <tr>
      <td>{e.product}</td>
      <td>{e.title}<div className="sub mono">{e.doc_id}</div></td>
      <td>
        <select className="sm" aria-label={`挂到控制项 ${e.doc_id}`} value={pick} onChange={(ev) => setPick(ev.target.value)}>
          {e.candidates.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      </td>
      <td>
        <button type="button" className="btn sm" disabled={!pick}
          onClick={() => api.kbLinkPoolItem(e.version_id, [pick]).then(onDone).catch((x) => setErr(x.message || "提交失败"))}>挂上</button>
        {err && <div role="alert" className="err">{err}</div>}
      </td>
    </tr>
  );
}

function PoolView({ kind, expert, refresh }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [n, setN] = useState(0);
  useEffect(() => { setD(null); api.kbLinkPool().then(setD).catch(setError); }, [n]);
  const done = () => { setN((x) => x + 1); refresh(); };
  if (!d) return <Loading error={error} inline />;
  if (kind === "onto") {
    return d.cards.length ? d.cards.map((c) => <OntoCard key={c.ref_id} c={c} expert={expert} onDone={done} />)
      : <div className="sub">没有待认可的本体变更。</div>;
  }
  return (
    <>
      <div className="sub">待挂载 {d.pool.count} 条{d.pool.oldest ? ` · 最早 ${d.pool.oldest.slice(5, 10)} 进池` : ""}；规则挂不上、Agent 只给中低置信候选的条目，确认挂哪个控制项后自动出池。</div>
      {d.entries.length ? (
        <table className="tbl" aria-label="待挂载池">
          <thead><tr><th>产品</th><th>条目</th><th>挂到控制项</th><th /></tr></thead>
          <tbody>{d.entries.map((e) => <PoolEntry key={e.version_id} e={e} onDone={done} />)}</tbody>
        </table>
      ) : <div className="sub">池里没有待挂载的条目。</div>}
    </>
  );
}

export default function KbGaps() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [n, setN] = useState(0);
  const expert = hasRole(user, "knowledge_expert");
  const knowledge = isKnowledge(user);
  const kind = GAP_KINDS.some((k) => k.id === params.get("kind")) ? params.get("kind") || "" : "";
  const mine = expert && !isKnowledgeAdmin(user) && params.get("scope") !== "all";
  const q = { ...Object.fromEntries([...FILTERS.map(([k]) => k), "cell"].filter((k) => params.get(k)).map((k) => [k, params.get(k)])),
    ...(mine ? { mine: 1 } : {}) };
  const qKey = JSON.stringify(q);

  const allowed = canSeeGaps(user);
  useEffect(() => {
    if (!allowed) return;
    setD(null);
    api.kbGapBoard(JSON.parse(qKey)).then(setD).catch(setError);
  }, [qKey, n, allowed]);

  const update = useCallback((k, v) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v); else next.delete(k);
    setParams(next, { replace: true });
  }, [params, setParams]);

  if (!allowed) {
    return <NoPermission title="缺口与补齐只给业务负责人、知识管理员、知识专家">项目侧要你做的事会经“我的任务”送达。</NoPermission>;
  }
  const cell = params.get("cell");
  const rows = d ? (kind === "rev" ? d.rows.filter((r) => REVIEW_FIX.has(r.fix)) : d.rows) : [];
  const title = cell ? `${cell.replace(":", " × ")} 未关闭、卡在人身上的 ${rows.length} 个`
    : kind === "rev" ? `知识审批 ${rows.length} 个` : `${mine ? "与我相关、" : ""}卡在人身上的 ${rows.length} 个`;

  return (
    <>
      <TopBar cap="知识中心" title="缺口与补齐" />
      {!d ? <Loading error={error} /> : (
        <>
          <div className="row" style={{ gap: 10, flexWrap: "wrap", marginBottom: 8 }} aria-label="筛选">
            {FILTERS.map(([key, label]) => (
              <label key={key} className="sub">{label}{" "}
                <select className="sm" aria-label={label} value={params.get(key) || ""} onChange={(e) => update(key, e.target.value)}>
                  <option value="">全部</option>
                  {(d.options?.[`${key === "industry" ? "industries" : key + "s"}`] || []).map((o) => <option key={o} value={o}>{o}</option>)}
                </select>
              </label>
            ))}
          </div>
          <Kpis k={d.kpis} />
          <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1.6fr) minmax(0, 1fr)", gap: 12, margin: "12px 0" }}>
            <Flow f={d.flow} />
            <Trend trend={d.trend} />
          </div>
          <section className="pnl pad" aria-label="缺口清单">
            <div className="row" style={{ gap: 6, flexWrap: "wrap" }} role="tablist" aria-label="类别">
              <span className="sub">类别</span>
              {GAP_KINDS.map((k) => (
                <button key={k.id || "human"} type="button" role="tab" aria-selected={kind === k.id}
                  className={`chip ${kind === k.id ? "c-c" : ""}`} onClick={() => update("kind", k.id)}>{k.label}</button>
              ))}
              {expert && !isKnowledgeAdmin(user) && (
                <>
                  <span className="sub" style={{ marginLeft: 10 }}>范围</span>
                  <button type="button" className={`chip ${mine ? "c-c" : ""}`} aria-pressed={mine} onClick={() => update("scope", "")}>与我相关</button>
                  <button type="button" className={`chip ${!mine ? "c-c" : ""}`} aria-pressed={!mine} onClick={() => update("scope", "all")}>全部</button>
                </>
              )}
              {cell && <><span className="chip c-a">只看 {cell.replace(":", " × ")}</span><button type="button" className="btn sm" onClick={() => update("cell", "")}>清除</button></>}
            </div>
            {kind === "pool" || kind === "onto" ? (
              knowledge ? <PoolView kind={kind} expert={expert} refresh={() => setN((x) => x + 1)} />
                : <div className="sub">待挂载池与本体变更由知识管理员、知识专家处理。</div>
            ) : (
              <>
                <div style={{ margin: "8px 0" }}><b>{title}</b> <span className="sub">— 按 紧迫度 ÷ 预估工时 排序；每行写明补完解锁几章或离解锁还差几项</span></div>
                <GapRows rows={rows} />
                {kind === "rev" && knowledge && <div className="sub" style={{ marginTop: 6 }}>分歧、低置信、去标识等审核例外经“我的任务”的卡处理；<Link to="/kb/review">知识审批队列 →</Link></div>}
              </>
            )}
            <p className="sub" style={{ marginTop: 8 }}>健康总览点热力格 → 跳到本页并只显示该格；“去处理”打开我的任务里对应的任务卡。
              平台在补的 {d.flow.agent + d.flow.review} 个只给数字（界面只放人要做的事）。</p>
          </section>
        </>
      )}
    </>
  );
}

function isKnowledgeAdmin(user) {
  return hasRole(user, "knowledge_admin");
}
