// 五期 A58：D2 调研包页的“现在要你做” + 生成依据（只有你知道的）+ 发布后收窄的现场访谈。
// D2 三件（资料清单、客户自评、现场访谈）由平台在 D1 签署后按依据生成，只读；要改就改这里的依据，平台重新生成。
// 生成、核对、比对过程不上页面（规则在后端 app/project/d2pack.py）。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";

export default function D2Pack({ code, tick, onChanged }) {
  const [st, setSt] = useState(null);
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [ok, setOk] = useState("");

  const load = useCallback(() => api.d2State(code).then((x) => {
    setSt(x);
    setForm({ focus: x.basis.focus, exclude: x.basis.exclude, interviewees: { ...x.basis.interviewees } });
  }).catch(() => setSt(null)), [code]);
  useEffect(() => { load(); }, [load, tick]);

  if (!st || !form) return null;

  async function save() {
    setBusy(true);
    setError("");
    setOk("");
    try {
      const x = await api.putD2Basis(code, { ...form, base_rev: st.basis.rev });
      setSt(x);
      setOk("已保存；启动包已签署时已按新依据重新生成");
      await onChanged?.();
    } catch (e) {
      setError(typeof e.message === "string" ? e.message : "保存失败");
    } finally {
      setBusy(false);
    }
  }

  const setName = (role, v) => setForm({ ...form, interviewees: { ...form.interviewees, [role]: v } });
  return (
    <>
      <section className="pnl pad" aria-label="现在要你做">
        <div className="sb"><span className="cap">现在要你做</span><span className="u-chip c-n">{st.status}</span></div>
        <ul className="lst">
          {st.todo.map((t) => <li key={t}>{t}</li>)}
          {st.todo.length === 0 && <li className="sub">暂时没有要你做的事</li>}
        </ul>
      </section>
      {st.editable && (
        <section className="pnl pad" aria-label="生成依据">
          <span className="cap">生成依据（只有你知道的）</span>
          <label className="sub">重点深挖
            <input value={form.focus} maxLength={500} onChange={(e) => setForm({ ...form, focus: e.target.value })} />
          </label>
          <label className="sub">不访谈范围
            <input value={form.exclude} maxLength={500} onChange={(e) => setForm({ ...form, exclude: e.target.value })} />
          </label>
          {!st.strict && st.roles.map((r) => (
            <label key={r} className="sub">受访人 · {r}
              <input value={form.interviewees[r] || ""} maxLength={20} placeholder="待填" onChange={(e) => setName(r, e.target.value)} />
            </label>
          ))}
          {st.strict && <div className="sub">严格保护不填受访人，排期只写角色，人员在客户现场约定。</div>}
          <div className="row">
            <button className="u-btn sm" disabled={busy} onClick={save}>保存依据</button>
            {ok && <span className="sub">{ok}</span>}
          </div>
          {error && <div className="err">{error}</div>}
        </section>
      )}
      {st.interview.length > 0 && (
        <section className="pnl pad" aria-label="现场访谈（已按回传收窄）">
          <span className="cap">现场访谈 · 已按客户回传收窄</span>
          {st.interview.map((r) => (
            <div key={r.role}>
              <div><b>{r.role}</b>{r.interviewed ? " · 已访谈" : ""}</div>
              <ul className="lst">{r.ask.map((q) => <li key={q.text}>{q.text}</li>)}</ul>
              {r.quick > 0 && <div className="sub">另有 {r.quick} 题只需对方确认一句（调研助手里一键过）</div>}
            </div>
          ))}
        </section>
      )}
    </>
  );
}
