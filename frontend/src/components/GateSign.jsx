// 按关口合签（五期 A76，issue #679）：驾驶舱输出页“待你做”里，同一关口的几份待签交付件合成一行，项目经理一次签完。
// 签署记录与审计仍每份一条、写签分离照旧（后端逐份走原签署）；任一份不能签则整批不签，这里列出各份原因。
import { useState } from "react";
import { api } from "../api.js";
import { can } from "../allowed.js";
import { askConfirm } from "./ConfirmDialog.jsx";
import { SIGN_PLEDGE } from "../delivModes.js";
import { delivName } from "../delivNames.js";   // #1089：界面只写中文名（#920 遗留）   // 六期 A150（#965 LD4）：签署先列清单 + 责任声明再确认

const nameOf = (x) => delivName(x.deliverable, x.title);
// 后端原因以内部编号开头（“D3 提交后有修改…”），名字已在前面列出，去掉编号免得露 D1～D8
const reasonText = (x) => x.reasons.map((r) => String(r).replace(/^D[1-8](?!\d)\s*/, "")).join("；");

export default function GateSign({ code, g, i = 0, onSigned }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const items = error?.items || g.items;
  const bad = items.filter((x) => x.reasons?.length);
  const ready = g.ready && !error;
  const sign = async () => {
    const names = g.items.map(nameOf).join("、");
    if (!(await askConfirm({ title: `签署关口 ${g.phase + 1} · ${g.name} 的 ${g.items.length} 份？`,
      risk: `将签：${names}；阻断问题 0。${SIGN_PLEDGE}`, okText: "确认签署" }))) return;
    setBusy(true);
    setError(null);
    api.gateSign(code, g.phase, `关口 ${g.phase + 1} · ${g.name} 合签`)
      .then(() => onSigned?.())
      .catch((e) => setError({ msg: e.detail?.items ? "有交付件不能签，整批未签" : e.message || "签署失败", items: e.detail?.items }))
      .finally(() => setBusy(false));
  };
  return (
    <li className="todo" style={{ "--i": i, flexWrap: "wrap" }} data-gate={g.phase}>
      <span className="u-chip c-n">关口合签</span>
      <span className="f1">关口 {g.phase + 1} · {g.name}：{g.items.map(nameOf).join("、")} 一次签完</span>
      {can(g, "sign")
        ? <button type="button" className="u-btn sm" disabled={!ready || busy} onClick={sign}>{busy ? "签署中…" : `签 ${g.items.length} 份`}</button>
        : <span className="sub">待项目经理签署</span>}
      {(bad.length > 0 || error) && (
        <ul className="lst" style={{ flexBasis: "100%" }} aria-label="不能签的原因">
          {error && <li className="sub err" role="alert">{error.msg}</li>}
          {bad.map((x) => <li key={x.deliverable} className="sub">{nameOf(x)} {reasonText(x)}</li>)}
        </ul>
      )}
    </li>
  );
}
