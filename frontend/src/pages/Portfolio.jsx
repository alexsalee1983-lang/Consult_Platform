import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { notifyTodos } from "../cockpit/view.js";
import { api, TIER } from "../api.js";
import { Loading } from "../components/common.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import { askConfirm } from "../components/ConfirmDialog.jsx";
import { blockedReason, can } from "../allowed.js";
import { LIGHT_NAME } from "../components/charts.jsx";
import PortfolioGantt from "../components/PortfolioGantt.jsx";
import TeamLoad from "../components/TeamLoad.jsx";
import { delayedGate, isClosing, SEGS, weekOf } from "./portfolioView.js";

const DEPTH = { standard: "标准", deep: "深度" };

// 业务负责人项目总览（决策记录 2026-11-15 方案 A）：只看全部项目的元数据，不看证据、交付件正文和对话；
// 只有本人是成员的项目可以进入驾驶舱。
// 六期 issue 2007（60-v10 portfolio）：页头分段（全部 / 进行中 / 收尾）→ 四个 KPI → 项目与关口甘特 → 项目五灯表 + 团队负载。
// 先行启动、知识取舍两块是我的任务卡片 ?focus= 的落点，只在有待办时出现（差异清单写明保留理由）。
export default function Portfolio({ tabs = null }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { api.portfolio().then(setRows).catch((e) => setError(e.message)); }, []);
  const [early, setEarly] = useState([]);
  const [earlyError, setEarlyError] = useState("");       // 四期 A32：先行启动待确认 / 合同超期未签
  const [earlyLoaded, setEarlyLoaded] = useState(false);
  const loadEarly = () => api.earlyStarts().then((r) => { setEarly(r); setEarlyError(""); })
    .catch((e) => setEarlyError(e.message)).finally(() => setEarlyLoaded(true));   // A158：失败不当成“没有先行启动”
  useEffect(() => { loadEarly(); }, []);
  const [seg, setSeg] = useState("all");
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
  const live = (rows || []).filter((p) => !p.deleted);   // 已删除的项目看“资料删除”页签
  const shown = live.filter(SEGS.find(([k]) => k === seg)[2]);
  return (
    <div className="col g12">
      <PageHeader cap="我的项目 · 业务负责人" title="项目总览">
        <span className="u-seg" role="group" aria-label="项目分段">
          {SEGS.map(([k, n, f]) => (
            <button key={k} type="button" className={seg === k ? "on" : ""} aria-pressed={seg === k} onClick={() => setSeg(k)}>
              {n} {live.filter(f).length}</button>))}
        </span>
      </PageHeader>
      {tabs}
      <div className="sub">全部项目的进度与关口（只有元数据）。项目内容只对项目成员开放；需要查看时请项目经理把你加入项目。</div>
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
              <li key={x.code} className="sb" data-focus={focus === x.code || undefined}>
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
      {rows && !live.length && <EmptyState title="还没有项目">到“我的项目”立项后，这里会列出全部项目的进度。</EmptyState>}
      {live.length > 0 && <Kpis rows={live} />}
      {live.length > 0 && <Gates rows={shown} />}
      {live.length > 0 && (
        <div className="ch-pair c-3-2">
          <ProjectTable rows={shown} />
          <TeamLoad />
        </div>
      )}
    </div>
  );
}

// 四个 KPI：进行中（含严格保护数）、本周客户会、关口预测延后、待删除终确认
function Kpis({ rows }) {
  const act = rows.filter((r) => !isClosing(r));
  const strict = act.filter((r) => r.tier === "strict").length;
  const [lo, hi] = weekOf();
  const meets = rows.flatMap((r) => (r.week_meetings || []).filter((m) => m.date >= lo && m.date <= hi));
  const days = [...new Set(meets.map((m) => m.date.slice(5)))].sort();
  const late = rows.map((r) => [r, delayedGate(r)]).filter(([, g]) => g);
  const del = rows.filter((r) => r.deletion_status === "pending");
  const k = (cap, n, d, warn) => (
    <div className="u-kpi" aria-label={cap}><span className="cap">{cap}</span>
      <span className={`n${warn && n ? " tx-a" : ""}`}>{n}</span><span className="d">{d || "—"}</span></div>);
  return (
    <div className="kpis">
      {k("进行中", act.length, strict ? `含 ${strict} 个严格保护` : "")}
      {k("本周客户会", meets.length, days.join(" · "))}
      {k("关口预测延后", late.length, late.map(([r, g]) => `${r.code} ${g.stage}`).join("；"), true)}
      {k("待删除终确认", del.length, del.map((r) => r.code).join("、"), true)}
    </div>
  );
}

function Gates({ rows }) {
  const late = rows.map((r) => [r, delayedGate(r)]).filter(([, g]) => g);
  return (
    <section className="pnl pad" aria-label="项目与关口">
      <div className="row wrap"><b>项目与关口</b><span className="f1" /><span className="sub">菱形 = 关口；虚线 = 预测</span></div>
      <PortfolioGantt rows={rows} />
      <div className="sub"><b>结论：</b>{rows.length} 个项目中
        {late.length
          ? ` ${late.length} 个关口预测延后——${late.map(([r, g]) => `${r.code} ${g.stage}${g.predicted ? ` 由 ${g.planned.slice(5)} 顺延到 ${g.predicted.slice(5)}` : ""}`).join("；")}。`
          : "没有关口预测延后。"}</div>
    </section>
  );
}

// 项目五灯表：代号、产品、交付深度、数据保护、五灯、下一关口；非成员灰显、不可进入
const LAMP = { ok: "l-ok", y: "l-y", r: "l-r", g: "l-g" };
function ProjectTable({ rows }) {
  return (
    <section className="pnl pad" aria-label="项目明细">
      <b>项目</b>
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>代号</th><th>产品</th><th>交付深度</th><th>数据保护</th><th>五灯</th><th>下一关口</th></tr></thead>
        <tbody>
          {rows.map((p) => {
            const t = TIER[p.tier] || TIER.standard;
            const radar = p.radar || [];
            return (
              <tr key={p.code} aria-disabled={!p.is_member || undefined} className={p.is_member ? undefined : "op5"}>
                <td className="mono">{p.is_member ? <Link to={`/project/${encodeURIComponent(p.code)}`}>{p.code}</Link> : p.code}</td>
                <td>{p.product_name}</td>
                <td>{DEPTH[p.depth] || "—"}</td>
                <td><span className={`u-chip ${t.cls}`}>{t.label}</span></td>
                <td>{!p.is_member ? <span className="sub">非成员</span> : radar.length
                  ? <span className="row g4" aria-label={`${p.code} 五灯：${radar.map((x) => `${x.axis}${LIGHT_NAME[x.light] || ""}`).join("、")}`}>
                    {radar.map((x) => <span key={x.axis} className={`l ${LAMP[x.light] || "l-g"}`} title={`${x.axis}：${LIGHT_NAME[x.light] || ""}`} />)}</span>
                  : <span className="sub">计算中</span>}</td>
                <td>{p.next_gate || "—"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      </div>
      <div className="sub">五灯阈值上线后定。灯形：圆 = 正常，菱形 = 注意，叹号 = 要处理，虚线圈 = 没有数据。</div>
    </section>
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
      <div className="sub">项目有章节知识不能写，由你决定等补齐还是不等（按勉强写）；项目经理抄送，可补充意见。不拦立项。</div>
      {err && <div className="err" role="alert">{err}</div>}
      <ul className="lst">
        {rows.map((x) => (
          <li key={x.code} className="col g4" data-focus={focus === x.code || undefined}>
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
