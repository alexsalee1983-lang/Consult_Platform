// 六期 A240（总成 v3.5 5.13.4）全屏陪填：一屏一题，键盘 1～4 选项、5 不清楚、6 不适用、← / → 上 / 下一题；
// “有证据”只记会后收（提交时台账加应收）；按跳题条件自动跳；顶部进度条；断网存本机草稿，联网提交成功后清除。
// 程序执行，不调模型。入口 CoFillEntry 放在现场调研 › 场次会前（会上“打开陪填”，快捷键 P）。
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import * as R from "../cofill.js";

const offline = (e) => e && e.status === 0;

export default function CoFill({ code, session, onClose, onSubmitted }) {
  const mid = session.id;
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [answers, setAnswers] = useState({});
  const [i, setI] = useState(0);
  const [msg, setMsg] = useState("");
  const [net, setNet] = useState(true);
  const [busy, setBusy] = useState(false);
  const ref = useRef(null);

  useEffect(() => {
    let off = false;
    api.cofill(code, mid).then((d) => {
      if (off) return;
      const draft = R.loadDraft(code, mid);
      const a = R.initial(d.questions, draft);
      setData(d); setAnswers(a);
      setI(Number.isInteger(draft?.i) && draft.i < d.questions.length ? draft.i : R.firstOpen(d.questions, a));
    }, (e) => { if (!off) { setErr(e.message || "取题失败"); setNet(!offline(e)); } });
    return () => { off = true; };
  }, [code, mid]);

  const qs = data?.questions || [];
  const keep = useCallback((a, k, extra = {}) => {
    setAnswers(a); setI(k);
    R.saveDraft(code, mid, { answers: Object.fromEntries(Object.entries(a).filter(([, v]) => !v.saved)), i: k, ...extra });
  }, [code, mid]);

  const pick = (value) => {
    const q = qs[i];
    const a = { ...answers, [q.qid]: { value, evidence: !!answers[q.qid]?.evidence } };
    const n = R.step(qs, a, i, 1);
    keep(a, n < 0 ? i : n);
  };
  const evidence = () => {
    const q = qs[i];
    const cur = answers[q.qid] || { value: "" };
    keep({ ...answers, [q.qid]: { ...cur, evidence: !cur.evidence, saved: false } }, i);
    setMsg(cur.evidence ? "已取消“有证据”" : "已记“有证据 · 会后收”，提交时回收台账加一条应收（来源 = 本场）");
  };
  const go = (dir) => { const n = R.step(qs, answers, i, dir); if (n >= 0) keep(answers, n); };

  const submit = useCallback(async () => {
    const body = R.payload(qs, answers);
    if (!body.length) { setMsg("没有新答的题"); return; }
    setBusy(true);
    try {
      const r = await api.submitCofill(code, mid, body);
      R.clearDraft(code, mid);
      setNet(true);
      onSubmitted?.(r);
      onClose?.("已进问卷汇总，本场提纲“问卷带来的疑点”已刷新");
    } catch (e) {
      if (offline(e)) {
        setNet(false);
        R.saveDraft(code, mid, { answers: Object.fromEntries(Object.entries(answers).filter(([, v]) => !v.saved)), i, pending: true });
        setMsg("离线 · 答案保存在本机，联网后自动提交");
      } else setMsg(e.message || "提交失败");
    } finally { setBusy(false); }
  }, [qs, answers, code, mid, i, onClose, onSubmitted]);

  // 联网后自动提交断网时点过“提交”的草稿
  useEffect(() => {
    const on = () => { setNet(true); if (R.loadDraft(code, mid)?.pending && data) submit(); };
    window.addEventListener("online", on);
    return () => window.removeEventListener("online", on);
  }, [code, mid, data, submit]);

  useEffect(() => { ref.current?.focus(); }, [data]);

  const onKey = (e) => {
    e.stopPropagation();   // 全屏层独占键盘：不让场次页速记 1～5、收尾 Ctrl+Enter 等热键同时触发
    if (!data || busy || e.ctrlKey || e.metaKey || e.altKey || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
    if (e.key === "Escape") { e.preventDefault(); onClose?.(); return; }
    if (e.key === "ArrowLeft") { e.preventDefault(); go(-1); return; }
    if (e.key === "ArrowRight") { e.preventDefault(); go(1); return; }
    const v = qs[i] && R.valueForKey(qs[i], e.key);
    if (v) { e.preventDefault(); pick(v); }
  };

  const title = `陪填 · ${session.dept || data?.dept || "受访部门"}问卷`;
  if (!data) {
    return (
      <div className="cf-layer" role="dialog" aria-label={title}>
        <div className="cf-top"><b>{title}</b><span className="cf-sp" /><button className="u-btn sm" onClick={() => onClose?.()}>退出</button></div>
        <div className="cf-q"><p className="note">{err || "载入中…"}</p></div>
      </div>
    );
  }
  const q = qs[i];
  const a = q ? answers[q.qid] : null;
  const pr = R.progress(qs, answers);
  const last = R.step(qs, answers, i, 1) < 0;
  return (
    <div className="cf-layer" role="dialog" aria-label={title} tabIndex={-1} ref={ref} onKeyDown={onKey}>
      <div className="cf-top">
        <b>{title}</b>
        <span className={`u-chip ${net ? "c-g" : "c-a"}`}>{net ? "断网可用（本地草稿）" : "离线 · 记录保存在本机"}</span>
        <span className="cf-sp" />
        <span className="note">第 {i + 1} / {qs.length} 题 · 已答 {pr.done} / {pr.total}</span>
        <button className="u-btn sm" onClick={() => onClose?.()}>退出（草稿保留）</button>
      </div>
      <svg className="cf-bar" viewBox="0 0 100 4" preserveAspectRatio="none" role="progressbar"
        aria-valuenow={pr.done} aria-valuemin={0} aria-valuemax={pr.total}>
        <rect className="cf-bar-bg" x="0" y="0" width="100" height="4" />
        <rect className="cf-bar-fg" x="0" y="0" width={pr.total ? (pr.done / pr.total) * 100 : 0} height="4" />
      </svg>
      {!q ? <div className="cf-q"><p className="note">该问卷没有可陪填的封闭题。</p></div> : (
        <div className="cf-q">
          <div className="note">{q.checkpoint} · {q.qid}{q.roles.length ? ` · 建议填写：${q.roles.join("、")}` : ""}</div>
          <h2>{q.text}</h2>
          <div className="cf-opts">
            {q.options.map((o, k) => (
              <button key={o.key} className={`cf-o${a?.value === o.key ? " on" : ""}`} aria-pressed={a?.value === o.key}
                onClick={() => pick(o.key)}><em>{k + 1}</em>{o.label}</button>
            ))}
          </div>
          <div className="row cf-extra">
            {R.EXTRA.map(([v, t, k]) => (
              <button key={v} className={`u-btn sm${a?.value === v ? " on" : ""}`} aria-pressed={a?.value === v}
                onClick={() => pick(v)}>{k} · {t}</button>
            ))}
            <button className={`u-btn sm${a?.evidence ? " on" : ""}`} aria-pressed={!!a?.evidence} onClick={evidence}>
              有证据 · 会后收
            </button>
          </div>
          <div className="row cf-nav">
            <button className="u-btn sm" disabled={R.step(qs, answers, i, -1) < 0} onClick={() => go(-1)}>上一题</button>
            <span className="cf-sp" />
            {last
              ? <button className="u-btn pri" disabled={busy} onClick={submit}>{busy ? "提交中…" : "提交"}</button>
              : <button className="u-btn sm" onClick={() => go(1)}>下一题</button>}
          </div>
          {msg && <p className="note" role="status">{msg}</p>}
          <p className="note">键盘 1～4 选项，5 不清楚，6 不适用，← / → 上 / 下一题；选项满足跳题条件时自动跳过后续题。程序执行，不调模型。</p>
        </div>
      )}
    </div>
  );
}

// 会前入口“陪填问卷（N 题未答）”；会上 live 时显示“打开陪填”。快捷键 P 打开（总成附录键位）。
export function CoFillEntry({ code, session, live = false, onSubmitted }) {
  const [n, setN] = useState(null);
  const [open, setOpen] = useState(false);
  const [msg, setMsg] = useState("");
  const load = useCallback(() => {
    api.cofill(code, session.id).then((d) => setN(d.open ? d.unanswered : null), () => setN(null));
  }, [code, session.id]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (n === null) return undefined;
    const h = (e) => {
      if (open || e.ctrlKey || e.metaKey || e.altKey || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
      if (e.key === "p" || e.key === "P") { e.preventDefault(); setOpen(true); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [n, open]);
  if (n === null) return null;
  if (!live && n === 0 && !msg) return null;
  return (
    <div className="row cf-entry">
      {live || n === 0
        ? <button className="u-btn sm" onClick={() => setOpen(true)}>打开陪填</button>
        : <button className="u-btn sm pri" onClick={() => setOpen(true)}>陪填问卷（{n} 题未答）</button>}
      {msg && <span className="note" role="status">{msg}</span>}
      {open && (
        <CoFill code={code} session={session} onSubmitted={onSubmitted}
          onClose={(m) => { setOpen(false); if (m) { setMsg(m); load(); } }} />
      )}
    </div>
  );
}
