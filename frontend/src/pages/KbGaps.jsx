import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { NoPermission, hasRole, isKnowledge, useAuth } from "../auth.jsx";
import { canSee } from "../visibility.js";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import { BatchBar, confirmBig, ListBar, PickAll, PickOne, useSelection } from "../components/ListTools.jsx";
import PoolEntry from "../components/PoolEntry.jsx";
import { bjDay } from "../localDate.js";
import { GAP_INTRO, GAP_KIND_TEXT, GAP_ORIGINS, GAP_REASONS, gapStatusText } from "../kbGapCopy.js";
import RelLink from "../components/RelLink.jsx";
import KbPending from "../components/KbPending.jsx";

// 六期 A138 缺口与补齐（#990，54-v4 知识中心 › 缺口与补齐；规格 #952 第三节）：
// 顶部四数（未补缺口 · 卡在人身上 · 本周补齐 · 平均补齐时长，负责人 12-08 定）+ 产品 / 行业 / 地区筛选整页联动；
// 流向图（缺口池 → Agent 自动补 / 卡在人身上 → 审核中 → 本周补齐）与可写率累积线（实线已发生、虚线按当前补齐速度预计）；
// “卡在人身上”清单按 紧迫度 ÷ 预估工时 排序，写明补完解锁几章或离解锁还差几项，“去处理”在清单内展开直接处理（#1150 D25）。
// 待挂载池、本体变更、知识审批、归档候选不单设页，是本页的类别筛选（?kind=pool / onto / rev / archive，旧入口改道到这里）；
// 健康总览点格跳本页并只显示该格（?cell=产品:域）。数据只取 /api/kb/gaps/board 与 /api/kb/health/link-pool。
export const GAP_KINDS = [
  { id: "", label: "卡在人身上" },
  { id: "pool", label: "待挂载池" },
  { id: "onto", label: "本体变更" },
  { id: "rev", label: "知识审批" },
  { id: "archive", label: "归档候选", knowledge: true },   // #1150 D24：知识管理员任务卡“归档候选”的入口
];
const REVIEW_FIX = new Set(["来源确认", "手动下载"]);
const FILTERS = [["product", "产品"], ["industry", "行业"], ["region", "地区"]];
export const GAP_VIEW_KEYS = ["product", "industry", "region", "kind", "scope", "cell", "q"];   // 六期 A200：可存成视图的地址参数

// #1907 AC-kact-11：缺口清单搜索（?q=，格子、缺什么、补法、谁）与分页（?p=，每页 GAP_PAGE 条），都写进地址、带地址打开即还原
export const GAP_PAGE = 50;   // 与批量二次确认阈值（BIG_BATCH 50）一致：一页内全选不用二次确认
export function gapSearch(rows, q) {
  const t = (q || "").trim().toLowerCase();
  if (!t) return rows;
  return rows.filter((r) => [r.cell, r.key, r.fix, r.who, r.layer, ...(r.what || [])].join(" ").toLowerCase().includes(t));
}
export function gapPage(rows, p) {
  const pages = Math.max(1, Math.ceil(rows.length / GAP_PAGE));
  const page = Math.min(Math.max(1, Number(p) || 1), pages);
  return { page, pages, rows: rows.slice((page - 1) * GAP_PAGE, page * GAP_PAGE) };
}

export function canSeeGaps(user) {   // 六期 A189：查 visibility.js 唯一可见性表
  return canSee(user, "gaps");
}

export function unlockText(r) {
  if (r.remaining > 0) return `离解锁还差 ${r.remaining} 项`;
  return r.chapters > 0 ? `补完解锁 ${r.chapters} 章` : "补完即重算格子";
}

// 六期 A192（#1435）：顶部“缺口怎么来的”三句说明 + 来源 / 原因分类标签（文案取 C26 kbGapCopy.js，悬停看说明）
function GapIntro() {
  return (
    <section className="pnl pad mb8" aria-label="缺口怎么来的">
      <b>缺口怎么来的</b>
      <ol className="gap-intro sub">
        {GAP_INTRO.map((s) => <li key={s.label}><b>{s.label}</b>：{s.text}</li>)}
      </ol>
      <div className="row g6 wrap"><span className="sub">来源</span>
        {GAP_ORIGINS.map((o) => <span key={o.id} className="u-chip c-n" title={o.text}>{o.label}</span>)}</div>
      <div className="row g6 wrap mt6"><span className="sub">原因</span>
        {GAP_REASONS.map((o) => <span key={o.id} className="u-chip c-a" title={o.text}>{o.label}</span>)}</div>
    </section>
  );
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
          <div className={color ? "kpi-v tx-c" : "kpi-v"} style={{ "--c": color }}>{v}</div>
          <div className="sub">{label}</div>
        </div>
      ))}
    </div>
  );
}

