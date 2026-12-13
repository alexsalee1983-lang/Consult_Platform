import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { notifyTodos } from "../cockpit/view.js";
import { api, DELETION_STATUS, RETENTION, TIER } from "../api.js";
import { Loading } from "../components/common.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import { askConfirm } from "../components/ConfirmDialog.jsx";
import { blockedReason, can } from "../allowed.js";
import { LIGHT_NAME, Radar } from "../components/charts.jsx";
import { kbLineLink } from "../kbWritable.js";

const DSTAT = [["signed", "已签署"], ["review", "待签署"], ["drafting", "编写中"], ["not_started", "未开始"]];

// 咨询业务负责人项目总览（决策记录 2026-11-15 方案 A）：只看全部项目的元数据，不看证据、交付件正文和对话；
// 只有本人是成员的项目可以进入驾驶舱
export default function Portfolio({ embedded = false }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { api.portfolio().then(setRows).catch((e) => setError(e.message)); }, []);
  const [early, setEarly] = useState([]);
  const [earlyError, setEarlyError] = useState("");       // 四期 A32：先行启动待确认 / 合同超期未签
  const [earlyLoaded, setEarlyLoaded] = useState(false);
  const loadEarly = () => api.earlyStarts().then((r) => { setEarly(r); setEarlyError(""); })
    .catch((e) => setEarlyError(e.message)).finally(() => setEarlyLoaded(true));   // A158：失败不当成“没有先行启动”
  useEffect(() => { loadEarly(); }, []);
  const [params] = useSearchParams();
  const rawFocus = params.get("focus") || "";
  const focus = rawFocus.startsWith("kb:") ? "" : rawFocus.replace(/^early:/, "");   // 六期 F2（LD5）：任务卡 ?focus=early:项目代号 高亮那一行
  const kbFocus = rawFocus.startsWith("kb:") ? rawFocus.slice(3) : "";            // #1128：?focus=kb:项目代号 知识取舍卡
  const approve = async (x) => {
    // 六期 A150（#965 LD5）：担责操作先确认，写明商务风险
    if (!(await askConfirm({ title: `确认 ${x.code} 先行启动？`,
      risk: `合同未签就投入人力是商务风险，由你担责；授权签署前项目不收客户资料。${x.code} · ${x.service} · 第 ${x.days} 天`,
      okText: "确认先行启动" }))) return;
    const code = x.code;
    try { await api.approveEarlyStart(code); notifyTodos(); } catch (e) { setError(e.message); }
    loadEarly();
  };
  return (
    <div className="col g12">
      {!embedded && <PageHeader cap="咨询业务负责人 · 仅负责人" title="项目总览" />}
      <div className="sub">全部项目的进度、交付件状态、保留期和删除情况（只有元数据）。项目内容只对项目成员开放；需要查看时请项目经理把你加入项目。</div>
      {error && <div className="err" role="alert">{error}</div>}
      {earlyError && <div className="err" role="alert">先行启动清单加载失败：{earlyError}</div>}
      {focus && earlyLoaded && !early.some((x) => x.code === focus && !x.approved) && (
        <section className="pnl pad sub" role="status">{focus} 的先行启动已确认，或已签合同。</section>)}
      <KbTradeoffs focus={kbFocus} />
      {early.length > 0 && (
        <section className="pnl pad" aria-label="先行启动">
          <h2 className="h2">先行启动（合同未签）</h2>
          <div className="sub">不签合同就投入人力是商务风险，须由部门负责人确认；授权签署前项目不收客户资料。</div>
          <ul className="lst">
            {early.map((x) => (
              <li key={x.code} className="sb" data-focus={focus === x.code || undefined}
                style={focus === x.code ? { outline: "2px solid var(--amber)", outlineOffset: 2 } : undefined}>
                <span><span className="mono">{x.code}</span> · {x.service} · 项目经理 {x.manager || "未指定"} · 第 {x.days} 天
                  {x.overdue && <span className="u-chip c-r ml6">已满 {x.escalate_days} 天未签合同</span>}</span>
                {x.approved ? <span className="u-chip c-g">已确认</span>
                  : can(x, "approve") ? <button className="u-btn sm" onClick={() => approve(x)}>确认先行启动</button>
                    : <span className="sub" role="note">{blockedReason(x, "approve")}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}
      {!rows && !error && <Loading />}
      {rows && !rows.length && <EmptyState title="还没有项目">到“我的项目”立项后，这里会列出全部项目的进度。</EmptyState>}
      {rows && rows.some((p) => !p.deleted) && <PortfolioCards rows={rows.filter((p) => !p.deleted)} />}
      {rows && rows.length > 0 && (
        <section className="pnl pad" aria-label="项目明细">
          <div className="tbl-wrap">
          <table className="tbl">
            <thead>
              <tr><th>项目</th><th>产品</th><th>档位</th><th>阶段</th><th>项目经理</th><th>成员</th><th>交付件</th><th>保留期</th><th>删除</th><th /></tr>
            </thead>
            <tbody>
              {rows.map((p) => {
                const t = TIER[p.tier] || TIER.standard;
                const r = RETENTION[p.retention_state] || RETENTION.active;
                const d = p.deletion_status && DELETION_STATUS[p.deletion_status];
                return (
                  <tr key={p.code} aria-disabled={!p.is_member || undefined} style={p.is_member ? undefined : { opacity: 0.5 }}>
                    <td className="mono">{p.code}{p.industry && <span className="sub"> · {p.industry}</span>}</td>
                    <td>{p.product_name}</td>
                    <td><span className={`u-chip ${t.cls}`}>{t.label}</span></td>
                    <td>{p.deleted ? "—" : `${p.phase_name || ""} 第 ${p.week}/${p.total_weeks} 周`}</td>
                    <td>{p.managers.join("、") || <span className="sub">未指定</span>}</td>
                    <td className="mono">{p.member_count}</td>
                    <td className="sub">{DSTAT.filter(([k]) => p.deliverables[k]).map(([k, n]) => `${n} ${p.deliverables[k]}`).join(" · ") || "—"}</td>
                    <td><span className={`u-chip ${r.cls}`}>{r.label}</span>{p.deletion_due_on && <span className="sub mono"> {p.deletion_due_on}</span>}</td>
                    <td>{d ? <span className={`u-chip ${d.cls}`}>{d.label}</span> : <span className="sub">—</span>}</td>
                    <td>{p.is_member && !p.deleted ? <Link className="u-btn sm" to={`/project/${encodeURIComponent(p.code)}`}>进入</Link> : <span className="sub">非成员</span>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          </div>
        </section>
      )}
    </div>
  );
}

// #1128：知识取舍卡（是否等补齐）由业务负责人决定，项目经理抄送、意见附在卡上；不拦立项
export function KbTradeoffs({ focus = "" }) {
  const [rows, setRows] = useState(null);
  const [err, setErr] = useState("");
  const load = () => api.kbTradeoffs().then((r) => { setRows(r); setErr(""); }).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, []);
  const decide = async (x, o) => {
    setErr("");
    try { await api.kbTradeoffDecide(x.code, o.key); notifyTodos(); } catch (e) { setErr(e.message); }
    load();
  };
  if (err && !rows) return <div className="err" role="alert">知识取舍清单加载失败：{err}</div>;
  if (!rows) return null;
  if (!rows.length) return focus ? <section className="pnl pad sub" role="status">{focus} 的知识取舍已决定，或不能写的章已补齐。</section> : null;
  return (
    <section className="pnl pad" aria-label="知识取舍">
      <h2 className="h2">知识取舍（是否等补齐）</h2>
      <div className="sub">项目有章节知识不能写，由你决定等补齐还是先开工；项目经理抄送，可补充意见。不拦立项。</div>
      {err && <div className="err" role="alert">{err}</div>}
      <ul className="lst">
        {rows.map((x) => (
          <li key={x.code} className="col g4" data-focus={focus === x.code || undefined}
            style={focus === x.code ? { outline: "2px solid var(--amber)", outlineOffset: 2 } : undefined}>
            <div className="sb">
              <span><span className="mono">{x.code}</span> · {x.service} · 项目经理 {x.manager || "未指定"} · {x.blocked} 章不能写 ·
                {x.expected_by ? ` 预计 ${x.expected_by} 补齐` : " 补齐日期未排"}
                {x.late && <span className="u-chip c-r ml6">晚于需要日期</span>}</span>
              {can(x, "decide") ? (
                <span>{x.options.map((o) => <button key={o.key} type="button" className="u-btn sm ml6" onClick={() => decide(x, o)}>{o.label}</button>)}</span>
              ) : <span className="sub" role="note">{blockedReason(x, "decide")}</span>}
            </div>
            {x.notes.map((n, i) => <div key={i} className="sub">项目经理 {n.by} 补充：{n.text}</div>)}
          </li>
        ))}
      </ul>
    </section>
  );
}

// 单 1250（54-v4 PORT）：组合视图——每个在办项目一张卡：五维健康雷达（凹进去的那一角就是问题）、进度%、下一关口、专家队列；
// 下方“知识可写情况”每项目一行，点开到健康总览。数据只取 GET /api/portfolio 的灯与计数（元数据），非成员卡片不可进入。
function PortfolioCards({ rows }) {
  return (
    <>
      <section className="pnl pad" aria-label="组合视图">
        <div className="row wrap"><b>组合视图</b><span className="f1" />
          <span className="sub">形状越饱满越健康；红虚线是警戒线，凹进去的那一角就是问题</span></div>
        <div className="pf-cards">{rows.map((p) => <PortfolioCard key={p.code} p={p} />)}</div>
      </section>
      <section className="pnl pad" aria-label="知识可写情况">
        <div className="row wrap"><b>知识可写情况</b><span className="sub">每个项目一行；点开到健康总览</span></div>
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>项目</th><th>产品</th><th>可写情况</th><th>备注</th></tr></thead>
            <tbody>{rows.map((p) => <KbRow key={p.code} p={p} />)}</tbody>
          </table>
        </div>
      </section>
    </>
  );
}

function PortfolioCard({ p }) {
  const radar = p.radar || [];
  const reds = radar.filter((x) => x.light === "r").length;
  const label = `${p.code} 五维：${radar.map((x) => `${x.axis}${LIGHT_NAME[x.light] || ""}`).join("、")}`;
  const body = (
    <>
      <div className="row"><b className="mono">{p.code}</b><span className="sub">{p.product_name}</span><span className="f1" />
        {reds > 0 && <span className="u-chip c-r">红灯 {reds}</span>}</div>
      <div className="pf-card-b">
        {radar.length ? <Radar items={radar} label={label} /> : <div className="sub">五维计算中</div>}
        <div className="col g4">
          <div className="sub">进度</div>
          <div className="row">
            <span className="bar f1" role="meter" aria-label="进度" aria-valuemin={0} aria-valuemax={100} aria-valuenow={p.progress || 0}>
              <i style={{ width: `${p.progress || 0}%` }} /></span>
            <b className="mono">{p.progress || 0}%</b>
          </div>
          <div className="sub">下一关口</div><div>{p.next_gate || "—"}</div>
          <div className="sub">专家队列</div><div>{p.expert_queue ? `${p.expert_queue} 条` : "—"}</div>
        </div>
      </div>
    </>
  );
  return p.is_member
    ? <Link to={`/project/${encodeURIComponent(p.code)}`} className="pnl pf-card" aria-label={`组合卡 ${p.code}`}>{body}</Link>
    : <div className="pnl pf-card" aria-label={`组合卡 ${p.code}`} aria-disabled="true" title="非成员：只看元数据，进入请项目经理把你加入项目">{body}</div>;
}

function KbRow({ p }) {
  const kb = p.kb;
  if (!kb) return <tr><td className="mono">{p.code}</td><td>{p.product_name}</td><td className="sub">—</td><td className="sub">—</td></tr>;
  const ok = kb.chapters - kb.knowledge_blocked;
  return (
    <tr>
      <td className="mono">{p.code}</td>
      <td>{p.product_name}</td>
      <td>{kb.defined
        ? <Link to={kbLineLink(kb)} title="按本项目产品、行业、地域对账，点开到健康总览对应格子">
          <span className={`u-chip ${kb.knowledge_blocked ? "c-a" : "c-g"}`}>可写 {ok} / {kb.chapters} 章</span></Link>
        : <span className="u-chip c-n">需求未定义</span>}</td>
      <td className="sub">{[p.tier === "strict" ? "严格档 · 不回流知识" : "", kb.knowledge_blocked ? `${kb.knowledge_blocked} 章不能写` : "",
        kb.client_missing ? `客户资料 ${kb.client_missing} 项未到` : ""].filter(Boolean).join(" · ") || "—"}</td>
    </tr>
  );
}
