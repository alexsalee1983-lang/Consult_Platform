import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { StatusChip } from "./kit.jsx";
import { bjToday } from "../localDate.js";

// 六期 #1232 第三批（收口 #1204 A109/C11 项目侧）：现场 › 访谈记录 在线记录本场。
// 受访写角色不写姓名；开始先取记录锁（同一场同一时刻只一人记录，心跳续锁），别人持锁时只能“离线后重新上线接管”并提示合并；
// 逐题点选 + 备注、现场观察（一行一条）、其他要点可先打码检查；结束本场由平台整理内部纪要，要证据的进资料催收、与自评冲突的进访谈后待确认。
const HEARTBEAT_MS = 120000;
const msg = (e, d) => (typeof e?.message === "string" && e.message) || d;

export default function OnsiteRecord({ code, today, onDone }) {
  const [role, setRole] = useState("");
  const [day, setDay] = useState(today || bjToday());
  const [s, setS] = useState(null);         // { view, lock }
  const [picks, setPicks] = useState({});   // qid → { pick, note }
  const [obs, setObs] = useState("");
  const [extra, setExtra] = useState("");
  const [masked, setMasked] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [held, setHeld] = useState(false);
  const [res, setRes] = useState(null);
  const live = useRef(null);
  useEffect(() => {
    if (!s) return undefined;
    const { r, d } = { r: s.view.role, d: day };
    live.current = { r, d };
    const t = setInterval(() => { api.onsiteLock(code, { role: r, day: d, resume: false }).catch(() => {}); }, HEARTBEAT_MS);   // 可忽略：锁心跳，下一拍再续；锁真被别人拿走时保存会报冲突
    return () => { clearInterval(t); if (live.current) api.onsiteUnlock(code, r, d).catch(() => {}); };   // 可忽略：离开页面时释放锁，失败由锁超时自动释放
  }, [s, code, day]);
  const run = async (fn, d) => {
    setBusy(true); setErr("");
    try { await fn(); } catch (e) { setErr(msg(e, d)); } finally { setBusy(false); }
  };
  const start = (resume) => run(async () => {
    const r = role.trim();
    let lock;
    try { lock = await api.onsiteLock(code, { role: r, day, resume }); } catch (e) { setHeld(true); throw e; }
    const view = await api.onsiteView(code, r);
    setHeld(false); setPicks({}); setRes(null); setS({ view, lock });
  }, "开始记录失败");
  const setPick = (qid, k, v) => setPicks((x) => ({ ...x, [qid]: { pick: "", note: "", ...x[qid], [k]: v } }));
  const chosen = s ? s.view.questions.filter((q) => picks[q.qid]?.pick) : [];
  const mask = () => run(async () => {
    const r = await api.onsiteMask(code, extra);
    setExtra(r.text); setMasked(r.masked ? r.categories : []);
  }, "打码检查失败");
  const finish = () => run(async () => {
    const r = await api.onsiteFinish(code, {
      role: s.view.role, day,
      picks: chosen.map((q) => ({ qid: q.qid, pick: picks[q.qid].pick, note: (picks[q.qid].note || "").trim() })),
      observations: obs.split("\n").map((t) => t.trim()).filter(Boolean).map((text) => ({ qid: "", text })),
      extra: extra.trim(),
    });
    live.current = null;
    setRes(r); setS(null); setObs(""); setExtra(""); setMasked(null);
    onDone?.(r);
  }, "结束本场失败");

  return (
    <section className="pnl pad mb8" aria-label="在线记录本场">
      <div className="row wrap">
        <b>在线记录本场</b>
        <span className="sub">受访写角色不写姓名；离线时现场填表，回来在“回收”导入</span>
      </div>
      {!s && (
        <div className="row wrap mt8">
          <input aria-label="受访角色" placeholder="受访角色（如 风险部负责人）" maxLength={32} value={role} onChange={(e) => setRole(e.target.value)} />
          <input type="date" aria-label="访谈日期" value={day} onChange={(e) => setDay(e.target.value)} />
          <button type="button" className="u-btn pri" disabled={busy || !role.trim() || !day} onClick={() => start(false)}>开始记录</button>
          {held && <button type="button" className="u-btn sm" disabled={busy} onClick={() => start(true)}>离线后重新上线接管</button>}
        </div>
      )}
      {err && <div className="err mt6" role="alert">{err}</div>}
      {res && (
        <div className="mt8" role="status">
          <StatusChip tone="ok">已生成内部纪要 {res.interview}</StatusChip>
          <span className="sub"> 题 {res.counts?.questions || 0} · 观察 {res.counts?.observations || 0} · 转资料催收 {res.counts?.to_collection || 0} · 转访谈后待确认 {res.counts?.to_issues || 0}</span>
        </div>
      )}
      {s && (
        <>
          <div className="row wrap mt8">
            <StatusChip tone="ok">记录锁在你手上</StatusChip>
            <span className="sub">{s.view.role} · {day}{s.view.purpose ? ` · ${s.view.purpose}` : ""}</span>
          </div>
          {s.lock?.merge_hint && <div className="mt6" role="note"><StatusChip tone="warn">{s.lock.merge_hint}</StatusChip></div>}
          <div className="mt8" aria-label="本场逐题"><div className="tbl-wrap">
            <table className="tbl" aria-label="本场逐题">
              <thead><tr><th align="left">题</th><th align="left">点选</th><th align="left">备注</th></tr></thead>
              <tbody>
                {s.view.questions.map((q) => (
                  <tr key={q.qid}>
                    <td><span className="mono">{q.qid}</span> {q.text}{q.control && <span className="sub mono"> {q.control}</span>}
                      {(q.prompts || []).filter((t) => t.kind === "conflict").map((t, i) => <div key={i}><StatusChip tone="warn">{t.text}</StatusChip></div>)}</td>
                    <td>
                      <select aria-label={`${q.qid} 点选`} value={picks[q.qid]?.pick || ""} onChange={(e) => setPick(q.qid, "pick", e.target.value)}>
                        <option value="">未问</option>
                        {s.view.picks.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
                      </select>
                    </td>
                    <td><input aria-label={`${q.qid} 备注`} maxLength={2000} value={picks[q.qid]?.note || ""} onChange={(e) => setPick(q.qid, "note", e.target.value)} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div></div>
          {s.view.observation_points?.length > 0 && <div className="sub mt6">观察点：{s.view.observation_points.map((o) => o.text).join("；")}</div>}
          <textarea className="mt8" aria-label="现场观察" rows={3} placeholder="现场观察，一行一条" value={obs} onChange={(e) => setObs(e.target.value)} />
          <textarea className="mt8" aria-label="其他要点" rows={3} placeholder="其他要点（可先打码检查）" value={extra} onChange={(e) => { setExtra(e.target.value); setMasked(null); }} />
          {masked && <div className="sub mt6">{masked.length ? `已打码：${masked.join("、")}` : "未命中机密级内容"}</div>}
          <div className="row mt8">
            <button type="button" className="u-btn sm" disabled={busy || !extra.trim()} onClick={mask}>打码检查</button>
            <span className="f1" />
            <span className="sub">已点选 {chosen.length} / {s.view.questions.length}</span>
            <button type="button" className="u-btn pri" disabled={busy || !chosen.length} onClick={finish}>结束本场</button>
          </div>
        </>
      )}
    </section>
  );
}
