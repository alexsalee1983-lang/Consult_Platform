import { useEffect, useState } from "react";
import { api } from "../api.js";

// #1299：承接上一期项目，只承接去标识结论（上一期严格保护项目摘要卡里去标识检查“通过”的评估项、现状、数量级）。
// 立项时没选上一期项目就不显示；不显示现场证据编号和原文。
export default function Carryover({ code }) {
  const [d, setD] = useState(null);
  useEffect(() => { api.carryover(code).then(setD).catch(() => setD(null)); }, [code]);
  if (!d || !d.predecessor) return null;
  return (
    <section className="pnl pad mt8" aria-label="承接上一期">
      <div className="sb"><span className="cap">承接上一期 · {d.predecessor}</span><span className="mono">{d.withheld || d.cards.length} 条</span></div>
      <div className="sub">{d.note}{d.skipped ? `；另有 ${d.skipped} 张去标识检查未通过，不承接` : ""}</div>
      {d.cards.length > 0 && (
        <ul className="lst">
          {d.cards.map((c, i) => (
            <li key={i}><b>{c.item}</b>{c.magnitude ? <span className="sub"> · {c.magnitude}</span> : null}<div className="sub">{c.finding}</div></li>
          ))}
        </ul>
      )}
    </section>
  );
}
