// issue 2034（v10 对齐第 4 步，60-v10 p59-mid-pack）：中期材料 › 差距报告 的“中期材料”外壳，放在差距报告工作台之上。
// 英雄区：领域 × 来源热图（红框 = 本格有冲突）+ 置信度环 + 四个数；待我处理三行（事实清单逐条确认、差距报告去审、汇报 PPT 去改页）；
// 事实清单表（事实｜领域｜来源｜置信｜处理，20 条一页）；右栏复用工作台的 评论与批注 / 依据 / 版本 / 评审签署链；
// 项目级汇总三张表（问卷触发、访谈要点按部门聚合、观察结果）取回收与汇总的程序聚合。数据全部来自已有接口，前端不自造判定。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { useFinal } from "../bench/useFinal.js";
import { selfCheckWhy, signChain } from "../bench/workbench.js";
import { fmtTime } from "../localDate.js";
import { STATUS, current, heatRows, HEAT_COLS, level, sourceRefs } from "../pages/FactsPage.jsx";
import { Legend, Ring } from "./charts.jsx";
import { askConfirm } from "./ConfirmDialog.jsx";
import { EmptyState, RelLink, StatusChip } from "./kit.jsx";
import { ReviewPane } from "./Workbench.jsx";

const base = (code) => `/project/${encodeURIComponent(code)}`;
const PAGE = 20;
const needsYou = (f) => f.fact_status === "pending" || f.fact_status === "evidence" || !!f.conflict;
const ACT = { submit: "提交签署", sign: "签署", return: "退回", resign: "补签" };
const OBS = [["meets", "符合"], ["partly", "部分"], ["fails", "不符合"], ["not_seen", "未看到"]];
// 汇报 PPT 里随差距报告各域结论变化的那一页：SlidesPage.jsx SLIDES["n3-slides"] 管理层版第 6 页“分领域差距”
// （SlidesPage 按需加载，这里不静态引入，免得把材料页拖进本块）
const DOMAIN_PAGE = 6;

function useGet(fn, deps) {
  const [v, setV] = useState(null);
  useEffect(() => {
    let live = true;
    Promise.resolve().then(fn).then((x) => { if (live) setV(x); }).catch(() => { if (live) setV(null); });
    return () => { live = false; };
  }, deps);   // eslint-disable-line react-hooks/exhaustive-deps
  return v;
}

// 领域 × 来源热图：行 = 控制域，列 = 问卷 / 访谈 / 资料 / 观察；格内为事实条数，红框 = 有冲突
export function DomSrcSvg({ list }) {
  const rows = heatRows(list);
  const W = 120, C = 58, H = 24, top = 22;
  const h = top + Math.max(1, rows.length) * H + 4;
  const max = Math.max(1, ...rows.flatMap(([, cs]) => cs.map(([n]) => n)));
  return (
    <svg viewBox={`0 0 ${W + C * HEAT_COLS.length} ${h}`} width={W + C * HEAT_COLS.length} height={h} role="img"
      aria-label={`领域 × 来源 · 事实条数（${rows.length} 个领域）`}>
      {HEAT_COLS.map((c, j) => <text key={c} x={W + C * j + C / 2} y="14" textAnchor="middle" fontSize="11" fill="var(--tx3)">{c}</text>)}
      {rows.length === 0 && <text x="0" y={top + 16} fontSize="12" fill="var(--tx3)">还没有事实</text>}
      {rows.map(([d, cs], i) => (
        <g key={d}>
          <text x="0" y={top + i * H + 16} fontSize="12" fill="var(--tx2)">{d.length > 9 ? `${d.slice(0, 9)}…` : d}</text>
          {cs.map(([n, bad], j) => (
            <g key={HEAT_COLS[j]}>
              <title>{`${d} · ${HEAT_COLS[j]} ${n} 条${bad ? " · 有冲突" : ""}`}</title>
              <rect x={W + C * j + 2} y={top + i * H + 2} width={C - 4} height={H - 4} rx="3" fill={n ? "var(--cyan)" : "var(--s3)"}
                fillOpacity={n ? 0.15 + (0.55 * n) / max : 1} stroke={bad ? "var(--crim)" : "none"} strokeWidth={bad ? 2 : 0} />
              {n > 0 && <text x={W + C * j + C / 2} y={top + i * H + 16} textAnchor="middle" fontSize="11" fill="var(--tx)">{n}</text>}
            </g>
          ))}
        </g>
      ))}
    </svg>
  );
}

