// 按关口合签（五期 A76，issue #679）：驾驶舱输出页“待你做”里，同一关口的几份待签交付件合成一行，项目经理一次签完。
// 签署记录与审计仍每份一条、写签分离照旧（后端逐份走原签署）；任一份不能签则整批不签，这里列出各份原因。
import { useState } from "react";
import { api } from "../api.js";
import { can } from "../allowed.js";

export default function GateSign({ code, g, i = 0, onSigned }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const items = error?.items || g.items;
  const bad = items.filter((x) => x.reasons?.length);
  const ready = g.ready && !error;
  const sign = () => {
    setBusy(true);
    setError(null);
    api.gateSign(code, g.phase, `关口 ${g.phase + 1} · ${g.name} 合签`)
      .then(() => onSigned?.())
      .catch((e) => setError({ msg: e.detail?.items ? "有交付件不能签，整批未签" : e.message || "签署失败", items: e.detail?.items }))
      .finally(() => setBusy(false));
  };
  return (
    <li className="todo" style={{ "--i": i, flexWrap: "wrap" }} data-gate={g.phase}>
      <span className="chip c-a">关口合签</span>
      <span style={{ flex: 1 }}>关口 {g.phase + 1} · {g.name}：{g.items.map((x) => x.deliverable).join("、")} 一次签完</span>
      {can(g, "sign")
        ? <button type="button" className="btn sm" disabled={!ready || busy} onClick={sign}>{busy ? "签署中…" : `签 ${g.items.length} 份`}</button>
        : <span className="sub">待项目经理签署</span>}
      {(bad.length > 0 || error) && (
        <ul className="lst" style={{ flexBasis: "100%" }} aria-label="不能签的原因">
          {error && <li className="sub" role="alert" style={{ color: "var(--crim)" }}>{error.msg}</li>}
          {bad.map((x) => <li key={x.deliverable} className="sub"><span className="mono">{x.deliverable}</span> {x.reasons.join("；")}</li>)}
        </ul>
      )}
      <span className="sub" style={{ flexBasis: "100%" }}>签署记录仍每份一条；谁写谁不签照旧</span>
    </li>
  );
}
