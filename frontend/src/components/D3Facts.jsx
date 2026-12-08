// 五期 A60：D3 事实清单页的事实确认（从调研助手移来）。只放人要做的事：待你定的事实（确认或标待补证）、
// 补证回来的事实确认、自动确认事实的抽检。合并、自动确认在后台，不展示。
// 待补证不影响 D3 签署；D4 引用到待补证事实的发现自动标“把握不大”。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";

export default function D3Facts({ code, tick }) {
  const [facts, setFacts] = useState(null);
  const [spots, setSpots] = useState([]);
  const [roles, setRoles] = useState({});      // 事实 id → 确认人角色
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    api.surveyFacts(code).then(setFacts).catch(() => setFacts([]));
    api.surveySpotChecks(code).then(setSpots).catch(() => setSpots([]));
  }, [code]);
  useEffect(() => { load(); }, [load, tick]);

  async function run(fn) {
    setBusy(true);
    setError("");
    try {
      await fn();
      load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  if (!facts) return null;
  const todo = facts.filter((f) => f.kind === "closed" && f.fact_status === "pending");
  const waiting = facts.filter((f) => f.kind === "closed" && f.fact_status === "evidence");
  if (!todo.length && !waiting.length && !spots.length) return null;
  const role = (f) => (roles[f.id] || "").trim();
  const confirmRow = (f) => (
    <>
      <input aria-label="确认人角色" className="inp" style={{ width: 150 }} maxLength={32} placeholder="确认人角色" value={roles[f.id] || ""}
        onChange={(e) => setRoles({ ...roles, [f.id]: e.target.value })} />
      <button className="btn sm" disabled={busy || !role(f)} onClick={() => run(() => api.confirmSurveyFact(code, f.id, role(f)))}>确认</button>
    </>
  );
  return (
    <section className="pnl pad" aria-label="事实确认">
      <div className="sb">
        <span className="cap">事实确认</span>
        <span className="sub">待你定 {todo.length} · 待补证 {waiting.length}</span>
      </div>
      {error && <div className="err" role="alert">{error}</div>}
      {todo.map((f) => (
        <div key={f.id} className="row" style={{ flexWrap: "wrap" }}>
          <span className="mono sub">{f.qid}</span>
          <span className="sub">{f.respondent_role}：{f.label}</span>
          {f.conflict && <span className="chip c-a">跨角色矛盾</span>}
          {confirmRow(f)}
          <button className="btn sm" disabled={busy} onClick={() => run(() => api.needEvidence(code, f.id))}>向客户要补证</button>
        </div>
      ))}
      {waiting.length > 0 && (
        <>
          <span className="sub">待补证不影响调研事实清单签署；差距分析报告引用到的发现自动标“把握不大”，补证回来后在这里确认。</span>
          {waiting.map((f) => (
            <div key={f.id} className="row" style={{ flexWrap: "wrap" }}>
              <span className="mono sub">{f.qid}</span>
              <span className="sub">{f.respondent_role}：{f.label}</span>
              <span className="chip c-a">待补证</span>
              {confirmRow(f)}
            </div>
          ))}
        </>
      )}
      {spots.map((f) => (
        <div key={`s${f.id}`} className="row" style={{ flexWrap: "wrap" }}>
          <span className="chip">抽检</span>
          <span className="sub">{f.respondent_role}：{f.label}</span>
          <button className="btn sm" disabled={busy} onClick={() => run(() => api.spotCheck(code, f.id, true))}>没问题</button>
          <button className="btn sm" disabled={busy} onClick={() => run(() => api.spotCheck(code, f.id, false))}>有问题，退回重定</button>
        </div>
      ))}
    </section>
  );
}
