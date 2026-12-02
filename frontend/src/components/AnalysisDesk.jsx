import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api, DELIV_STATUS } from "../api.js";
import ConfirmCard from "./ConfirmCard.jsx";

// 分析页专家判断台（五期 A74，负责人 12-02）：只放专家要做的判断，Agent 与后台工作不上页面。
// 版式按 A75 统一：状态一行 → 待你做（六类判断 + 签 D3/D4 入口）→ 判断记录默认折叠。
// 六类判断与规则见 backend/app/project/analysis_desk.py；成熟度图在 D4 交付件页。
const CONCL = { met: "符合", partial: "部分符合", unmet: "不符合", insufficient: "证据不足", na: "不适用" };
const dpage = (code, d) => `/project/${encodeURIComponent(code)}/deliverables/${d}`;

function FindingJudge({ code, x, group, onDone }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [pr, setPr] = useState(x.priority);
  const [cur, setCur] = useState(x.current);
  const [rec, setRec] = useState(x.recommendation);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function send(body) {
    setBusy(true);
    setError("");
    try {
      await api.deskAction(code, x.fid, body);
      setOpen(false);
      await onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  const draft = x.status === "draft";
  return (
    <li className="card" aria-label={`发现 ${x.fid}`}>
      <div className="sb">
        <span><span className="mono">{x.fid}</span> {x.domain} · {x.item}</span>
        <span className="row" style={{ gap: 6 }}>
          <span className="chip c-n">{CONCL[x.conclusion] || x.conclusion || "—"}</span>
          {x.priority && <span className="chip c-a">优先级{x.priority}</span>}
          {x.doubt && <span className="chip c-r">把握不大</span>}
        </span>
      </div>
      <div className="sub">现状：{x.current || "—"}</div>
      {group === "priority" && <div className="sub">规则优先级（影响 × 可能性）：{x.rule_priority}，当前标为 {x.priority}</div>}
      {group === "unsure" && <div className="sub">{x.doubt ? "所依事实还在等客户补证" : "没有证据编号"}</div>}
      <div className="row" style={{ gap: 6, marginTop: 6, flexWrap: "wrap" }}>
        {group === "evidence" && <Link className="btn sm" to={dpage(code, "D3")}>补证</Link>}
        {(group === "unsure" || (group === "evidence" && draft)) && (
          <button className="btn sm" disabled={busy || !draft} onClick={() => send({ action: "confirm" })}>认可</button>
        )}
        {group === "priority" && <button className="btn sm" aria-expanded={open} onClick={() => setOpen(!open)}>例外说明</button>}
        {group === "wording" && (
          <>
            <button className="btn sm" aria-expanded={open} onClick={() => setOpen(!open)}>改口径</button>
            <button className="btn sm" disabled={busy} onClick={() => send({ action: "wording", keep: true })}>保持原文</button>
          </>
        )}
      </div>
      {open && group === "priority" && (
        <div style={{ display: "grid", gap: 6, marginTop: 6 }}>
          <label className="sub">优先级 <select className="sm" aria-label="优先级" value={pr} onChange={(e) => setPr(e.target.value)}>
            {["高", "中", "低"].map((v) => <option key={v} value={v}>{v}{v === x.rule_priority ? "（规则）" : ""}</option>)}
          </select></label>
          <textarea aria-label="例外理由" rows={2} placeholder="为什么与规则不同（4～200 字）" value={reason} onChange={(e) => setReason(e.target.value)} />
          <div><button className="btnp" disabled={busy || reason.trim().length < 4}
            onClick={() => send({ action: "exception", reason, priority: pr })}>提交例外说明</button></div>
        </div>
      )}
      {open && group === "wording" && (
        <div style={{ display: "grid", gap: 6, marginTop: 6 }}>
          <textarea aria-label="现状（客户口径）" rows={2} value={cur} onChange={(e) => setCur(e.target.value)} />
          <textarea aria-label="整改建议（客户口径）" rows={2} value={rec} onChange={(e) => setRec(e.target.value)} />
          <div><button className="btnp" disabled={busy || (cur === x.current && rec === x.recommendation)}
            onClick={() => send({ action: "wording", fields: { current: cur, recommendation: rec } })}>保存口径</button></div>
        </div>
      )}
      {error && <div className="sub" role="alert" style={{ color: "var(--crim)" }}>{error}</div>}
    </li>
  );
}

function Item({ code, x, group, evidence, onDone }) {
  if (x.row === "card") return <ConfirmCard c={x} evidence={evidence[String(x.id)]} onDone={onDone} />;
  if (x.row === "facts") {
    return (
      <li className="card sb" aria-label="事实">
        <span>{x.text}</span>
        <Link className="btn sm" to={dpage(code, "D3")}>{group === "unsure" ? "确认" : group === "conflict" ? "定案" : "补证"}</Link>
      </li>
    );
  }
  return <FindingJudge code={code} x={x} group={group} onDone={onDone} />;
}

export default function AnalysisDesk({ code }) {
  const [v, setV] = useState(null);
  const [error, setError] = useState("");
  const [ev, setEv] = useState({});
  const load = useCallback(async () => {
    try {
      setV(await api.analysisDesk(code));
      setError("");
    } catch (e) {
      setError(e.message);
    }
    api.cardEvidence(code).then((r) => setEv(r.evidence || {})).catch(() => setEv({}));
  }, [code]);
  useEffect(() => { load(); }, [load]);
  if (!v) return <div className="pnl pad sub">{error || "读取中"}</div>;
  const groups = v.groups.filter((g) => g.items.length);
  return (
    <>
      <div className="pnl pad sb" aria-label="状态">
        <span>
          {v.sign.map((s) => (
            <span key={s.code} style={{ marginRight: 12 }}>{s.code} <span className={`chip ${DELIV_STATUS[s.status]?.cls || "c-n"}`}>{s.exists ? DELIV_STATUS[s.status]?.label || s.status : "未列入"}</span></span>
          ))}
        </span>
        <span className="sub">待你判断 <span className="mono" style={{ color: "var(--amber)" }}>{v.open}</span> 项 · 其中卡签署 <span className="mono">{v.gate}</span></span>
      </div>

      <section className="pnl pad" aria-label="待你做">
        <div className="sb"><h2 className="h2">待你做</h2><span className="sub">只列要你判断的事；平台已做的不在这里</span></div>
        {groups.length === 0 && v.other.length === 0 && <div className="sub">六类判断都处理完了</div>}
        {groups.map((g) => (
          <section key={g.key} aria-label={g.name} style={{ marginTop: 10 }}>
            <div className="sb"><span className="cap">{g.name} · <span className="mono">{g.items.length}</span></span><span className="sub">动作：{g.action}</span></div>
            <ul className="lst">{g.items.map((x) => <Item key={x.key} code={code} x={x} group={g.key} evidence={ev} onDone={load} />)}</ul>
          </section>
        ))}
        {v.other.length > 0 && (
          <section aria-label="其他待确认" style={{ marginTop: 10 }}>
            <div className="sb"><span className="cap">其他待确认 · <span className="mono">{v.other.length}</span></span></div>
            <ul className="lst">{v.other.map((x) => <ConfirmCard key={x.key} c={x} evidence={ev[String(x.id)]} onDone={load} />)}</ul>
          </section>
        )}
        <div className="row" aria-label="签署" style={{ gap: 8, marginTop: 12, flexWrap: "wrap" }}>
          {v.sign.filter((s) => s.exists).map((s) => (
            <Link key={s.code} className={s.blocking || s.status === "signed" ? "btn" : "btnp"} to={dpage(code, s.code)}
              style={{ display: "inline-flex", alignItems: "center", textDecoration: "none" }}>
              {s.status === "signed" ? `查看已签 ${s.code}` : `签 ${s.code}`}{s.blocking && s.status !== "signed" ? `（还有 ${s.blocking} 项判断）` : ""}
            </Link>
          ))}
        </div>
      </section>

      <details className="pnl pad" aria-label="判断记录">
        <summary>判断记录 <span className="mono">{v.history.length}</span></summary>
        <ul className="lst">
          {v.history.map((h) => (
            <li key={h.id} className="sb"><span><span className="chip c-n">{h.kind}</span> {h.title}</span>
              <span className="sub">{h.choice_text || h.choice || "已写意见"}{h.auto ? " · 平台按推荐处理" : ""}</span></li>
          ))}
          {v.history.length === 0 && <li className="sub">还没有判断记录</li>}
        </ul>
      </details>
    </>
  );
}
