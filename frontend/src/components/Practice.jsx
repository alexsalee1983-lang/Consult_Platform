import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";

// 六期 issue 1251：练习项目（54-v4 PRACTICE，项目交付整体框架十七节第 16 项）——我的项目底部。
// 每人一份虚拟 BANK-A 副本，预置到“中期汇报前”；8 步引导直达项目内页面；可重置；不计入组合、人日、指标。
// 勾选进度只存在浏览器本地（不写库），重置时一并清空。
const KEY = (code) => `practice-steps:${code}`;
const load = (code) => { try { return JSON.parse(localStorage.getItem(KEY(code)) || "[]"); } catch { return []; } };
const save = (code, v) => { try { if (v) localStorage.setItem(KEY(code), JSON.stringify(v)); else localStorage.removeItem(KEY(code)); } catch { /* 本地存不了只影响勾选记忆 */ } };

export default function Practice() {
  const [st, setSt] = useState(null);
  const [done, setDone] = useState([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  useEffect(() => {
    let live = true;
    Promise.resolve().then(() => api.practice()).then((d) => {
      if (!live) return;
      setSt(d);
      if (d.code) setDone(load(d.code));
    }).catch(() => live && setSt(null));
    return () => { live = false; };
  }, []);
  if (!st) return null;

  const reset = async () => {
    setBusy(true); setMsg("");
    try {
      const d = await api.resetPractice();
      save(d.code, null);
      setSt(d); setDone([]);
      setMsg(st.code ? `已重置到“${d.preset}”初始数据` : `已准备好练习项目（${d.preset}）`);
    } catch (e) {
      setMsg(e.message || "重置失败，请稍后再试");
    } finally { setBusy(false); }
  };
  const toggle = (n) => {
    const next = done.includes(n) ? done.filter((x) => x !== n) : [...done, n];
    setDone(next);
    save(st.code, next);
  };
  const base = st.code ? `/project/${encodeURIComponent(st.code)}` : "";

  return (
    <section className="pnl" aria-label="练习项目" style={{ marginTop: 14, borderColor: "var(--cyan)" }}>
      <div className="row wrap">
        <b>{st.label}</b>
        <span className="u-chip c-n">不计入组合、人日、指标</span>
        <span className="f1" />
        {st.code
          ? <>
              <button className="u-btn" disabled={busy} onClick={reset}>重置</button>
              <Link className="u-btn pri" to={base}>进入练习</Link>
            </>
          : <button className="u-btn pri" disabled={busy} onClick={reset}>开始练习</button>}
      </div>
      <div className="sub" style={{ marginTop: 8, lineHeight: 1.9 }}>
        给新人和新功能试用：预置一套跑到“{st.preset}”的完整虚拟数据，带 8 步引导；做错可随时重置；只用虚拟客户，不接触真实数据。
      </div>
      {msg && <div className="sub" role="status" style={{ marginTop: 6 }}>{msg}</div>}
      {st.code && (
        <div aria-label="8 步引导" style={{ marginTop: 8 }}>
          <div className="sub">已完成 {done.length} / {st.steps.length}</div>
          <ol className="row wrap g12" style={{ margin: "6px 0 0", paddingLeft: 18 }}>
            {st.steps.map((s) => (
              <li key={s.n} style={{ marginRight: 14 }}>
                <label className="row g6">
                  <input type="checkbox" checked={done.includes(s.n)} onChange={() => toggle(s.n)} aria-label={`第 ${s.n} 步已完成`} />
                  <Link to={s.page ? `${base}/${s.page}` : base}>{s.name}</Link>
                </label>
              </li>
            ))}
          </ol>
        </div>
      )}
    </section>
  );
}
