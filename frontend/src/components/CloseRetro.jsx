// 六期 #1230（54-v4 收尾 › 复盘与沉淀）；issue 1334 按底稿 f-retro 改：① 计划 vs 实际（数字卡）+ ③ 客户回访逐项评分，
// issue 1531（A231，v7 p59-wrapup）起图另放 RetroCharts：改动率趋势、回访雷达（4 个评分项）。回访固定 5 题（D14，负责人 12-06“按照建议”、12-11 并入本单），
// 交付总监电话回访后登记，只记评分与固定要点，不记客户原文。
// issue 1339：补 ② 三问 + 团队补充、⑤ 后续机会；④ 沉淀候选（原 Retro.jsx）并入本页，布局按底稿 ① / ②③⑤ 两栏 / ④。
import { useState } from "react";
import { api } from "../api.js";
import { EmptyState } from "./kit.jsx";
import RetroCandidates from "./RetroCandidates.jsx";
import RetroCharts from "./RetroCharts.jsx";
import { Opportunities, RetroAnswers } from "./RetroAnswers.jsx";

const pct = (r) => `${Math.round(r * 100)}%`;

// ① 计划 vs 实际：结项清单 retro_summary 的周期、签字前改动率、变更单（#2012 人日下线，缺的项不出卡）+ 返工轮次、回流时效（缺数写暂无）
export function planActual(s) {
  if (!s) return [];
  const cards = [];
  const c = s.cycle;
  if (c) {
    const delta = c.delta_days > 0 ? `超 ${c.delta_days} 天` : c.delta_days < 0 ? `提前 ${-c.delta_days} 天` : "按计划";
    cards.push({ cap: "周期（天）", num: `${c.actual_days} / ${c.planned_days}`, sub: `${delta}${c.end_source === "today" ? "（未结项，算到今天）" : ""}` });
  }
  const er = s.edit_rate;
  if (er) cards.push({ cap: "签字前改动率", num: er.rate == null ? "暂无" : pct(er.rate), sub: er.chapters ? `共 ${er.chapters} 章，进档位校准` : "还没有签字稿" });
  const co = s.change_orders;
  if (co) cards.push({ cap: "变更单", num: `${co.total}`, sub: `生效 ${co.effective}` });
  // issue 2425（工序 v2 6.14 ②、v10 p59-wrapup）：返工轮次、回流时效；后端字段由线1补，没给或非数时写“暂无”
  if (!cards.length && !s.rework && !s.backflow) return cards;
  const rw = s.rework || {};
  const bf = s.backflow || {};
  const ok = (n) => typeof n === "number" && Number.isFinite(n);
  const cnt = (n, u) => (ok(n) && n > 0 ? ` · 共 ${n} ${u}` : "");
  cards.push({ cap: "返工轮次", num: ok(rw.avg_rounds) ? rw.avg_rounds.toFixed(1) : "暂无", sub: `每份材料平均${cnt(rw.materials, "份")}` });
  cards.push({ cap: "回流时效", num: ok(bf.avg_days) ? `${bf.avg_days.toFixed(1)} 天` : "暂无", sub: `会后到提交${cnt(bf.count, "次")}` });
  return cards;
}

function PlanActual({ s }) {
  const cards = planActual(s);
  return (
    <section aria-label="计划 vs 实际">
      <div className="cap mb8">① 计划 vs 实际</div>
      {cards.length ? (
        <div className="kpis">
          {cards.map((k) => (
            <div key={k.cap} className="pnl pad"><span className="cap">{k.cap}</span><span className="kpi-v">{k.num}</span>
              <div className="sub">{k.sub}</div></div>
          ))}
        </div>
      ) : <EmptyState title="还没有计划与实际数据">立项档位和计划周数定下后，这里出计划与实际对照。</EmptyState>}
    </section>
  );
}

