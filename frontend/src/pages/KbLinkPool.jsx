import { useCallback, useEffect, useState } from "react";
import Drawer from "../components/Drawer.jsx";
import { api } from "../api.js";
import { hasRole, useAuth } from "../auth.jsx";

// #911（六期 B64 续，docs/知识中心整体架构.md v3.2 3.4、3.5）：我的任务里“待挂载池”“本体变更待认可”两类卡
// 链接到 /kb/health?pool=1，在健康页上以抽屉打开，就地处理，做完回我的任务。
// 待挂载池：知识管理员、知识专家逐条从 Agent 给的候选里勾选挂哪个控制项（按人工写的算）；
// 本体变更卡：只有知识专家能认可（写检查点目标）或不采纳。只显示编号、标题、候选，不含条目正文。
// 资质边界：检查点是差距分析的评估维度，不是测评或认证判定项。

function EntryRow({ e, onDone }) {
  const [sel, setSel] = useState(e.candidates.slice(0, 1));
  const flip = (c) => setSel((s) => (s.includes(c) ? s.filter((x) => x !== c) : [...s, c]));
  return (
    <li className="sb">
      <span><span className="mono">{e.doc_id}</span> {e.title}</span>
      <span className="row">
        {e.candidates.map((c) => (
          <label key={c} className="chip">
            <input type="checkbox" aria-label={`${e.doc_id} 挂 ${c}`} checked={sel.includes(c)} onChange={() => flip(c)} /> {c}
          </label>
        ))}
        <button type="button" className="btn sm" disabled={!sel.length}
          onClick={() => onDone(() => api.kbLinkPoolItem(e.version_id, sel))}>挂上</button>
      </span>
    </li>
  );
}

function CardRow({ c, can, onDone }) {
  const [goal, setGoal] = useState("");
  return (
    <li style={{ display: "grid", gap: 6 }}>
      <div className="sb"><span>{c.title}</span><span className="sub">{c.product}{c.control_name ? ` · ${c.control_name}` : ""}</span></div>
      <div className="sub">{c.reason}</div>
      <div className="sub">候选映射：{c.mapping.map((m) => `${m.id}（${m.count}）`).join("、")}</div>
      <div className="sub">例子：{c.examples.map((x, i) => `${x}${c.titles?.[i] ? ` ${c.titles[i]}` : ""}`).join("；")}</div>
      {can && <span className="row">
        <input aria-label={`检查点目标 ${c.control}`} placeholder="检查点目标（认可时必填，至少 4 个字）" value={goal}
          maxLength={500} onChange={(ev) => setGoal(ev.target.value)} />
        <button type="button" className="btn sm" disabled={goal.trim().length < 4}
          onClick={() => onDone(() => api.kbDecideOntologyChange(c.ref_id, "accept", goal.trim()))}>认可</button>
        <button type="button" className="btn sm"
          onClick={() => onDone(() => api.kbDecideOntologyChange(c.ref_id, "dismiss"))}>不采纳</button>
      </span>}
    </li>
  );
}

export default function KbLinkPool({ onClose }) {
  const { user } = useAuth();
  const can = hasRole(user, "knowledge_expert");
  const [d, setD] = useState(null);
  const [err, setErr] = useState("");
  const load = useCallback(() => api.kbLinkPool().then(setD).catch((e) => setErr(e.message)), []);
  useEffect(() => { load(); }, [load]);

  async function act(fn) {
    setErr("");
    try {
      await fn();
      await load();
    } catch (e) {
      setErr(e.message);
    }
  }

  const { pool = {}, cards = [], entries = [] } = d || {};
  const by = Object.entries(pool.by_product || {}).map(([p, n]) => `${p} ${n}`).join("、");
  return (
    <Drawer title="待挂载池与本体变更" onClose={onClose} more={{ to: "/my-tasks", label: "回到我的任务" }}>
      {err && <div className="err">{err}</div>}
      {!d && !err && <div className="sub">加载中…</div>}
      {d && <>
        <div className="cap">待挂载池（规则挂不上、Agent 只给了中低置信候选）</div>
        <div className="sub">共 {pool.count || 0} 条{by ? `：${by}` : ""}{entries.length < (pool.count || 0) ? `，先列最早的 ${entries.length} 条` : ""}</div>
        {entries.length > 0
          ? <ul className="lst" aria-label="待挂载条目">{entries.map((e) => <EntryRow key={e.version_id} e={e} onDone={act} />)}</ul>
          : <div className="sub">池里没有待确认的条目</div>}
        <div className="cap">本体变更待认可（同类 ≥ 3 条挂不上，提议在控制项下新增检查点）</div>
        {cards.length > 0
          ? <ul className="lst" aria-label="本体变更卡">{cards.map((c) => <CardRow key={c.ref_id} c={c} can={can} onDone={act} />)}</ul>
          : <div className="sub">没有待认可的本体变更</div>}
        {!can && cards.length > 0 && <div className="sub">本体变更由知识专家认可</div>}
      </>}
    </Drawer>
  );
}
