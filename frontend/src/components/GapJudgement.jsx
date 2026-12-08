import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";

// 差距判定清单（六期 A112 / #818，框架 v0.3 ⑪）：程序已对全部评估项初判打分，默认只看“需你看”；
// 人点选判定或再补证；不符合 / 部分符合自动出发现卡。理由由后台补（不上页面），未人判的一律标“待核对”。
// 只写差距分析、符合性初判。规则见 backend/app/project/gap_judgement.py。
const JUDGE = [["met", "符合"], ["partial", "部分符合"], ["unmet", "不符合"], ["na", "不适用"]];

function Item({ code, x, onDone }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function send(body) {
    setBusy(true);
    setError("");
    try {
      await api.gapJudge(code, x.fid, body);
      await onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <li className="card" aria-label={`评估项 ${x.fid}`}>
      <div className="sb">
        <span><span className="mono">{x.fid}</span> {x.domain} · {x.item}</span>
        <span className="row" style={{ gap: 6 }}>
          <span className="chip c-n">初判：{x.conclusion_label}{x.score != null ? `（${x.score}）` : ""}</span>
          {x.reason_labels.map((r) => <span key={r} className="chip c-a">{r}</span>)}
          {x.pending_check && <span className="chip c-r">待核对</span>}
        </span>
      </div>
      <div className="sub">{x.reason_text}</div>
      <div className="row" style={{ gap: 6, marginTop: 6, flexWrap: "wrap" }}>
        {JUDGE.map(([k, label]) => (
          <button key={k} className="btn sm" disabled={busy} onClick={() => send({ action: "judge", conclusion: k })}>{label}</button>
        ))}
        <button className="btn sm" disabled={busy} onClick={() => send({ action: "evidence" })}>再补证</button>
      </div>
      {error && <div className="sub" role="alert" style={{ color: "var(--crim)" }}>{error}</div>}
    </li>
  );
}

export default function GapJudgement({ code }) {
  const [v, setV] = useState(null);
  const [all, setAll] = useState(false);
  const [error, setError] = useState("");
  const asked = useRef(false);
  const load = useCallback(async () => {
    try {
      const d = await api.gapJudgement(code, all);
      setV(d);
      setError("");
      // 理由后台补：有需你看、还没补过就静默发起一次，失败不打扰（程序理由兜底）
      if (!asked.current && d.needs_review && !d.reasons_job?.status) {
        asked.current = true;
        api.gapReasons(code).catch(() => {});
      }
    } catch (e) {
      setError(e.message);
    }
  }, [code, all]);
  useEffect(() => { load(); }, [load]);
  if (error) return <section className="panel"><div className="sub" role="alert">{error}</div></section>;
  if (!v) return null;
  return (
    <section className="panel" aria-label="差距判定清单">
      <div className="sb">
        <h3>差距判定清单</h3>
        <span className="sub">共 {v.total} 项 · 需你看 {v.needs_review} · 已判 {v.judged}</span>
      </div>
      <label className="row" style={{ gap: 6 }}>
        <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />看全部评估项
      </label>
      {v.items.length === 0
        ? <div className="sub">{all ? "没有评估项" : "没有需要你看的评估项，其余已按程序初判"}</div>
        : <ul className="list">{v.items.map((x) => <Item key={x.fid} code={code} x={x} onDone={load} />)}</ul>}
      <details>
        <summary>发现卡 {v.cards.length} 张（不符合 / 部分符合，与差距分析报告发现表一致）</summary>
        <ul className="list">
          {v.cards.map((k) => (
            <li key={k.fid} className="card" aria-label={`发现卡 ${k.fid}`}>
              <div className="sb">
                <span><span className="mono">{k.fid}</span> {k.domain} · {k.gap}</span>
                <span className="row" style={{ gap: 6 }}>
                  <span className="chip c-n">{k.conclusion_label}</span>
                  {k.risk_level && <span className="chip c-a">风险{k.risk_level}</span>}
                </span>
              </div>
              <div className="sub">现状：{k.current || "—"} · 依据：{k.basis || "—"}</div>
              <div className="sub">影响：{k.impact || "—"} · 整改方向：{k.direction || "—"}</div>
            </li>
          ))}
        </ul>
        <Link className="btn sm" to={`/project/${encodeURIComponent(code)}/deliverables/D4`}>去差距分析报告发现表</Link>
      </details>
    </section>
  );
}
