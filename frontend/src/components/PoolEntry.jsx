// 待挂载池一条：选 Agent 给的候选控制项挂上（缺口与补齐页 ?kind=pool、确认低置信标签卡 /kb/card/low 共用）
// #2163（总成 6.0 第 6 条“低置信标签按批确认”）：池表改用知识中心公用列表组件，勾选后按各条当前所选候选一次挂上
import { useState } from "react";
import { api } from "../api.js";
import { runBatch } from "../listTools.js";
import KbTable, { useKbList } from "./KbTable.jsx";

export default function PoolEntry({ e, onDone, pick = null, value, onPick }) {
  const [own, setOwn] = useState(e.candidates[0] || "");
  const cur = value ?? own;
  const [err, setErr] = useState("");
  return (
    <tr>
      {pick}
      <td>{e.product}</td>
      <td>{e.title}<div className="sub mono">{e.doc_id}</div></td>
      <td>
        <select className="sm" aria-label={`挂到控制项 ${e.doc_id}`} value={cur} onChange={(ev) => (onPick ? onPick(ev.target.value) : setOwn(ev.target.value))}>
          {e.candidates.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      </td>
      <td>
        <button type="button" className="u-btn sm" disabled={!cur}
          onClick={() => api.kbLinkPoolItem(e.version_id, [cur]).then(onDone).catch((x) => setErr(x.message || "提交失败"))}>挂上</button>
        {err && <div role="alert" className="err">{err}</div>}
      </td>
    </tr>
  );
}

// 池表：一行一条；勾选后“按所选候选确认”逐条挂上（一条失败不影响其他），结果“成功 N · 失败 N”
export function PoolTable({ entries, onDone, prefix = "l" }) {
  const [picks, setPicks] = useState({});
  const list = useKbList({ rows: entries, prefix, text: (e) => `${e.product} ${e.title} ${e.doc_id} ${e.candidates.join(" ")}` });
  const choice = (e) => picks[e.version_id] ?? e.candidates[0] ?? "";
  return (
    <KbTable list={list} label="待挂载池" rowKey={(e) => String(e.version_id)} pickable={(e) => !!choice(e)} actions={["确认"]}
      pickLabel={(e) => `选择 ${e.doc_id}`} onDone={onDone} search={{ label: "搜索待挂载", placeholder: "搜索产品、条目、控制项" }}
      batch={({ rows, run, busy }) => (
        <button type="button" className="u-btn sm pri" disabled={busy} title="每条挂到当前所选的候选控制项"
          onClick={() => run("批量确认低置信标签", rows.length, async () => {
            const r = await runBatch(rows, (e) => api.kbLinkPoolItem(e.version_id, [choice(e)]));
            return { ok: r.ok.length, fail: r.fail.map((f) => `${f.item.doc_id}（${f.error}）`) };
          })}>按所选候选确认（{rows.length}）</button>
      )}
      head={<><th>产品</th><th>条目</th><th>挂到控制项</th><th /></>}
      row={(e, pick) => <PoolEntry key={e.version_id} e={e} onDone={onDone} pick={pick} value={choice(e)}
        onPick={(v) => setPicks((p) => ({ ...p, [e.version_id]: v }))} />} />
  );
}