function confParts(list) {
  const n = (lv) => list.filter((f) => level(f) === lv).length;
  return [
    { label: "高置信", value: n("高"), color: "var(--ok)" },
    { label: "中置信", value: n("中"), color: "var(--tx3)" },
    { label: "低置信（待你确认）", value: n("低"), color: "var(--amber)" },
  ];
}

function FactsTable({ list, all }) {
  const [page, setPage] = useState(0);
  const rows = [...list].sort((a, b) => Number(needsYou(b)) - Number(needsYou(a)));
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const at = Math.min(page, pages - 1);
  const shown = rows.slice(at * PAGE, at * PAGE + PAGE);
  return (
    <div aria-label="事实清单">
      <div className="tbl-wrap">
        <table className="u-tbl" aria-label="事实清单表">
          <thead><tr><th>事实</th><th>领域</th><th>来源</th><th>置信</th><th>处理</th></tr></thead>
          <tbody>
            {shown.map((f) => (
              <tr key={f.id} className={needsYou(f) ? "wb-mine" : undefined}>
                <td>{f.label || f.text}</td>
                <td>{f.domain || "未分域"}</td>
                <td className="sub">{sourceRefs(f, all)}{f.respondent_role ? ` · ${f.respondent_role}` : ""}</td>
                <td>{level(f)}{f.conflict ? " · 冲突" : ""}</td>
                <td>{(STATUS[f.fact_status] || [f.fact_status || "—"])[0]}</td>
              </tr>
            ))}
            {!shown.length && <tr><td colSpan={5} className="sub">还没有事实：回收与汇总完成后程序自动生成事实清单。</td></tr>}
          </tbody>
        </table>
      </div>
      <div className="row mt6" aria-label="事实分页">
        <span className="sub">第 {rows.length ? at * PAGE + 1 : 0}–{at * PAGE + shown.length} 条 / 共 {rows.length} 条</span>
        {pages > 1 && <button type="button" className="u-btn sm" disabled={at === 0} onClick={() => setPage(at - 1)}>上一页</button>}
        <button type="button" className="u-btn sm" disabled={at >= pages - 1} title={at >= pages - 1 ? "已是最后一页" : undefined}
          onClick={() => setPage(at + 1)}>下一页</button>
      </div>
    </div>
  );
}