function Flow({ f }) {
  return (
    <section className="pnl pad" aria-label="缺口流向">
      <h3 className="h3">流向</h3> <span className="sub">缺口从哪来 → 卡在哪；多数自动补，琥珀色才要人</span>
      <svg viewBox="0 0 760 200" role="img" aria-label={`缺口池 ${f.pool}，自动补 ${f.agent}，卡在人身上 ${f.human}，审核中 ${f.review}，本周补齐 ${f.done_week}`}
        className="ch-main">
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
        <text x="492" y="64" fill="var(--tx2)" fontSize="13">审核中</text>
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
      <h3 className="h3">可写率累积线</h3> <span className="sub">— 实线已发生，虚线按当前补齐速度预计；验收线 {g.target}%{trend?.eta ? `，预计 ${trend.eta} 达标` : ""}</span>
      {g.last ? (
        <svg viewBox="0 0 440 170" role="img" aria-label="可写率累积线" className="ch-main">
          <line x1="20" y1={g.targetY} x2="430" y2={g.targetY} stroke="var(--tx3)" strokeDasharray="3 4" />
          <text x="330" y={g.targetY - 6} fill="var(--tx3)" fontSize="12">验收线 {g.target}%</text>
          <polyline points={g.solid} fill="none" stroke="var(--cyan)" strokeWidth="2.5" />
          {g.dashed && <polyline data-testid="eta-line" points={g.dashed} fill="none" stroke="var(--cyan)" strokeWidth="2" strokeDasharray="5 4" opacity=".6" />}
          <circle cx={g.last[0]} cy={g.last[1]} r="4" fill="var(--cyan)" />
          <text x={g.last[0] - 14} y={g.last[1] - 10} fill="var(--tx)" fontSize="13">{g.rate}%</text>
          <text x="20" y="166" fill="var(--tx3)" fontSize="12">{(trend.points[0]?.date || "").slice(5)}</text>
          <text x={g.last[0] - 14} y="166" fill="var(--tx3)" fontSize="12">今天</text>
        </svg>
      ) : <div className="sub mt8">每日快照还不够，暂无趋势。</div>}
    </section>
  );
}

// #1150 D25：清单内直接处理——来源确认（知识管理员确认 / 不采纳）、手动下载（上传原件）、
// 萃取题与征集（被派的人去投料箱回答或转给下一位）；处理完重取清单，卡在人身上的自然消失
function GapAct({ r, onDone, span = 8 }) {
  const { user } = useAuth();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [file, setFile] = useState(null);
  const [title, setTitle] = useState("");
  const [url, setUrl] = useState("");
  const admin = hasRole(user, "knowledge_admin");
  async function run(fn) {
    setBusy(true);
    setErr("");
    try {
      await fn();
      onDone();
    } catch (e) {
      setErr(e.message || "提交失败");
    } finally {
      setBusy(false);
    }
  }
  let body;
  if (r.fix === "来源确认") {
    body = admin ? (
      <div className="row g6 wrap">
        <span className="sub">来源 <span className="mono">{r.key}</span>：确认后进入采集；不采纳即关闭这条缺口。</span>
        <button type="button" className="u-btn sm" disabled={busy} onClick={() => run(() => api.kbConfirmDecide([r.id], "approve"))}>确认来源</button>
        <button type="button" className="u-btn sm" disabled={busy} onClick={() => run(() => api.kbConfirmDecide([r.id], "reject"))}>不采纳</button>
        <button type="button" className="u-btn sm" disabled={busy} onClick={() => run(() => api.kbConfirmDecide([r.id], "legal"))}>转法务</button>
      </div>
    ) : <span className="sub">等知识管理员确认来源。</span>;
  } else if (r.fix === "手动下载") {
    body = isKnowledge(user) ? (
      <div className="row g6 wrap">
        <input type="file" aria-label={`原件 ${r.id}`} accept=".pdf,.docx,.doc,.html,.htm,.txt" onChange={(e) => setFile(e.target.files?.[0] || null)} />
        <input className="inp sm" aria-label={`标题 ${r.id}`} maxLength={200} placeholder="标题（公开法规标准名）" value={title} onChange={(e) => setTitle(e.target.value)} />
        <input className="inp sm" aria-label={`下载网址 ${r.id}`} maxLength={500} placeholder="下载网址（编号类缺口必填）" value={url} onChange={(e) => setUrl(e.target.value)} />
        <button type="button" className="u-btn sm" disabled={busy || !file} onClick={() => run(() => api.kbManualUpload(r.id, file, title.trim(), url.trim()))}>上传原件</button>
      </div>
    ) : <span className="sub">等知识专家或知识管理员上传原件。</span>;
  } else if (r.who === user?.username) {
    body = (
      <div className="row g6 wrap">
        <Link className="u-btn sm" to={`/kb/intake?gap=${r.id}`}>在投料箱回答</Link>
        <button type="button" className="u-btn sm" disabled={busy} onClick={() => run(() => api.kbGapPass(r.id))}>我不熟，转给下一位</button>
      </div>
    );
  } else {
    body = <span className="sub">已派给 {r.who}，等对方回答；超时 7 天自动转给下一位。</span>;
  }
  const canDefine = admin && r.fix !== "来源确认" && r.fix !== "手动下载";
  return (
    <tr aria-label={`处理 ${r.id}`}>
      <td colSpan={span}>{body}{canDefine && <ReqDef r={r} busy={busy} run={run} />}{err && <div role="alert" className="err">{err}</div>}</td>
    </tr>
  );
}

