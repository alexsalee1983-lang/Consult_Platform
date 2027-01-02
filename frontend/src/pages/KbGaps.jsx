import { Fragment, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { NoPermission, hasRole, isKnowledge, useAuth } from "../auth.jsx";
import { canSee } from "../visibility.js";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import KbTable, { BatchForm, useKbList } from "../components/KbTable.jsx";
import { buildIndex, KB_PAGE, pageOf, searchIndex } from "../kbList.js";
import { PoolTable } from "../components/PoolEntry.jsx";
import { bjDay, localDay } from "../localDate.js";
import { GAP_KIND_TEXT, gapStatusText } from "../kbGapCopy.js";
import RelLink from "../components/RelLink.jsx";
import TimePoint from "../components/TimePoint.jsx";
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
const ALL = "*";   // #2224 筛选下拉里“全部”（有默认组合时）的取值，写进地址为空值
export const GAP_VIEW_KEYS = ["product", "industry", "region", "kind", "scope", "wait", "cell", "q"];   // 六期 A200：可存成视图的地址参数

// #1907 AC-kact-11：缺口清单搜索（?q=，格子、缺什么、补法、谁）与分页（?p=，每页 GAP_PAGE 条），都写进地址、带地址打开即还原
export const GAP_PAGE = KB_PAGE;   // 与批量二次确认阈值（BIG_BATCH 50）一致：一页内全选不用二次确认
const gapText = (r) => [r.cell, r.key, r.fix, r.who, r.layer, ...(r.what || [])].join(" ");
export function gapSearch(rows, q) {
  return searchIndex(buildIndex(rows, gapText), q);
}
export function gapPage(rows, p) {
  return pageOf(rows, p, GAP_PAGE);
}

export function canSeeGaps(user) {   // 六期 A189：查 visibility.js 唯一可见性表
  return canSee(user, "gaps");
}

// 六期 #2566（总成 6.3、附录 H.1）：卡在哪一组——后端 wait_key（person / approve / feed / agent），缺字段时按补法推算
export function gapWait(r) {
  if (r.wait_key) return r.wait_key;
  if (r.endorse_pending) return "approve";
  return FEED_FIX.has(r.fix) ? "feed" : "person";
}
const WAIT_RANK = { person: 0, approve: 1, feed: 2, agent: 3 };
export const gapImpact = (r) => ({ ch: r.chapters || 0, pj: r.projects ?? r.demand ?? 0 });
// 排序：人做（卡在人身上）→ 待认可 → 等投料 → Agent 在补；同组按影响（解锁章数 × 项目数）从大到小，再按到期日（与健康总览“先补这几格”同一排序键）
export function gapOrder(a, b) {
  const ia = gapImpact(a), ib = gapImpact(b);
  return (WAIT_RANK[gapWait(a)] ?? 0) - (WAIT_RANK[gapWait(b)] ?? 0) || ib.ch * ib.pj - ia.ch * ia.pj
    || (a.need_by || "9999").localeCompare(b.need_by || "9999") || (a.id > b.id ? 1 : a.id < b.id ? -1 : 0);
}
export const gapOverdue = (r, today = localDay()) => r.overdue ?? (!!r.need_by && r.need_by.slice(0, 10) < today);

export function unlockText(r) {
  if (r.remaining > 0) return `离解锁还差 ${r.remaining} 项`;
  return r.chapters > 0 ? `补完解锁 ${r.chapters} 章` : "补完即重算格子";
}


// #2455（v10 gap）：KPI 附注——未补缺口“本周 -N”（近 7 天净变化，后端 week_delta），卡在人身上旁写待认可（后补清单，不阻塞）
export function kpiNotes(k) {
  const n = k?.week_delta;
  return { open: n == null ? "" : n ? `本周 ${n > 0 ? "+" : ""}${n}` : "本周持平",
    human: `待认可（后补清单，不阻塞）${k?.pending ?? 0}` };
}

// #2455：流向图下结论一句——哪类来源带来的缺口最多（来源 = 对账触发信号名）、平台在补 / 卡在人身上 / 待认可
export function flowConclusion(d) {
  const f = d.flow || {};
  const by = {};
  for (const r of [...(d.rows || []), ...(d.pending_rows || [])]) if (r.origin_label) by[r.origin_label] = (by[r.origin_label] || 0) + 1;
  const top = Object.keys(by).sort((a, b) => by[b] - by[a])[0];
  return `${top ? `${top}带来的缺口最多；` : ""}平台在补 ${(f.agent || 0) + (f.review || 0)} 条，卡在人身上 ${f.human || 0} 条，`
    + `待认可 ${f.pending || 0} 条已按勉强发布、不阻塞。`;
}

function Kpis({ k }) {
  const note = kpiNotes(k);
  const cells = [
    ["未补缺口", k.open, undefined, note.open],
    ["卡在人身上", k.human, "var(--amber)", note.human],
    ["本周补齐", k.done_week, "var(--ok)", ""],
    ["平均补齐时长", k.avg_days == null ? "—" : `${k.avg_days} 天`, undefined, ""],
  ];
  return (
    <div className="kpis" aria-label="缺口四数">
      {cells.map(([label, v, color, d]) => (
        <div key={label} className="u-kpi">
          <div className={color ? "kpi-v tx-c" : "kpi-v"} style={{ "--c": color }}>{v}</div>
          <div className="sub">{label}</div>
          {d && <div className="sub">{d}</div>}
        </div>
      ))}
    </div>
  );
}

// issue 2617（v10.2 缺口与补齐“流向”）：桑基图 来源（怎么来的）→ 卡在哪；后端 flow.links 按未补缺口各计一次。
// 老后端没有 links 时退回“缺口池 → 去向”三条，版面不变。
export const FLOW_WAITS = [["agent", "Agent 自动补", "var(--cyan)"], ["feed", "等投料", "var(--tx3)"],
  ["person", "卡在人身上", "var(--amber)"], ["approve", "待认可 · 不阻塞", "var(--s3)"]];
export function flowLinks(f) {
  if (f?.links) return f.links.filter((x) => x.n > 0);
  return [["agent", (f?.agent || 0) + (f?.review || 0)], ["person", f?.human || 0], ["approve", f?.pending || 0]]
    .filter(([, n]) => n > 0).map(([to, n]) => ({ from: "缺口池", to, n }));
}
export function sankey(links, w = 560, h = 220, nw = 14, gap = 10) {
  const total = links.reduce((a, x) => a + x.n, 0);
  const left = [...new Set(links.map((x) => x.from))];
  const right = FLOW_WAITS.filter(([k]) => links.some((x) => x.to === k));
  const sum = (ks, key) => ks.map((k) => links.filter((x) => x[key] === k).reduce((a, x) => a + x.n, 0));
  const place = (vals) => {
    const k = total ? (h - 20 - gap * Math.max(0, vals.length - 1)) / total : 0;
    let y = 10;
    return vals.map((v) => { const n = { y, h: Math.max(2, v * k), v }; y += n.h + gap; return n; });
  };
  const L = place(sum(left, "from")), R = place(sum(right.map(([k]) => k), "to"));
  const lo = L.map((n) => n.y), ro = R.map((n) => n.y);
  const x0 = 150, x1 = w - 150;
  const bands = links.map((x) => {
    const li = left.indexOf(x.from), ri = right.findIndex(([k]) => k === x.to);
    const th = total ? (x.n / L[li].v) * L[li].h : 0, th2 = total ? (x.n / R[ri].v) * R[ri].h : 0;
    const a = lo[li], b = ro[ri];
    lo[li] += th; ro[ri] += th2;
    const m = (x0 + nw + x1) / 2;
    return { ...x, color: right[ri][2],
      d: `M${x0 + nw},${a.toFixed(1)} C${m},${a.toFixed(1)} ${m},${b.toFixed(1)} ${x1},${b.toFixed(1)} L${x1},${(b + th2).toFixed(1)} C${m},${(b + th2).toFixed(1)} ${m},${(a + th).toFixed(1)} ${x0 + nw},${(a + th).toFixed(1)} Z` };
  });
  return { x0, x1, nw, left: left.map((name, i) => ({ name, ...L[i] })), right: right.map(([key, name, color], i) => ({ key, name, color, ...R[i] })), bands };
}

function Flow({ f, note }) {
  const links = flowLinks(f);
  const g = sankey(links);
  return (
    <section className="pnl pad" aria-label="缺口流向">
      <div className="sb wrap g8"><h3 className="h3">流向</h3><span className="sub">缺口从哪来 → 卡在哪</span></div>
      <svg data-ch="flow" viewBox="0 0 560 220" role="img" className="ch-main"
        aria-label={links.length ? links.map((x) => `${x.from} → ${(FLOW_WAITS.find(([k]) => k === x.to) || [])[1]} ${x.n}`).join("，") : "没有未补缺口"}>
        {g.bands.map((b) => <path key={`${b.from}-${b.to}`} d={b.d} fill={b.color} fillOpacity=".35" />)}
        {g.left.map((n) => (
          <g key={n.name}>
            <rect x={g.x0} y={n.y} width={g.nw} height={n.h} rx="2" fill="var(--tx2)" />
            <text x={g.x0 - 6} y={n.y + n.h / 2 + 4} textAnchor="end" fill="var(--tx2)" fontSize="12">{n.name} {n.v}</text>
          </g>
        ))}
        {g.right.map((n) => (
          <g key={n.key}>
            <rect x={g.x1} y={n.y} width={g.nw} height={n.h} rx="2" fill={n.color} />
            <text x={g.x1 + g.nw + 6} y={n.y + n.h / 2 + 4} fill="var(--tx2)" fontSize="12">{n.name} {n.v}</text>
          </g>
        ))}
        {!links.length && <text x="280" y="114" textAnchor="middle" fill="var(--tx3)" fontSize="13">没有未补缺口</text>}
      </svg>
      {note && <div className="chartnote"><b>结论：</b>{note}</div>}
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
      {g.dashed && <div className="chartnote">虚线“预计”按当前补齐速度外推到验收线。</div>}
      {g.last ? (
        <svg viewBox="0 0 440 170" role="img" aria-label="可写率累积线" className="ch-main" data-ch="line">
          <line x1="20" y1={g.targetY} x2="430" y2={g.targetY} stroke="var(--tx3)" strokeDasharray="3 4" />
          <text x="330" y={g.targetY - 6} fill="var(--tx3)" fontSize="12">验收线 {g.target}%</text>
          <polyline points={g.solid} fill="none" stroke="var(--cyan)" strokeWidth="2.5" />
          {g.dashed && <polyline data-testid="eta-line" points={g.dashed} fill="none" stroke="var(--cyan)" strokeWidth="2" strokeDasharray="5 4" opacity=".6" />}
          {g.dashed && <text x="386" y={g.targetY + 16} fill="var(--tx3)" fontSize="12">预计</text>}
          <circle cx={g.last[0]} cy={g.last[1]} r="4" fill="var(--cyan)" />
          <text x={g.last[0] - 14} y={g.last[1] - 10} fill="var(--tx)" fontSize="13">{g.rate}%</text>
          <text x="20" y="166" fill="var(--tx3)" fontSize="12">{(trend.points[0]?.date || "").slice(5)}</text>
          <text x={g.last[0] - 14} y="166" fill="var(--tx3)" fontSize="12">今天</text>
        </svg>
      ) : <div className="sub mt8" data-ch="line">每日快照还不够，暂无趋势。</div>}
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
  } else if (gapWait(r) === "agent") {
    body = <span className="sub">Agent 在补（{r.fix}），只看进度：{r.progress || r.how || "进行中"}{r.need_by ? `；预计 ${r.need_by.slice(5, 10)}` : ""}</span>;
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
// #2566（总成 6.3）：筛选芯片一排（类别“本体变更”并入）
const CHIPS = ["mine", "human", "all", "agent", "person", "approve", "onto", "feed"];
const CHIP_LABEL = { mine: "与我相关", human: "要人做", all: "全部", agent: "Agent 在补（只看）", person: "卡在人身上", approve: "待认可", onto: "本体变更", feed: "等投料" };

// #2163（总成 6.0 第 6 条）：缺口清单改用知识中心公用列表组件——搜索（?q=）与页码（?p=）写进地址、每页 50 条、批量条按 6.10（确认 / 退回 / 转派）
// #2566（6.3）：列 编号 · 缺口 · 怎么来的 · 影响 · 域 · 层 · 状态 · 来源 · 卡在 · 一个动作按钮；排第一的要人做的标“先补这条”；?hl= 高亮并滚到那一行
function GapRows({ rows, onDone, admin, label = "缺口列表", search = false, title = null, prefix = "", top = null, hl = 0 }) {
  const [open, setOpen] = useState(null);
  const [mode, setMode] = useState("");
  const list = useKbList({ rows, prefix, text: search ? gapText : null });
  const hlRef = useRef(null);
  const hlAt = hl ? list.matched.findIndex((r) => r.id === hl) : -1;
  const hlPage = hlAt >= 0 ? Math.floor(hlAt / GAP_PAGE) + 1 : 0;
  const { page, setPage } = list;
  useEffect(() => { if (hlPage && hlPage !== page) setPage(hlPage); }, [hlPage]);   // eslint-disable-line react-hooks/exhaustive-deps
  useLayoutEffect(() => { hlRef.current?.scrollIntoView?.({ block: "center" }); }, [hlAt, page]);
  const pickable = (r) => r.fix === "来源确认" || ASSIGNED.has(r.fix);
  const can = admin && rows.some(pickable);
  const cols = can ? 9 : 8;
  return (
    <>
    {title && <div className="my8"><b>{title(list.total)}</b> <span className="sub">— 按紧迫度排序（卡在人身上 → 待认可 → 等投料 → Agent 在补），同组按影响、再按到期</span></div>}
    <KbTable list={list} label={label} rowKey={(r) => r.id} pickable={can ? pickable : null} unit="个" actions={BAR_BTNS}
      pickAllLabel="全选可批量处理的" pickLabel={(r) => `选择缺口 ${r.id}`} onDone={onDone}
      search={search ? { label: "搜索缺口", placeholder: "搜索格子、缺什么、补法、谁" } : null}
      empty={<EmptyState title="当前筛选下没有缺口">换个筛选条件再看。</EmptyState>}
      batch={({ rows: picked, run, busy }) => {
        const confirmIds = picked.filter((r) => r?.fix === "来源确认").map((r) => r.id);
        const peopleIds = picked.filter((r) => r && ASSIGNED.has(r.fix)).map((r) => r.id);
        // AC-gap-05：结果“成功 N · 失败 N”按后端实际处理的算（批量转派 / 退回返回 done、skipped）
        const count = (r, n) => {
          const skipped = Array.isArray(r?.skipped) ? r.skipped : [];
          return { ok: Array.isArray(r?.done) ? r.done.length : n - skipped.length, fail: skipped.map((id) => `缺口 ${id}（未处理：已不在你名下或已关闭）`) };
        };
        const decide = (decision) => run(decision === "approve" ? "批量确认来源" : "批量不采纳", confirmIds.length,
          async () => count(await api.kbConfirmDecide(confirmIds, decision), confirmIds.length));
        const act = (action, extra) => run(action === "reassign" ? "批量转派" : "批量退回", peopleIds.length,
          async () => count(await api.kbGapBatch(peopleIds, action, extra), peopleIds.length)).then(() => setMode(""));
        return <>
          {confirmIds.length > 0 && <>
            <button type="button" className="u-btn sm" disabled={busy} onClick={() => decide("approve")}>批量确认来源</button>
            <button type="button" className="u-btn sm" disabled={busy} onClick={() => decide("reject")}>批量不采纳</button>
          </>}
          {peopleIds.length > 0 && (mode ? <BatchForm mode={mode} busy={busy} onSubmit={(extra) => act(mode, extra)} onCancel={() => setMode("")} /> : <>
            <button type="button" className="u-btn sm" disabled={busy} onClick={() => setMode("reassign")}>批量转派（{peopleIds.length}）</button>
            <button type="button" className="u-btn sm" disabled={busy} onClick={() => setMode("return")}>批量退回（{peopleIds.length}）</button>
          </>)}
        </>;
      }}
      head={<><th>编号</th><th>缺口 · 怎么来的</th><th>影响</th><th>域 · 层</th><th>状态</th><th>来源</th><th>卡在</th><th /></>}
      row={(r, pick) => {
        const m = gapImpact(r);
        const w = gapWait(r);
        return (
            <Fragment key={r.id}>
              <tr className={r.id === hl ? "on flash" : undefined} ref={r.id === hl ? hlRef : undefined}>
                {pick}
                <td className="mono">{r.id}</td>
                <td>{top === r.id && <span className="u-chip c-a first-tag">先补这条</span>}{" "}{r.what?.length ? r.what.join("、") : r.key}{r.how && <div className="sub">{r.how}</div>}</td>
                <td>解锁 <b>{m.ch}</b> 章 · {m.pj} 个项目要用{gapOverdue(r) && <> · <span className="tx-r">逾期</span></>}
                  {r.remaining > 0 && <div className="sub">{unlockText(r)}</div>}</td>
                <td><b>{r.cell ? r.cell.replace(":", " × ") : "—"}</b>{r.layer && <span className="sub"> · {r.layer}</span>}</td>
                <td>{gapStatusText(r) ? <span data-testid="gap-status">{` · ${gapStatusText(r)}`}</span> : "—"}</td>
                <td>{r.origin_label || "—"}</td>
                <td className={r.waited_days >= 7 ? "tx-r" : undefined}>{WAIT_TEXT[w]}<div className="sub">{r.who || "—"}{r.need_by ? ` · 截止 ${r.need_by.slice(5, 10)}` : ""}{r.waited_days >= 7 ? ` · 等了 ${r.waited_days} 天` : ""}</div></td>
                <td>{r.layer === "依据" && w !== "agent" && <><RelLink to={sourcesLink(r)}>去补</RelLink>{" "}</>}<button type="button" className="u-btn sm pri" aria-expanded={open === r.id}
                  onClick={() => setOpen(open === r.id ? null : r.id)}>{open === r.id ? "收起" : w === "agent" ? "看进度" : gapFixLabel(r, { pending: w === "approve", admin })}</button></td>
              </tr>
              {open === r.id && <GapAct r={r} span={cols} onDone={() => { setOpen(null); onDone(); }} />}
            </Fragment>
        );
      }} />
    </>
  );
}
const WAIT_TEXT = { person: "卡在人身上", approve: "待认可", feed: "等投料", agent: "Agent 在补" };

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
// #2163（总成 6.0 第 6 条、6.10“归档候选：全选、逐条排除、一键归档”）：改用知识中心公用列表组件，搜索、页码写进地址（aq / ap）
function ArchiveView({ admin }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [n, setN] = useState(0);
  useEffect(() => { api.kbArchiveCandidates().then(setD).catch(setError); }, [n]);   // 归档后重取不清空，批量条结果留在页上
  const list = useKbList({ rows: d?.items || [], prefix: "a", text: (x) => `${x.doc_id} ${x.title} ${x.layer}` });
  if (!d) return <Loading error={error} inline />;
  return (
    <>
      <div className="sub my8">建条满 {d.days} 天且近 {d.days} 天零引用的条目，共 {d.items.length} 条；只列候选、不判好坏，归档后不进检索默认结果，可恢复。</div>
      {d.items.length ? (
        <KbTable list={list} label="归档候选" rowKey={(x) => x.doc_id} pickable={admin ? () => true : null} actions={["归档"]}
          pickLabel={(x) => `选 ${x.doc_id}`} onDone={() => setN((x) => x + 1)}
          search={{ label: "搜索归档候选", placeholder: "搜索编号、标题、层" }}
          batch={({ ids, run, busy }) => (
            <button type="button" className="u-btn pri sm" disabled={busy} onClick={() => run("批量归档", ids.length, async () => {
              const r = await api.kbArchive(ids);
              return `已归档 ${r.archived.length} 条${r.skipped.length ? `，跳过 ${r.skipped.length} 条（已不是候选）` : ""}`;
            })}>确认归档所选（{ids.length}）</button>
          )}
          head={<><th>条目</th><th>知识层</th><th>累计引用</th><th>最后引用</th></>}
          empty={<div className="sub">没有符合条件的候选。</div>}
          row={(x, pick) => (
            <tr key={x.doc_id}>
              {pick}
              <td>{x.title}<div className="sub mono">{x.doc_id}</div></td>
              <td>{x.layer}</td>
              <td>{x.citations}</td>
              <td className="sub">{x.last_cited ? bjDay(x.last_cited) : "从未被引用"}</td>
            </tr>
          )} />
      ) : <EmptyState title="没有归档候选">长期未被引用的条目会列到这里。</EmptyState>}
      {!admin && <div className="sub mt6">归档由知识管理员按批确认。</div>}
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
        <PoolTable entries={d.entries} onDone={done} />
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
  const admin = isKnowledgeAdmin(user);
  const hl = Number(params.get("hl")) || 0;   // #2566：健康总览“先补这几格”点行带 ?hl=缺口编号，在完整列表里高亮那一行
  // #2566（6.3）：筛选芯片写进 ?wait=；默认 知识专家 / 知识管理员“与我相关”，其他角色“要人做”；带 ?hl= 跳来默认“要人做”（完整列表）
  const legacy = params.get("scope") === "all" ? "all" : "";
  const active = CHIPS.includes(params.get("wait")) ? params.get("wait") : legacy || (kind === "onto" ? "onto" : hl ? "human" : expert || admin ? "mine" : "human");
  const mine = active === "mine" && expert && !admin;   // 知识专家的“与我相关”由后端按本人 + 本专业筛（mine=1）
  // #2224：地址里带空值（?product=）= 明确选“全部”，不套业务负责人定的默认组合
  const q = { ...Object.fromEntries([...FILTERS.map(([k]) => k), "cell"].filter((k) => params.has(k)).map((k) => [k, params.get(k)])),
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
    if (v === ALL) next.set(k, ""); else if (v) next.set(k, v); else next.delete(k);
    if (k !== "p") next.delete("p");               // 换筛选、搜索回到第 1 页
    setParams(next, { replace: !push });
  }, [params, setParams]);

  if (!allowed) {
    return <NoPermission title="缺口与补齐只给业务负责人、知识管理员、知识专家">项目侧要你做的事会经“我的任务”送达。</NoPermission>;
  }
  const cell = params.get("cell");
  const focus = Number(params.get("gap")) || 0;   // 总成 6.8 A1：准备度卡“去补齐”带 ?gap=编号 只看那一条
  const rev = d ? (kind === "rev" ? d.rows.filter((r) => REVIEW_FIX.has(r.fix)) : d.rows) : [];
  const person = rev.filter((r) => gapWait(r) !== "agent");
  const agentRows = d && !kind ? [...(d.agent_rows || []), ...rev.filter((r) => gapWait(r) === "agent")] : [];
  const pendAll = d && !kind ? d.pending_rows || [] : [];   // AC-gap-04：待认可不算卡在人身上，排在人做之后
  const human = [...person, ...pendAll].sort(gapOrder);
  const top = human[0]?.id ?? null;
  const me = user?.username;
  const mineOf = (r) => mine ? d.rows.includes(r) || r.who === me
    : r.who === me || (admin && (r.fix === "来源确认" || gapFixLabel(r, { admin }) === "需求定义"));
  const pick = {
    mine: human.filter(mineOf), human, all: [...human, ...[...agentRows].sort(gapOrder)], agent: [...agentRows].sort(gapOrder),
    person: human.filter((r) => gapWait(r) === "person"), approve: human.filter((r) => gapWait(r) === "approve"),
    feed: human.filter((r) => gapWait(r) === "feed"),
  };
  const cnt = d?.counts || {};
  const flowAgent = d ? (d.flow?.agent || 0) + (d.flow?.review || 0) : 0;
  const chips = d ? CHIPS.map((id) => [id, CHIP_LABEL[id], id === "onto" ? cnt.onto ?? 0
    : id === "agent" ? (agentRows.length || flowAgent) : id === "mine" && mine ? cnt.mine ?? pick.mine.length : pick[id].length]) : [];
  const pickChip = (id) => {
    const next = new URLSearchParams(params);
    for (const k of ["p", "wait", "kind", "scope", "hl"]) next.delete(k);
    if (id === "onto") next.set("kind", "onto");
    else next.set("wait", id);
    setParams(next, { replace: false });
  };
  // issue 2617：筛选下拉删去；组合（地址里的或业务负责人定的默认组合）作芯片放进芯片那一排，“清除”= 明确选全部（地址写空值，#2224）
  const combo = FILTERS.map(([k]) => (params.has(k) ? params.get(k) : d?.default?.[k] || "")).filter(Boolean).join(" × ");
  const clearCombo = () => {
    const next = new URLSearchParams(params);
    for (const [k] of FILTERS) if (d?.default?.[k]) next.set(k, ""); else next.delete(k);
    next.delete("p");
    setParams(next, { replace: true });
  };
  const base = pick[active] || human;
  const rows = focus ? [...human, ...agentRows].filter((r) => r.id === focus) : base;
  const title = (n) => focus ? `缺口 #${focus}` : cell ? `${cell.replace(":", " × ")} ${CHIP_LABEL[active]} ${n} 个`
    : kind === "rev" ? `知识审批 ${n} 个` : `${CHIP_LABEL[active]} ${n} 个`;

  return (
    <>
      {/* issue 2617（v10.2 页头）：知识中心 · 怎么补；右上“→ 健康总览”（RelLink 自带箭头） */}
      <PageHeader cap="知识中心 · 怎么补" title="缺口与补齐">
        <RelLink to="/kb/health">健康总览</RelLink>
      </PageHeader>
      {d && <div className="row g8 wrap sub mb8" aria-label="状态条"><TimePoint className="u-chip c" />
        <span>未补 {d.kpis?.open ?? 0} · 卡在人身上 {d.kpis?.human ?? 0} · 待认可 {d.kpis?.pending ?? 0}（不阻塞）</span></div>}
      <KbPending page="gaps" />
      {!d ? <Loading error={error} /> : (
        <>
          <div className="cap">进展汇总 · 只读</div>
          <Kpis k={d.kpis} />
          <div className="ch-pair c-3-2">
            <Flow f={d.flow} note={flowConclusion(d)} />
            <Trend trend={d.trend} />
          </div>
          <div className="cap mt8">工作区</div>
          <section className="pnl pad" aria-label="缺口清单">
            <div className="sb wrap"><h3 className="h3">缺口</h3><span className="sub">按紧迫度排序（卡人 → 待认可 → 等投料 → Agent）· 每条写明怎么来的 · 筛选与页码写入地址</span></div>
            <div className="row g6 wrap" role="tablist" aria-label="类别">
              <span className="sub">类别</span>
              {GAP_KINDS.filter((k) => k.id && (!k.knowledge || knowledge)).map((k) => (
                <button key={k.id || "human"} type="button" role="tab" aria-selected={kind === k.id}
                  className={`u-btn sm${kind === k.id ? " on" : ""}`} onClick={() => update("kind", k.id, true)}>{k.label}</button>
              ))}
              <span className="sub ml10">筛选</span>
              {chips.map(([id, label, n]) => (
                <button key={id} type="button" className={`u-btn sm${active === id && (id === "onto" || !kind) ? " on" : ""}`} aria-pressed={active === id && (id === "onto" || !kind)}
                  onClick={() => pickChip(id)}>{label} {n}</button>
              ))}
              {combo && <><span className="u-chip o">组合 {combo}</span><button type="button" className="u-btn sm" onClick={clearCombo}>清除</button></>}
              {cell && <><span className="u-chip c-a">只看 {cell.replace(":", " × ")}</span><button type="button" className="u-btn sm" onClick={() => update("cell", "")}>清除</button></>}
              {focus > 0 && <><span className="u-chip c-a">只看缺口 #{focus}</span><button type="button" className="u-btn sm" onClick={() => update("gap", "")}>清除</button></>}
            </div>
            {focus > 0 && d && !rows.length && <div className="sub mt6">缺口 #{focus} 不在清单里：已补齐或不在当前筛选范围。</div>}
            {active === "agent" && !kind && <div className="sub mt6">Agent 在补（只看）：平台正在自动补的 {flowAgent} 个，只看进度，不用你处理。{!agentRows.length && flowAgent > 0 ? "逐条进度等后端给出明细后显示。" : ""}</div>}
            {GAP_KIND_TEXT[kind] && <div className="sub mt6">{GAP_KIND_TEXT[kind]}</div>}
            {kind === "archive" ? (
              knowledge ? <ArchiveView admin={isKnowledgeAdmin(user)} /> : <div className="sub">归档候选由知识管理员、知识专家处理。</div>
            ) : kind === "pool" || kind === "onto" ? (
              knowledge ? <PoolView kind={kind} expert={expert} admin={isKnowledgeAdmin(user)} me={user?.username} refresh={() => setN((x) => x + 1)} />
                : <div className="sub">待挂载池与本体变更由知识管理员、知识专家处理。</div>
            ) : (
              <>
                <GapRows rows={rows} search={!focus} title={title} admin={admin} top={top} hl={hl} onDone={() => setN((x) => x + 1)} />
                {kind === "rev" && knowledge && <div className="sub mt6">分歧、低置信、去标识等审核例外经“我的任务”的卡处理</div>}
              </>
            )}
            <p className="sub mt8">健康总览点热力格 → 跳到本页并只显示该格；“去处理”在清单内展开，直接确认、上传或回答。
              平台在补的 {flowAgent} 个默认不逐条列，在“Agent 在补（只看）”里看进度（界面只放人要做的事）。</p>
          </section>
        </>
      )}
    </>
  );
}

function isKnowledgeAdmin(user) {
  return hasRole(user, "knowledge_admin");
}