function Summary({ dg }) {
  const sv = dg?.survey || { conflicts: [], unanswered: [] };
  const trig = [
    ...(sv.conflicts || []).map((x) => [x.control, "部门间矛盾", x.qid, "已转追问"]),
    ...(sv.unanswered || []).map((x) => [x.control, "不清楚 / 未答", `${x.qid}${x.dept ? ` · ${x.dept}` : ""}`, "已转追问"]),
  ];
  const iv = dg?.interview || [];
  const ob = dg?.observe || [];
  const empty = (n, t) => <tr><td colSpan={n} className="sub">{dg ? t : "读取中…"}</td></tr>;
  return (
    <section className="pnl pad mt8" aria-label="项目级汇总">
      <div className="sb wrap"><h3 className="h2">项目级汇总</h3><span className="sub">程序聚合 · 事实可追到台账与场次</span></div>
      <div className="tbl-wrap">
        <table className="u-tbl" aria-label="问卷触发">
          <thead><tr><th>控制项</th><th>触发</th><th>来源</th><th>去向</th></tr></thead>
          <tbody>
            {trig.map(([c, t, s, to]) => (
              <tr key={`${t}-${s}`}><td>{c}</td><td><span className={`u-chip ${t === "部门间矛盾" ? "c-r" : "c-a"}`}>{t}</span></td><td>{s}</td><td>{to}</td></tr>
            ))}
            {!trig.length && empty(4, "问卷没有矛盾或未答项")}
          </tbody>
        </table>
      </div>
      <div className="mt8"><div className="tbl-wrap">
        <table className="u-tbl" aria-label="访谈要点按部门聚合">
          <thead><tr><th>控制项</th><th>要点（按部门聚合）</th><th>证据线索</th><th>客户意见</th></tr></thead>
          <tbody>
            {iv.map((g) => (
              <tr key={g.checkpoint}>
                <td>{g.checkpoint}</td>
                <td>{g.points.map((x) => `${x.statement}（${x.dept || "—"}）`).join("；")}</td>
                <td className="sub">{g.points.map((x) => x.state_name).filter(Boolean).join("、") || "—"}{g.points.some((x) => x.leads) ? ` · 线索 ${g.points.reduce((s, x) => s + (x.leads || 0), 0)} 条` : ""}</td>
                <td className="sub">—</td>
              </tr>
            ))}
            {!iv.length && empty(4, "还没有访谈要点")}
          </tbody>
        </table>
      </div></div>
      <div className="mt8"><div className="tbl-wrap">
        <table className="u-tbl" aria-label="观察结果">
          <thead><tr><th>观察</th>{OBS.map(([, n]) => <th key={n}>{n}</th>)}</tr></thead>
          <tbody>
            {ob.map((r) => <tr key={r.checkpoint}><td>{r.checkpoint}</td>{OBS.map(([k]) => <td key={k} className="mono">{r.counts?.[k] || 0}</td>)}</tr>)}
            {!ob.length && empty(5, "还没有观察记录")}
          </tbody>
        </table>
      </div></div>
    </section>
  );
}