// 六期 #1689（演示 v10 KC.reqdef）：知识管理员写清这一格要什么知识，定义后缺口转 Agent 起草
function ReqDef({ r, busy, run }) {
  const [ask, setAsk] = useState("");
  const [scoring, setScoring] = useState("new");
  return (
    <div className="row g6 wrap mt6" aria-label={`需求定义 ${r.id}`}>
      <span className="sub">需求定义：写这一格要什么知识，定义后 Agent 自动按需求采集与起草，缺口转“Agent 自动补”。</span>
      <span className="sub">挂载检查点 {r.cell ? r.cell.replace(":", " × ") : "—"}{r.layer ? ` · ${r.layer}` : ""}</span>
      <textarea className="inp" rows={3} maxLength={500} aria-label={`写法要求 ${r.id}`} value={ask} onChange={(e) => setAsk(e.target.value)}
        placeholder="例：给出改造前准备的 5 个步骤，每步对应依据条款" />
      <select className="inp sm" aria-label={`评分标准 ${r.id}`} value={scoring} onChange={(e) => setScoring(e.target.value)}>
        <option value="new">1～5 级锚定 · 新建（首版进版本与审批）</option>
        <option value="inherit">沿用上级节点</option>
      </select>
      <button type="button" className="u-btn sm pri" disabled={busy || !ask.trim()} onClick={() => run(() => api.kbGapDefine(r.id, ask.trim(), scoring))}>定义</button>
    </div>
  );
}

const ASSIGNED = new Set(["萃取题", "征集"]);

// 六期 #1689（演示 v10 batch()）：所选萃取题 / 征集卡批量转派给一位知识专家或知识管理员、批量退回（退回要一句理由）
function BatchPeople({ ids, busy, act }) {
  const [mode, setMode] = useState("");
  const [people, setPeople] = useState([]);
  const [to, setTo] = useState("");
  const [reason, setReason] = useState("");
  const openReassign = () => {
    setMode("reassign");
    api.kbGapAssignees().then((d) => { setPeople(d.people || []); setTo(d.people?.[0]?.username || ""); }).catch(() => setPeople([]));
  };
  if (!ids.length) return null;
  if (!mode) return (
    <>
      <button type="button" className="u-btn sm" disabled={busy} onClick={openReassign}>批量转派（{ids.length}）</button>
      <button type="button" className="u-btn sm" disabled={busy} onClick={() => setMode("return")}>批量退回（{ids.length}）</button>
    </>
  );
  const ok = mode === "return" ? !!reason.trim() : !!to;
  return (
    <span className="row g6 wrap" aria-label={mode === "reassign" ? "批量转派" : "批量退回"}>
      {mode === "reassign" && (
        <select className="inp sm" aria-label="转给" value={to} onChange={(e) => setTo(e.target.value)}>
          {people.map((p) => <option key={p.username} value={p.username}>{p.name} · {p.roles.join("、")}</option>)}
        </select>
      )}
      <input className="inp sm" aria-label="一句理由" maxLength={200} placeholder={mode === "return" ? "一句理由（必填）" : "一句理由"}
        value={reason} onChange={(e) => setReason(e.target.value)} />
      <button type="button" className="u-btn sm pri" disabled={busy || !ok}
        onClick={() => act(mode, { ...(mode === "reassign" ? { to } : {}), reason: reason.trim() }).then(() => setMode(""))}>
        {mode === "reassign" ? "转派" : "退回"}
      </button>
      <button type="button" className="u-btn sm ghost" onClick={() => setMode("")}>取消</button>
    </span>
  );
}

