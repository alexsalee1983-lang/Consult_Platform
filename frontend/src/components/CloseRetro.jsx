// 六期 #1230（54-v4 收尾 › 复盘与沉淀）：人日累积线（计划 / 合同 + 变更 / 实际）+ 客户回访 5 维雷达，每张图旁一句结论；
// 回访固定 5 题（D14，负责人 12-06“按照建议”、12-11 并入本单），交付总监电话回访后登记，只记评分与固定要点，不记客户原文。
import { useState } from "react";
import { api } from "../api.js";
import { Radar } from "./charts.jsx";
import { EmptyState } from "./kit.jsx";

const W = 560, H = 170, PAD = 24;
export const REVISIT_AXES = ["专业度", "能直接用", "响应沟通", "打扰少", "愿推荐"];
const light = (v) => (v >= 80 ? "ok" : v >= 60 ? "y" : "r");

// 人日累积：横轴周（0..weeks），纵轴人日；计划线 0 → 基准、合同 + 已生效变更为水平参考线、实际（接入后）为实线
export function mandayLines(md) {
  if (!md || !(md.base > 0)) return null;
  const top = md.base + (md.changes || 0);
  const actual = Array.isArray(md.actual) ? md.actual : null;
  const ymax = Math.max(top, ...(actual || [0])) * 1.1;
  const x = (w) => PAD + (w / md.weeks) * (W - 2 * PAD);
  const y = (v) => H - PAD - (v / ymax) * (H - 2 * PAD);
  const pts = (arr) => arr.map(([w, v]) => `${x(w).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  return {
    plan: pts([[0, 0], [md.weeks, md.base]]),
    contract: pts([[0, top], [md.weeks, top]]),
    actual: actual ? pts(actual.map((v, i) => [i, v])) : null,
    top,
  };
}

export function mandayConclusion(md) {
  if (!md || !(md.base > 0)) return "";
  const top = md.base + (md.changes || 0);
  const chg = md.changes ? `，已生效变更 +${md.changes} 人日，合同 + 变更 ${top} 人日` : "，没有生效的变更";
  if (!Array.isArray(md.actual) || !md.actual.length) return `计划 ${md.base} 人日${chg}；实际人日确认接入后在这里画实际线。`;
  const act = md.actual[md.actual.length - 1];
  const pct = Math.round(((act - md.base) / md.base) * 100);
  return `实际 ${act} 人日，${pct > 0 ? `超计划 ${pct}%` : pct < 0 ? `比计划少 ${-pct}%` : "与计划一致"}${chg}。`;
}

export function revisitConclusion(rec) {
  if (!rec) return "";
  const full = REVISIT_AXES.filter((_, i) => rec.radar[i] === 100);
  const low = REVISIT_AXES.map((a, i) => [a, rec.radar[i]]).filter(([, v]) => v < 80);
  const parts = [full.length ? `${full.join("、")}满分` : "没有满分项"];
  if (low.length) parts.push(`${low.map(([a, v]) => `“${a}”${v / 20} 分`).join("、")}要关注`);
  parts.push(rec.points.length ? `改进要点 ${rec.points.length} 条，转变更评估或后续机会` : "没有改进要点");
  return `${parts.join("；")}。`;
}

function MandayChart({ md }) {
  const l = mandayLines(md);
  return (
    <section className="pnl pad f1 mw0" aria-label="人日累积">
      <div className="row g14">
        <b>人日累积（计划 / 合同 + 变更 / 实际）</b>
        <span className="sub"><i className="od-lg" />计划 <i className="od-lg done" />实际</span>
      </div>
      {l ? (
        <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="人日累积线">
          <line x1={PAD} y1={H - PAD} x2={W - PAD} y2={H - PAD} stroke="var(--ln2)" />
          <polyline points={l.contract} fill="none" stroke="var(--tx2)" strokeWidth="1.5" strokeDasharray="3 3" />
          <polyline points={l.plan} fill="none" stroke="var(--tx3)" strokeWidth="2" strokeDasharray="6 4" />
          {l.actual && <polyline points={l.actual} fill="none" stroke="var(--cyan)" strokeWidth="2.5" strokeLinejoin="round" />}
        </svg>
      ) : <EmptyState title="还没有人日数据">立项档位未定基准人日时不画线。</EmptyState>}
      <div className="sub tx2">{mandayConclusion(md)}</div>
    </section>
  );
}

function RevisitRadar({ rec }) {
  return (
    <section className="pnl pad mw0" aria-label="客户回访 5 维">
      <b>客户回访 5 维</b>
      {rec ? (
        <>
          <div className="row" style={{ justifyContent: "center" }}>
            <Radar label="客户回访雷达" size={190} pad={34}
              items={REVISIT_AXES.map((axis, i) => ({ axis, score: rec.radar[i], light: light(rec.radar[i]) }))} />
          </div>
          <div className="sub tx2">{revisitConclusion(rec)}</div>
        </>
      ) : <EmptyState title="还没有回访">结项会后交付总监电话回访 5 题，登记后这里出雷达。</EmptyState>}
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
      <div className="row mt8"><button className="btnp" disabled={busy} onClick={save}>{rv.record ? "保存回访" : "登记回访"}</button></div>
    </section>
  );
}

export default function CloseRetro({ code, summary, revisit, onDone }) {
  const rec = revisit?.record;
  return (
    <>
      <div className="row g14 mb12" style={{ alignItems: "stretch" }}>
        <MandayChart md={summary?.mandays} />
        <RevisitRadar rec={rec} />
      </div>
      {rec && rec.points.length > 0 && (
        <ul className="lst sub" aria-label="回访改进要点">
          {rec.points.map((k) => <li key={k}>{revisit.points.find((x) => x.key === k)?.text || k}</li>)}
        </ul>
      )}
      {revisit?.can_edit && <RevisitForm code={code} rv={revisit} onDone={onDone} />}
    </>
  );
}