export default function MidPack({ p, dcode }) {
  const code = p.code;
  const b = base(code);
  const [tick, setTick] = useState(0);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const facts = useGet(() => api.surveyFacts(code), [code]);
  const dg = useGet(() => api.collect.digests(code), [code]);
  const d = useGet(() => api.deliverable(code, dcode), [code, dcode, tick]);
  const so = useGet(() => api.signoff(code, dcode), [code, dcode, tick]);
  const cm = useGet(() => api.comments(code, dcode), [code, dcode]);
  const members = useGet(() => api.members(code), [code]);
  const fin = useFinal(code, dcode);
  const list = current(facts);
  const parts = confParts(list);
  const mine = list.filter(needsYou).length;
  const conflicts = list.filter((f) => f.conflict).length;
  const comments = (cm?.items || []);
  const openCm = comments.filter((x) => x.status === "open").length;
  const secs = d?.sections || [];
  const stale = secs.find((s) => s.stale);
  const goSec = (stale || secs[0])?.seq;
  const signed = (so?.status || d?.status) === "signed";
  const chain = signChain(Array.isArray(members) ? members : [], { depth: p.depth, drafter: "Agent" });
  const t = d?.totals || {};
  const review = {
    comments: comments.slice(0, 6).map((x) => ({ who: x.source_name || "评审", text: `${x.seq != null ? `第 ${x.seq} 章 · ` : ""}${x.text}` })),
    basis: [
      { label: `事实清单 · ${list.length} 条`, to: `${b}/n3-report?part=facts` },
      ...(d ? [{ label: `证据引用 ${t.evidence || 0} 处` }, { label: `知识条目 ${t.knowledge || 0} 处` }, { label: `推断 ${t.inferred || 0} 处` }] : []),
      ...(t.unresolved ? [{ label: `来源未落实 ${t.unresolved} 处` }] : []),
    ],
    versions: [
      ...(d ? [{ v: `当前 · 修订 ${d.revision}`, note: `${d.updated_by || "—"} ${fmtTime(d.updated_at, { short: true })}` }] : []),
      ...(so?.history || []).slice(-3).reverse().map((h) => ({ v: `${ACT[h.action] || h.action} · 修订 ${h.revision} · ${fmtTime(h.created_at, { short: true })}`, note: h.actor })),
    ],
  };
  const pendingReview = fin.level === "review" && fin.pending > 0;
  const scWhy = selfCheckWhy(fin.selfCheck);   // issue 2477：定稿前置“草稿通过自检”
  const finalize = useCallback(async () => {
    if (!(await askConfirm({ title: "定稿中期材料？", risk: "定稿后只读，进入评审签署链（起草 → 复核 → 签署）；改过来自上游的段落，定稿前会逐条问是否写回项目全景。", okText: "定稿" }))) return;
    setBusy(true); setMsg("");
    try { await fin.finalize(); setMsg("已定稿，进入评审签署链"); setTick((x) => x + 1); } catch (e) { setMsg(e?.message || "定稿失败"); } finally { setBusy(false); }
  }, [fin]);
  const toReport = () => document.getElementById("mid-report")?.scrollIntoView?.({ behavior: "smooth" });

  return (
    <section className="col g8" aria-label="中期材料">
      <div className="pnl hero wrap" aria-label="中期材料概览">
        <div>
          <div className="cap">领域 × 来源 · 事实条数（红框 = 有冲突）</div>
          <DomSrcSvg list={list} />
        </div>
        <Ring parts={parts} center={list.length} label={`置信度环 · 事实 ${list.length} 条`} />
        <div className="f1">
          <Legend parts={parts} />
          <div className="kpis mt8">
            <div className="u-kpi"><span className="cap">事实</span><div className="n">{list.length}</div><div className="d">来源只写到部门</div></div>
            <div className="u-kpi"><span className="cap">冲突</span><div className="n">{conflicts}</div><div className="d">部门说法不一</div></div>
            <div className="u-kpi"><span className="cap">待你确认</span><div className="n">{mine}</div><div className="d">低置信、缺证与冲突</div></div>
            <div className="u-kpi"><span className="cap">评审意见</span><div className="n">{openCm}</div><div className="d">待处理</div></div>
          </div>
        </div>
      </div>

      <div className="pnl pad" aria-label="待我处理">
        <div className="sb wrap">
          <span className="cap">待我处理</span>
          {signed ? <StatusChip tone="ok">已定稿 · 进入评审签署链</StatusChip> : fin.level === "exempt" ? <StatusChip>免级 · 程序产出</StatusChip> : (
            <button type="button" className="u-btn sm pri" disabled={busy || pendingReview || !d || !!scWhy}
              title={!d ? "差距报告还没读到" : pendingReview ? `还有 ${fin.pending} 段待审核` : scWhy || undefined} onClick={finalize}>定稿</button>
          )}
        </div>
        <ul className="lst">
          <li className="sb wrap"><span>事实清单 · {mine ? `低置信与冲突 ${mine} 条待你确认` : "没有待你确认的事实"}</span><RelLink to={`${b}/n3-report?part=facts`}>逐条确认</RelLink></li>
          <li className="sb wrap">
            <span>差距报告 · {stale ? `第 ${stale.seq} 章 ${stale.title}：${stale.stale}` : secs.length ? "各章待内部评审" : "还没有章节"}</span>
            <button type="button" className="u-btn sm" disabled={goSec == null} title={goSec == null ? "差距报告还没有章节" : undefined} onClick={toReport}>
              去审 {goSec != null ? `第 ${goSec} 章` : ""}</button>
          </li>
          <li className="sb wrap"><span>汇报 PPT · 第 {DOMAIN_PAGE} 页“分领域差距”随差距报告各域结论更新</span><RelLink to={`${b}/n3-report?part=slides`}>去改第 {DOMAIN_PAGE} 页</RelLink></li>
        </ul>
        {msg && <div className="sub mt6" role="status">{msg}</div>}
      </div>

      <div className="grid-main">
        <div className="pnl pad">
          {facts === null ? <div className="sub">读取事实清单…</div> : <FactsTable list={list} all={facts} />}
        </div>
        <div className="pnl pad"><ReviewPane tab={{ review }} chain={chain} /></div>
      </div>

      <Summary dg={dg} />
      {!list.length && facts !== null && <EmptyState title="还没有事实">回收与汇总完成后，程序把问卷、访谈、观察、资料汇成事实清单，再进差距报告。</EmptyState>}
    </section>
  );
}