// #1790 AC-gap-03（总成 6.0“去补按缺口类型分流”、走查 C3）：依据层缺口去 知识运营 › 来源与采集 该来源那一行（页顶回跳由 RelLink 带）
export function sourcesLink(r) {
  return `/kb/sources?${new URLSearchParams({ ...(r.source ? { src: r.source } : {}), ...(r.package ? { pack: r.package } : {}), gap: String(r.id) })}`;
}

// 六期 A200：知识管理员可勾选多条“来源确认”一次确认或不采纳（接口本来就收多条）；#1689 萃取题、征集卡可批量转派 / 退回
// 六期 #2036（v10 fixLabel）：行按钮按“谁来做什么”写动作；待认可 → 认可；萃取题/征集 → 补经验；本体变更 → 看差异；
// 管理员定义需求 → 需求定义；手动下载 → 去投料；Agent 在补 → 看进度；其余 → 看
export function gapFixLabel(r, { pending = false, admin = false } = {}) {
  if (pending) return "认可";
  if (ASSIGNED.has(r.fix)) return "补经验";
  if (r.fix === "本体变更") return "看差异";
  if (admin && (r.fix === "项目沉淀" || r.fix === "Agent 起草")) return "需求定义";
  if (r.fix === "手动下载") return "去投料";
  if (r.fix === "采集" || r.fix === "Agent 起草") return "看进度";
  return "看";
}
const FEED_FIX = new Set(["萃取题", "征集", "手动下载"]);   // v10“等投料”：要人投料或回答的缺口
const BAR_BTNS = ["确认", "退回", "归档", "转派"];

