// 六期 A109 / C11 现场本场（现场访谈 › 现场；#1204 接前端）：填受访角色（写角色不写姓名）→ 取访谈记录锁（同一场同时只一人写，
// 心跳续期，锁在别人手上告诉在谁手上；离线后重新上线可接管并提示合并）→ 按提纲卡逐题快捷点选，带现场提示与追问建议
// （程序规则，断网也能看）→ 备注、观察、其他要点离开输入框即实时打码（命中机密级整句换成打码标记，不保存原文）
// → 结束本场：程序整理内部纪要 I-xx、观察 O-xx，“要证据”进资料催收，与自评冲突进访谈后待确认；结束即释放锁。
import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { StatusChip } from "./kit.jsx";

const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
const msg = (e) => (typeof e?.message === "string" ? e.message : "操作失败");

export default function OnsiteSession({ code }) {
  const [role, setRole] = useState("");
  const [s, setS] = useState(null);             // {role, day, view, lock}
  const [rec, setRec] = useState({});           // qid -> {pick, note, conflict}
  const [obs, setObs] = useState({});           // qid -> text
  const [extra, setExtra] = useState("");
  const [masked, setMasked] = useState([]);
  const [held, setHeld] = useState("");
  const [done, setDone] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const cur = useRef(null);
  cur.current = s;

  // 心跳：持锁期间按 TTL 的一半续期；离开本页释放
  useEffect(() => {
    if (!s) return undefined;
    const t = setInterval(() => { api.onsiteLock(code, s.role, s.day).catch((e) => setErr(msg(e))); }, (s.lock.ttl || 300) * 500);
    return () => clearInterval(t);
  }, [code, s]);
  useEffect(() => () => { const c = cur.current; if (c) api.onsiteUnlock(code, c.role, c.day).catch(() => {}); }, [code]);

  const start = async (resume = false) => {
    const r = role.trim();
    const day = today();
    setBusy(true);
    setErr("");
    setHeld("");
    setDone(null);
    try {
      const lock = await api.onsiteLock(code, r, day, resume);
      const view = await api.onsiteView(code, r);
      setRec({});
      setObs({});
      setExtra("");
      setMasked([]);
      setS({ role: r, day, view, lock });
    } catch (e) {
      if (e.status === 409) setHeld(msg(e)); else setErr(msg(e));
    } finally { setBusy(false); }
  };
  const quit = async () => {
    const c = s;
    setS(null);
    if (c) await api.onsiteUnlock(code, c.role, c.day).catch(() => {});
  };
  // 实时打码：离开输入框时过机密级检测，命中的句子换成打码标记写回输入框
  const mask = async (text, put) => {
    if (!text.trim()) return;
    try {
      const r = await api.onsiteMask(code, text);
      if (r.masked) { put(r.text); setMasked((m) => [...new Set([...m, ...r.categories])]); }
    } catch (e) { setErr(msg(e)); }
  };
  const setQ = (qid, patch) => setRec((x) => ({ ...x, [qid]: { pick: "", note: "", conflict: false, ...x[qid], ...patch } }));
  const picks = Object.entries(rec).filter(([, v]) => v.pick).map(([qid, v]) => ({ qid, pick: v.pick, note: v.note, conflict: v.conflict }));
  const finish = async () => {
    setBusy(true);
    setErr("");
    try {
      const observations = Object.entries(obs).filter(([, t]) => t.trim()).map(([qid, text]) => ({ qid, text }));
      const r = await api.onsiteFinish(code, { role: s.role, day: s.day, picks, observations, extra });
      setDone(r);
      setS(null);
    } catch (e) { setErr(msg(e)); } finally { setBusy(false); }
  };

  if (!s) {
    return (
      <section className="pnl pad mb12" aria-label="现场本场">
        <h2 className="h2">现场本场</h2>
        <div className="row wrap">
          <input className="inp" aria-label="受访角色" placeholder="受访角色，如 科技部负责人（不写姓名）" maxLength={32} value={role} onChange={(e) => setRole(e.target.value)} />
          <button type="button" className="btnp" disabled={busy || !role.trim()} onClick={() => start(false)}>开始本场</button>
          <span className="sub">同一场同时只一人记录</span>
        </div>
        {held && (
          <div className="note-amber" role="alert">{held}
            <div className="row mt8"><button type="button" className="btn sm" disabled={busy} onClick={() => start(true)}>我离线后重新上线，接管本场</button></div>
          </div>
        )}
        {done && (
          <div className="pnl pad mt8" role="status" aria-label="本场已结束">
            本场已结束：内部纪要 <b className="mono">{done.interview}</b>
            {done.observations.length > 0 && <>，观察 <span className="mono">{done.observations.map((o) => o.code).join("、")}</span></>}
            ；{done.counts.questions} 题，进资料催收 {done.counts.to_collection} 题，进访谈后待确认 {done.counts.to_issues} 题。
          </div>
        )}
        {err && <div className="err" role="alert">{err}</div>}
      </section>
    );
  }

  const v = s.view;
  return (
    <section className="pnl pad mb12" aria-label="现场本场">
      <div className="sb">
        <h2 className="h2">本场 · {v.role} · {s.day.slice(5)}</h2>
        <span className="row">
          <StatusChip tone="ok">记录锁在你手上</StatusChip>
          {masked.length > 0 && <StatusChip tone="warn">已打码：{masked.join("、")}</StatusChip>}
        </span>
      </div>
      {s.lock.merge_hint && <div className="note-amber" role="status">{s.lock.merge_hint}</div>}
      <div className="sub">{v.purpose}{v.minutes ? ` · 约 ${v.minutes} 分钟` : ""}{v.derived_from ? ` · 提纲按“${v.derived_from}”派生` : ""}</div>
      <ol className="lst" aria-label="主问题">
        {v.questions.map((q) => {
          const r = rec[q.qid] || {};
          return (
            <li key={q.qid} aria-label={`题 ${q.qid}`}>
              <div><b>{q.text}</b> <span className="sub mono">{q.qid}{q.control ? ` · ${q.control}` : ""}</span></div>
              {q.prompts.map((t) => <div key={t.text} className={t.kind === "conflict" ? "note-amber" : "sub"}>{t.text}</div>)}
              <div className="row wrap" role="group" aria-label={`点选 ${q.qid}`}>
                {v.picks.map((p) => (
                  <button key={p.key} type="button" className={r.pick === p.key ? "btnp" : "btn sm"} aria-pressed={r.pick === p.key}
                    onClick={() => setQ(q.qid, { pick: p.key })}>{p.label}</button>
                ))}
                <label className="sub"><input type="checkbox" checked={!!r.conflict} onChange={(e) => setQ(q.qid, { conflict: e.target.checked })} /> 与自评不一致</label>
              </div>
              {r.pick && (q.suggestions[r.pick] || []).length > 0 && (
                <ul className="lst sub" aria-label="追问建议">{q.suggestions[r.pick].map((t) => <li key={t}>{t}</li>)}</ul>
              )}
              <input className="inp w100" aria-label={`备注 ${q.qid}`} placeholder="备注（离开输入框自动打码）" maxLength={2000} value={r.note || ""}
                onChange={(e) => setQ(q.qid, { note: e.target.value })} onBlur={(e) => mask(e.target.value, (t) => setQ(q.qid, { note: t }))} />
            </li>
          );
        })}
      </ol>
      {v.observation_points.length > 0 && (
        <>
          <h3 className="h2 fs3">现场观察</h3>
          {v.observation_points.map((o) => (
            <label key={o.qid} className="sub">{o.text}
              <input className="inp w100" aria-label={`观察 ${o.qid}`} maxLength={2000} value={obs[o.qid] || ""}
                onChange={(e) => setObs({ ...obs, [o.qid]: e.target.value })} onBlur={(e) => mask(e.target.value, (t) => setObs((x) => ({ ...x, [o.qid]: t })))} />
            </label>
          ))}
        </>
      )}
      <label className="sub">其他要点
        <textarea className="inp w100" rows={3} aria-label="其他要点" maxLength={2000} value={extra}
          onChange={(e) => setExtra(e.target.value)} onBlur={(e) => mask(e.target.value, setExtra)} />
      </label>
      <div className="row mt8">
        <button type="button" className="btnp" disabled={busy || !picks.length} onClick={finish}>结束本场（已点选 {picks.length} / {v.questions.length}）</button>
        <button type="button" className="btn sm" disabled={busy} onClick={quit}>放弃并释放记录锁</button>
      </div>
      {err && <div className="err" role="alert">{err}</div>}
    </section>
  );
}
