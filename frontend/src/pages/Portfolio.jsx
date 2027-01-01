import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api, TIER } from "../api.js";
import { Loading } from "../components/common.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import { LIGHT_NAME } from "../components/charts.jsx";
import PortfolioGantt from "../components/PortfolioGantt.jsx";
import TeamLoad from "../components/TeamLoad.jsx";
import { delayedGate, isClosing, SEGS, weekOf } from "./portfolioView.js";

const DEPTH = { standard: "标准", deep: "深度" };

// 业务负责人项目总览（决策记录 2026-11-15 方案 A）：只看全部项目的元数据，不看证据、交付件正文和对话；
// 只有本人是成员的项目可以进入驾驶舱。
// 六期 issue 2007（60-v10 portfolio）：页头分段（全部 / 进行中 / 收尾）→ 四个 KPI → 项目与关口甘特 → 项目五灯表 + 团队负载。
// issue 2071（负责人 12-23）：先行启动、知识取舍迁到 我的任务›审批与认可（components/ApproveCards.jsx），本页不再放。
export default function Portfolio() {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { api.portfolio().then(setRows).catch((e) => setError(e.message)); }, []);
  const [seg, setSeg] = useState("all");
  const live = (rows || []).filter((p) => !p.deleted);   // 已删除的项目看“资料删除”页签
  const shown = live.filter(SEGS.find(([k]) => k === seg)[2]);
  return (
    <div className="col g12 pf-page">
      <PageHeader cap="我的项目 · 业务负责人" title="项目总览">
        <span className="u-seg" role="group" aria-label="项目分段">
          {SEGS.map(([k, n, f]) => (
            <button key={k} type="button" className={seg === k ? "on" : ""} aria-pressed={seg === k} onClick={() => setSeg(k)}>
              {n} {live.filter(f).length}</button>))}
        </span>
      </PageHeader>
      <div className="sub">全部项目的进度与关口（只有元数据）。项目内容只对项目成员开放；需要查看时请项目经理把你加入项目。</div>
      {error && <div className="err" role="alert">{error}</div>}
      {!rows && !error && <Loading />}
      {rows && !live.length && <EmptyState title="还没有项目">到“我的项目”立项后，这里会列出全部项目的进度。</EmptyState>}
      {live.length > 0 && <Kpis rows={live} />}
      {live.length > 0 && <Gates rows={shown} />}
      {live.length > 0 && (
        <div className="ch-pair c-3-2 pf-pair">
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
      <div className="row wrap"><h3 className="h2 fs3">项目与关口</h3><span className="f1" /><span className="sub">菱形 = 关口；虚线 = 预测</span></div>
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
      <h3 className="h2 fs3">项目</h3>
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