function GapRows({ rows, onDone, admin, label = "卡在人身上", pending = false }) {
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const pickable = (r) => r.fix === "来源确认" || ASSIGNED.has(r.fix);
  const sel = useSelection(admin ? rows.filter(pickable).map((r) => r.id) : []);
  if (!rows.length) return <EmptyState title="当前筛选下没有卡在人身上的缺口">换个筛选条件再看。</EmptyState>;
  const batch = admin && sel.total > 0;
  const fixOf = Object.fromEntries(rows.map((r) => [r.id, r.fix]));
  const confirmIds = [...sel.picked].filter((id) => fixOf[id] === "来源确认");
  const peopleIds = [...sel.picked].filter((id) => ASSIGNED.has(fixOf[id]));
  const submit = async (fn, verb, n) => {
    if (!(await confirmBig(n, verb))) return;
    setBusy(true);
    setMsg("");
    try {
      const r = await fn();
      // AC-gap-05：结果“成功 N · 失败 N”按后端实际处理的算（批量转派 / 退回返回 done、skipped）
      const skipped = Array.isArray(r?.skipped) ? r.skipped : [];
      setMsg({ verb, ok: Array.isArray(r?.done) ? r.done.length : n - skipped.length, fail: skipped.map((id) => `缺口 ${id}（未处理：已不在你名下或已关闭）`) });
      sel.clear();
      onDone();
    } catch (e) {
      setMsg(e.message || "提交失败");
    } finally {
      setBusy(false);
    }
  };
  const decide = (decision) => submit(() => api.kbConfirmDecide(confirmIds, decision),
    decision === "approve" ? "批量确认来源" : "批量不采纳", confirmIds.length);
  const act = (action, extra) => submit(() => api.kbGapBatch(peopleIds, action, extra),
    action === "reassign" ? "批量转派" : "批量退回", peopleIds.length);
  return (
    <>
    {batch && (
      <BatchBar sel={sel} msg={msg}>
        {confirmIds.length > 0 && <>
          <button type="button" className="u-btn sm" disabled={busy} onClick={() => decide("approve")}>批量确认来源</button>
          <button type="button" className="u-btn sm" disabled={busy} onClick={() => decide("reject")}>批量不采纳</button>
        </>}
        <BatchPeople ids={peopleIds} busy={busy} act={act} />
      </BatchBar>
    )}
    {admin && !sel.count && (
      <div className="row g6 wrap mb8" aria-label="批量条">
        <span className="sub">已选 <b>0</b> 条；勾选后可批量处理</span>
        {BAR_BTNS.map((t) => <button key={t} type="button" className="u-btn sm" disabled title="先勾选要处理的缺口">{t}</button>)}
      </div>
    )}
    <div className="tbl-wrap">
      <table className="tbl" aria-label={label}>
        <thead><tr>{batch && <th className="pick"><PickAll sel={sel} label="全选可批量处理的" /></th>}<th>编号</th><th>缺口 · 怎么来的</th><th>域 · 层</th><th>状态</th><th>来源</th><th>卡在</th><th>补法</th><th>为谁急</th><th>补完解锁</th><th /></tr></thead>
        <tbody>
          {rows.map((r) => (
            <Fragment key={r.id}>
              <tr>
                {batch && <td className="pick">{pickable(r) && <PickOne sel={sel} k={r.id} label={`选择缺口 ${r.id}`} />}</td>}
                <td className="mono">{r.id}</td>
                <td>{r.what.length ? r.what.join("、") : r.key}{r.how && <div className="sub">{r.how}</div>}</td>
                <td><b>{r.cell ? r.cell.replace(":", " × ") : "—"}</b>{r.layer && <span className="sub"> · {r.layer}</span>}</td>
                <td>{gapStatusText(r) ? <span data-testid="gap-status">{` · ${gapStatusText(r)}`}</span> : "—"}</td>
                <td>{r.origin_label || "—"}</td>
                <td className={r.waited_days >= 7 ? "tx-r" : undefined}>{r.who}<div className="sub">{r.waited_days} 天{r.waited_days >= 7 ? " 逾期" : ""}</div></td>
                <td><span className="u-chip c-a">{r.fix}</span></td>
                <td className="sub">{r.demand ? `${r.demand} 个项目要用` : "—"}{r.need_by ? ` · ${r.need_by.slice(5)} 前` : ""}</td>
                <td>{unlockText(r)}</td>
                <td>{r.layer === "依据" && <><RelLink to={sourcesLink(r)}>去补</RelLink>{" "}</>}<button type="button" className="u-btn sm pri" aria-expanded={open === r.id}
                  onClick={() => setOpen(open === r.id ? null : r.id)}>{gapFixLabel(r, { pending, admin })}</button>{" "}<button type="button" className="u-btn sm" aria-expanded={open === r.id}
                  onClick={() => setOpen(open === r.id ? null : r.id)}>{open === r.id ? "收起" : "去处理"}</button></td>
              </tr>
              {open === r.id && <GapAct r={r} span={batch ? 11 : 10} onDone={() => { setOpen(null); onDone(); }} />}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
    </>
  );
}

function OntoCard({ c, expert, onDone }) {
  const [objective, setObjective] = useState("");
  const [err, setErr] = useState("");
  const decide = (decision) => api.kbDecideOntologyChange(c.ref_id, decision, objective).then(onDone)
    .catch((e) => setErr(e.message || "提交失败"));
  return (
    <div className="pnl pad mt8">
      <b>{c.title}</b>
      <div className="sub">{c.reason}</div>
      <div className="sub">候选映射：{(c.mapping || []).map((m) => `${m.id}（${m.count}）`).join("、") || "—"} · 例子：{(c.titles || []).join("、")}</div>
      {expert ? (
        <div className="row g8 mt6 wrap">
          <input aria-label="检查点目标" placeholder="检查点目标（认可时必填，至少 4 个字）" value={objective}
            onChange={(e) => setObjective(e.target.value)} className="w-l" />
          <button type="button" className="u-btn sm" onClick={() => decide("accept")}>认可</button>
          <button type="button" className="u-btn sm" onClick={() => decide("dismiss")}>不采纳</button>
        </div>
      ) : <div className="sub">等知识专家认可</div>}
      {err && <div role="alert" className="err">{err}</div>}
    </div>
  );
}

// #1150 D24：180 天零引用归档候选；知识专家只看，知识管理员勾选后按批归档（可在条目处恢复）
function ArchiveView({ admin }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [pick, setPick] = useState(() => new Set());
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [n, setN] = useState(0);
  useEffect(() => { setD(null); api.kbArchiveCandidates().then(setD).catch(setError); }, [n]);
  if (!d) return <Loading error={error} inline />;
  const toggle = (id) => setPick((s) => { const x = new Set(s); if (x.has(id)) x.delete(id); else x.add(id); return x; });
  async function confirm() {
    setBusy(true);
    setMsg("");
    try {
      const r = await api.kbArchive([...pick]);
      setMsg(`已归档 ${r.archived.length} 条${r.skipped.length ? `，跳过 ${r.skipped.length} 条（已不是候选）` : ""}`);
      setPick(new Set());
      setN((x) => x + 1);
    } catch (e) {
      setMsg(e.message || "提交失败");
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="sub my8">建条满 {d.days} 天且近 {d.days} 天零引用的条目，共 {d.items.length} 条；只列候选、不判好坏，归档后不进检索默认结果，可恢复。</div>
      {d.items.length ? (
        <div className="tbl-wrap">
          <table className="tbl" aria-label="归档候选">
            <thead><tr>{admin && <th />}<th>条目</th><th>知识层</th><th>累计引用</th><th>最后引用</th></tr></thead>
            <tbody>
              {d.items.map((x) => (
                <tr key={x.doc_id}>
                  {admin && <td><input type="checkbox" aria-label={`选 ${x.doc_id}`} checked={pick.has(x.doc_id)} onChange={() => toggle(x.doc_id)} /></td>}
                  <td>{x.title}<div className="sub mono">{x.doc_id}</div></td>
                  <td>{x.layer}</td>
                  <td>{x.citations}</td>
                  <td className="sub">{x.last_cited ? bjDay(x.last_cited) : "从未被引用"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <EmptyState title="没有归档候选">长期未被引用的条目会列到这里。</EmptyState>}
      {admin && d.items.length > 0 && (
        <div className="row g6 mt6">
          <button type="button" className="u-btn sm" onClick={() => setPick(new Set(d.items.map((x) => x.doc_id)))}>全选</button>
          <button type="button" className="u-btn pri sm" disabled={busy || !pick.size} onClick={confirm}>确认归档所选（{pick.size}）</button>
        </div>
      )}
      {!admin && <div className="sub mt6">归档由知识管理员按批确认。</div>}
      {msg && <div className="sub mt6" role="status">{msg}</div>}
    </>
  );
}

// #1238 定稿 §三.5：专家认可的本体变更由知识管理员核对编号与措辞，作者本人不能自审
function OntoChecks({ rows, admin, me, onDone }) {
  const [err, setErr] = useState("");
  if (!rows.length) return null;
  const go = (x, ok) => api.kbCheckOntologyChange(x.checkpoint, ok).then(onDone).catch((e) => setErr(e.message || "提交失败"));
  return (
    <div className="mt8">
      <div className="sub">专家已认可、待知识管理员核对编号与措辞 {rows.length} 条；作者不能自审。</div>
      <div className="tbl-wrap">
      <table className="tbl" aria-label="待核对的本体变更">
        <thead><tr><th>检查点</th><th>控制项</th><th>目标</th><th>认可人</th><th /></tr></thead>
        <tbody>
          {rows.map((x) => (
            <tr key={x.checkpoint}>
              <td className="mono">{x.checkpoint}</td>
              <td className="mono">{x.control}</td>
              <td>{x.objective}</td>
              <td>{x.author}</td>
              <td>
                {!admin ? <span className="sub">等知识管理员核对</span>
                  : x.author === me ? <span className="sub">作者不能自审，请另一位知识管理员核对</span> : (
                    <div className="row g6">
                      <button type="button" className="u-btn sm" onClick={() => go(x, true)}>核对通过</button>
                      <button type="button" className="u-btn sm" onClick={() => go(x, false)}>退回</button>
                    </div>
                  )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      {err && <div role="alert" className="err">{err}</div>}
    </div>
  );
}

function PoolView({ kind, expert, admin, me, refresh }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [n, setN] = useState(0);
  useEffect(() => { setD(null); api.kbLinkPool().then(setD).catch(setError); }, [n]);
  const done = () => { setN((x) => x + 1); refresh(); };
  if (!d) return <Loading error={error} inline />;
  if (kind === "onto") {
    return (
      <>
        {d.cards.length ? d.cards.map((c) => <OntoCard key={c.ref_id} c={c} expert={expert} onDone={done} />)
          : <EmptyState title="没有待认可的本体变更">有新的变更提议时会出现在这里。</EmptyState>}
        <OntoChecks rows={d.checks || []} admin={admin} me={me} onDone={done} />
      </>
    );
  }
  return (
    <>
      <div className="sub">待挂载 {d.pool.count} 条{d.pool.oldest ? ` · 最早 ${d.pool.oldest.slice(5, 10)} 进池` : ""}；规则挂不上、Agent 只给中低置信候选的条目，确认挂哪个控制项后自动出池。</div>
      {d.entries.length ? (
        <div className="tbl-wrap">
        <table className="tbl" aria-label="待挂载池">
          <thead><tr><th>产品</th><th>条目</th><th>挂到控制项</th><th /></tr></thead>
          <tbody>{d.entries.map((e) => <PoolEntry key={e.version_id} e={e} onDone={done} />)}</tbody>
        </table>
        </div>
      ) : <EmptyState title="池里没有待挂载的条目">规则挂不上的条目会进池，等你确认挂哪个控制项。</EmptyState>}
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
  // AC-gap-05：处理完重取清单（n 变）不清空旧数据，批量条的“成功 N · 失败 N”留在页上；换筛选才回到加载中
  const lastQ = useRef(qKey);
  useEffect(() => {
    if (!allowed) return;
    if (lastQ.current !== qKey) { lastQ.current = qKey; setD(null); }
    api.kbGapBoard(JSON.parse(qKey)).then(setD).catch(setError);
  }, [qKey, n, allowed]);

  // 改筛选 replace；切类别页签 push（A187）
  const update = useCallback((k, v, push = false) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v); else next.delete(k);
    if (k !== "p") next.delete("p");               // 换筛选、搜索回到第 1 页
    setParams(next, { replace: !push });
  }, [params, setParams]);

  if (!allowed) {
    return <NoPermission title="缺口与补齐只给业务负责人、知识管理员、知识专家">项目侧要你做的事会经“我的任务”送达。</NoPermission>;
  }
  const cell = params.get("cell");
  const focus = Number(params.get("gap")) || 0;   // 总成 6.8 A1：准备度卡“去补齐”带 ?gap=编号 只看那一条
  const wait = params.get("wait") || "";   // #2036 v10 筛选芯片：feed = 等投料，approve = 待认可（只看后补清单）
  const rev = d ? (kind === "rev" ? d.rows.filter((r) => REVIEW_FIX.has(r.fix)) : d.rows) : [];
  const all = wait === "approve" ? [] : wait === "feed" ? rev.filter((r) => FEED_FIX.has(r.fix)) : rev;
  const pendAll = d?.pending_rows || [];
  const pending = d && !kind && (!wait || wait === "approve") ? pendAll : [];   // AC-gap-04：待认可单列，不算卡在人身上
  const cnt = d?.counts || {};
  const chips = d ? [   // v10 筛选芯片（带数）；counts 缺字段时按本页清单推算，本体变更数待后端 counts.onto
    ["mine", "与我相关", cnt.mine ?? (mine ? rev.length : rev.filter((r) => r.who === user?.username).length)],
    ["all", "全部", cnt.all ?? rev.length + pendAll.length],
    ["person", "卡在人身上", cnt.person ?? rev.length],
    ["approve", "待认可", cnt.approve ?? pendAll.length],
    ["onto", "本体变更", cnt.onto ?? 0],
    ["feed", "等投料", cnt.feed ?? rev.filter((r) => FEED_FIX.has(r.fix)).length],
  ] : [];
  const chipOn = { mine, all: !mine && !wait && !kind && params.get("scope") === "all", person: !wait && !kind && !(params.get("scope") === "all"), approve: wait === "approve", onto: kind === "onto", feed: wait === "feed" };
  const pickChip = (id) => {
    const next = new URLSearchParams(params);
    for (const k of ["p", "wait", "kind", "scope"]) next.delete(k);
    if (id === "all") next.set("scope", "all");
    else if (id === "approve" || id === "feed") next.set("wait", id);
    else if (id === "onto") next.set("kind", "onto");
    setParams(next, { replace: false });
  };
  const search = params.get("q") || "";
  const rows = focus ? [...all, ...pending].filter((r) => r.id === focus) : gapSearch(all, search);
  const pg = gapPage(rows, params.get("p"));
  const title = focus ? `缺口 #${focus}` : cell ? `${cell.replace(":", " × ")} 未关闭、卡在人身上的 ${rows.length} 个`
    : kind === "rev" ? `知识审批 ${rows.length} 个` : `${mine ? "与我相关、" : ""}卡在人身上的 ${rows.length} 个`;

  return (
    <>
      <PageHeader cap="知识中心 · 业务负责人、知识管理员、知识专家" title="缺口与补齐">
        <RelLink to="/kb/health">健康总览</RelLink>
      </PageHeader>
      <KbPending page="gaps" />
      {!d ? <Loading error={error} /> : (
        <>
          <ListBar page="kb-gaps" keys={GAP_VIEW_KEYS} />
          <div className="row g10 wrap mb8" aria-label="筛选">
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
          <div className="ch-pair c-3-2">
            <Flow f={d.flow} />
            <Trend trend={d.trend} />
          </div>
          <GapIntro />
          <section className="pnl pad" aria-label="缺口清单">
            <div className="row g6 wrap" role="tablist" aria-label="类别">
              <span className="sub">类别</span>
              {GAP_KINDS.filter((k) => !k.knowledge || knowledge).map((k) => (
                <button key={k.id || "human"} type="button" role="tab" aria-selected={kind === k.id}
                  className={`u-btn sm${kind === k.id ? " on" : ""}`} onClick={() => update("kind", k.id, true)}>{k.label}</button>
              ))}
              <span className="sub ml10">筛选</span>
              {chips.map(([id, label, n]) => (
                <button key={id} type="button" className={`u-btn sm${chipOn[id] ? " on" : ""}`} aria-pressed={!!chipOn[id]}
                  onClick={() => pickChip(id)}>{label} {n}</button>
              ))}
              {cell && <><span className="u-chip c-a">只看 {cell.replace(":", " × ")}</span><button type="button" className="u-btn sm" onClick={() => update("cell", "")}>清除</button></>}
              {focus > 0 && <><span className="u-chip c-a">只看缺口 #{focus}</span><button type="button" className="u-btn sm" onClick={() => update("gap", "")}>清除</button></>}
            </div>
            {focus > 0 && d && !rows.length && <div className="sub mt6">缺口 #{focus} 不在卡在人身上的清单里：正由 Agent 自动补，或已补齐。</div>}
            {GAP_KIND_TEXT[kind] && <div className="sub mt6">{GAP_KIND_TEXT[kind]}</div>}
            {kind === "archive" ? (
              knowledge ? <ArchiveView admin={isKnowledgeAdmin(user)} /> : <div className="sub">归档候选由知识管理员、知识专家处理。</div>
            ) : kind === "pool" || kind === "onto" ? (
              knowledge ? <PoolView kind={kind} expert={expert} admin={isKnowledgeAdmin(user)} me={user?.username} refresh={() => setN((x) => x + 1)} />
                : <div className="sub">待挂载池与本体变更由知识管理员、知识专家处理。</div>
            ) : (
              <>
                <div className="my8"><b>{title}</b> <span className="sub">— 按 紧迫度 ÷ 预估工时 排序；每行写明补完解锁几章或离解锁还差几项</span></div>
                {!focus && (
                  <div className="row g6 wrap mb8">
                    <input className="inp sm" type="search" aria-label="搜索缺口" placeholder="搜索格子、缺什么、补法、谁"
                      value={search} onChange={(e) => update("q", e.target.value)} />
                  </div>
                )}
                <GapRows rows={pg.rows} admin={isKnowledgeAdmin(user)} onDone={() => setN((x) => x + 1)} />
                <div className="row g6 mt6" aria-label="分页">
                  <button type="button" className="u-btn sm" disabled={pg.page <= 1} onClick={() => update("p", String(pg.page - 1), true)}>上一页</button>
                  <span className="sub">第 {pg.page} / {pg.pages} 页 · 共 {rows.length} 个</span>
                  <button type="button" className="u-btn sm" disabled={pg.page >= pg.pages} onClick={() => update("p", String(pg.page + 1), true)}>下一页</button>
                </div>
                {!focus && pending.length > 0 && (
                  <>
                    <div className="my8"><b>待认可（后补清单，不阻塞）{pending.length} 个</b> <span className="sub">— 已发布、计勉强，不挡写稿；专家认可后转可写，不算卡在人身上</span></div>
                    <GapRows rows={pending} pending label="待认可（后补清单，不阻塞）" onDone={() => setN((x) => x + 1)} />
                  </>
                )}
                {kind === "rev" && knowledge && <div className="sub mt6">分歧、低置信、去标识等审核例外经“我的任务”的卡处理</div>}
              </>
            )}
            <p className="sub mt8">健康总览点热力格 → 跳到本页并只显示该格；“去处理”在清单内展开，直接确认、上传或回答。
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
