// 待挂载池一条：选 Agent 给的候选控制项挂上（缺口与补齐页 ?kind=pool、确认低置信标签卡 /kb/card/low 共用）
import { useState } from "react";
import { api } from "../api.js";

export default function PoolEntry({ e, onDone }) {
  const [pick, setPick] = useState(e.candidates[0] || "");
  const [err, setErr] = useState("");
  return (
    <tr>
      <td>{e.product}</td>
      <td>{e.title}<div className="sub mono">{e.doc_id}</div></td>
      <td>
        <select className="sm" aria-label={`挂到控制项 ${e.doc_id}`} value={pick} onChange={(ev) => setPick(ev.target.value)}>
          {e.candidates.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      </td>
      <td>
        <button type="button" className="u-btn sm" disabled={!pick}
          onClick={() => api.kbLinkPoolItem(e.version_id, [pick]).then(onDone).catch((x) => setErr(x.message || "提交失败"))}>挂上</button>
        {err && <div role="alert" className="err">{err}</div>}
      </td>
    </tr>
  );
}
