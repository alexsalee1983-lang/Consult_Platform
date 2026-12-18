// 六期 A243（总成 v3.5 5.13.5、5.15.3；工序 v2 6.8；演示 v10 p59SumTpl）：中期材料工作台右栏“依据”页签的项目级汇总。
// 程序聚合、免审：问卷（受访角色、有效答案、矛盾、不清楚 / 未答与触发）、按检查点列问卷 / 访谈 / 观察 / 资料四类来源、
// 访谈与观察只列编号、角色、日期、标题（不显示正文）；事实清单每条点开可追到来源（问卷题号 · 访谈 I- · 观察 O- · 资料 D-）。
import { useEffect, useState } from "react";
import { api } from "../api.js";

const PARTS = [["q", "问卷"], ["i", "访谈"], ["o", "观察"]];
const join = (a) => (a?.length ? a.join("、") : "—");

export default function MidBasis({ code }) {
  const [d, setD] = useState(null);
  const [err, setErr] = useState("");
  const [part, setPart] = useState("q");
  useEffect(() => {
    let live = true;
    Promise.resolve().then(() => api.midBasis(code))
      .then((x) => { if (live) setD(x); })
      .catch((e) => { if (live) setErr(e?.message || "汇总读取失败"); });
    return () => { live = false; };
  }, [code]);
  if (err) return <div className="sub" role="status">{err}</div>;
  if (!d) return <div className="sub">读取项目级汇总…</div>;
  const q = d.questionnaire;
  const evs = part === "i" ? d.interviews : d.observations;
  return (
    <div className="col g8" aria-label="项目级汇总">
      <div className="sub">程序聚合 · 事实可追到问卷、场次与资料</div>
      <div className="u-tabs" role="tablist" aria-label="汇总类别">
        {PARTS.map(([k, n]) => (
          <button key={k} type="button" role="tab" aria-selected={part === k} className={part === k ? "on" : undefined} onClick={() => setPart(k)}>{n}</button>
        ))}
      </div>
      {part === "q" ? (
        <section aria-label="问卷汇总" className="col g4">
          <div className="row wrap">
            <span className="u-kpi"><span className="cap">受访角色</span><span className="n">{q.roles}</span></span>
            <span className="u-kpi"><span className="cap">有效答案</span><span className="n">{q.answered}</span></span>
            <span className="u-kpi"><span className="cap">矛盾</span><span className="n">{q.conflict}</span></span>
            <span className="u-kpi"><span className="cap">不清楚 / 未答</span><span className="n">{q.unclear}</span></span>
          </div>
          {q.triggers.length > 0 && (
            <div className="tbl-wrap">
              <table className="u-tbl" aria-label="触发">
              <thead><tr><th>检查点</th><th>触发</th><th>来源</th></tr></thead>
              <tbody>{q.triggers.map((t) => (
                <tr key={`${t.trigger}-${t.ref}`}><td>{t.control}</td>
                  <td><span className={`u-chip ${t.trigger === "部门间矛盾" ? "c-r" : "c-a"}`}>{t.trigger}</span></td><td>{t.ref}</td></tr>
              ))}</tbody>
            </table></div>
          )}
        </section>
      ) : (
        <section aria-label={`${part === "i" ? "访谈" : "观察"}汇总`}>
          {evs.length ? (
            <div className="tbl-wrap">
              <table className="u-tbl">
              <thead><tr><th>编号</th><th>{part === "i" ? "受访角色" : "观察"}</th><th>日期</th><th>检查点</th></tr></thead>
              <tbody>{evs.map((e) => (
                <tr key={e.code}><td>{e.code}</td><td>{part === "i" ? e.role || e.title : e.title}</td><td>{e.date || "—"}</td><td>{join(e.controls)}</td></tr>
              ))}</tbody>
            </table></div>
          ) : <div className="sub">暂无{part === "i" ? "访谈纪要" : "观察记录"}</div>}
        </section>
      )}
      <section aria-label="按检查点">
        <h4>按检查点</h4>
        {d.controls.length ? (
          <div className="tbl-wrap">
            <table className="u-tbl">
            <thead><tr><th>检查点</th><th>问卷</th><th>访谈</th><th>观察</th><th>资料</th></tr></thead>
            <tbody>{d.controls.map((r) => (
              <tr key={r.control}><td>{r.control}{r.domain ? <span className="sub"> · {r.domain}</span> : null}</td>
                <td>{join(r.q)}</td><td>{join(r.i)}</td><td>{join(r.o)}</td><td>{join(r.d)}</td></tr>
            ))}</tbody>
          </table></div>
        ) : <div className="sub">暂无</div>}
      </section>
      <section aria-label="事实来源">
        <h4>事实来源 · {d.facts.length} 条</h4>
        {d.facts.length ? d.facts.map((f) => (
          <details key={f.id} data-fact={f.id}>
            <summary>{f.qid} {f.label || "（开放题）"}{f.conflict && <span className="u-chip c-r">矛盾</span>}</summary>
            <ul className="lst">{f.sources.map((s) => <li key={`${s.kind}-${s.ref}`}>{s.label}</li>)}</ul>
          </details>
        )) : <div className="sub">暂无事实</div>}
      </section>
    </div>
  );
}