// ③ 客户回访：底稿逐项列评分（4 项 1～5 分 + 是否愿意推荐）
function RevisitScores({ rv }) {
  const rec = rv?.record;
  return (
    <section className="pnl pad mw0 f1" aria-label="客户回访">
      <b>③ 客户回访（结项会“回收”里记录，交付总监复核）</b>
      {rec ? (
        <>
          <ul className="lst mt8" aria-label="回访评分">
            {rv.questions.map((q) => (
              <li key={q.key} className="sb"><span>{q.text}</span>
                <b>{q.key === "recommend" ? (rec.recommend ? "是" : "否") : rec.scores[q.key]}</b></li>
            ))}
          </ul>
          {rec.points.length > 0 && (
            <div className="sub" aria-label="回访改进要点">
              客户改进意见 {rec.points.length} 条：{rec.points.map((k) => rv.points.find((x) => x.key === k)?.text || k).join("；")} → 转变更评估或后续机会
            </div>
          )}
        </>
      ) : <EmptyState title="还没有回访">结项会后交付总监电话回访 5 题，登记后这里列出评分。</EmptyState>}
    </section>
  );
}

function RevisitForm({ code, rv, onDone }) {
  const init = rv.record || { scores: { pro: 5, usable: 5, comm: 5, burden: 5 }, recommend: true, points: [] };
  const [scores, setScores] = useState(init.scores);
  const [recommend, setRecommend] = useState(init.recommend);
  const [points, setPoints] = useState(init.points);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const scored = rv.questions.filter((q) => q.key !== "recommend");

  async function save() {
    setBusy(true);
    setError("");
    try {
      await api.revisit(code, { scores, recommend, points });
      await onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="pnl pad" aria-label="登记客户回访">
      <b>{rv.record ? "修改客户回访" : "登记客户回访"}（固定 5 题，交付总监电话回访）</b>
      <div className="row g8 wrap mt8">
        {scored.map((q) => (
          <label key={q.key} className="sub">{q.text}{q.key === "burden" ? "（5 = 几乎不打扰）" : ""}{" "}
            <select className="sm" aria-label={q.text} value={scores[q.key]}
              onChange={(e) => setScores({ ...scores, [q.key]: Number(e.target.value) })}>
              {[5, 4, 3, 2, 1].map((n) => <option key={n} value={n}>{n} 分</option>)}
            </select>
          </label>
        ))}
        <span className="sub">是否愿意推荐{" "}
          <label><input type="radio" name="revisit-rec" checked={recommend} onChange={() => setRecommend(true)} /> 是</label>{" "}
          <label><input type="radio" name="revisit-rec" checked={!recommend} onChange={() => setRecommend(false)} /> 否</label>
        </span>
      </div>
      <div className="row g8 wrap mt8" aria-label="改进要点">
        <span className="sub">改进要点（只选固定项，不记客户原文）</span>
        {rv.points.map((x) => (
          <label key={x.key} className="sub">
            <input type="checkbox" checked={points.includes(x.key)}
              onChange={(e) => setPoints(e.target.checked ? [...points, x.key] : points.filter((k) => k !== x.key))} /> {x.text}
          </label>
        ))}
      </div>
      {error && <div className="err" role="alert">{error}</div>}
      <div className="row mt8"><button className="u-btn pri" disabled={busy} onClick={save}>{rv.record ? "保存回访" : "登记回访"}</button></div>
    </section>
  );
}

export default function CloseRetro({ code, summary, revisit, retro, isManager, onDone }) {
  const [hasAnswers, setHasAnswers] = useState(false);
  return (
    <>
      <PlanActual s={summary} />
      <RetroCharts summary={summary} revisit={revisit} />
      <div className="ck2 mt8">
        <RetroAnswers code={code} onLoaded={(a) => setHasAnswers(a.started)} />
        <div className="col g6 mw0">
          {revisit && <RevisitScores rv={revisit} />}
          <section className="pnl pad"><Opportunities code={code} /></section>
        </div>
      </div>
      {revisit?.can_edit && <RevisitForm code={code} rv={revisit} onDone={onDone} />}
      {retro
        ? <section className="pnl pad mt8"><RetroCandidates code={code} retro={retro} hasAnswers={hasAnswers} isManager={isManager} onDone={onDone} /></section>
        : <div className="sub">验收后进入复盘；复盘排在归档、数据处置之前（去标识候选要先从项目资料里取）。</div>}
    </>
  );
}
