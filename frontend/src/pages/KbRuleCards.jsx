import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { hasRole, useAuth } from "../auth.jsx";

// 六期 B72、B73（docs/知识中心开发计划v3.3.md 第三节）：知识健康页上的一块小面板，处理我的任务里的四类卡——
// 新增槽位提议（零命中聚类）、槽位删减 / 降级待认可（防刷绿，须写理由）、规则校准（签字交付件背离）、
// 黄金样例认可（六期 B61：签署终版且客户验收后自动提名，已与同章样例比较）。
// 知识管理员只看，知识专家才有按钮；都没有时不显示。只显示编号、计数与状态，不含检索原文和交付件正文。
const slotText = (s) => (s ? `need ${s.need}${s.required ? " · 必需" : ""}` : "已删除");

function ChangeRow({ c, can, onDone }) {
  const [reason, setReason] = useState("");
  return (
    <li className="sb">
      <span><span className="chip c-a">槽位{c.label}</span> <span className="mono">{c.key}</span>
        <span className="sub"> {slotText(c.old)} → {slotText(c.new)}</span></span>
      {can && <span className="row">
        <input aria-label={`认可理由 ${c.key}`} placeholder="认可理由（必填）" value={reason} maxLength={500}
          onChange={(e) => setReason(e.target.value)} />
        <button type="button" className="btn sm" disabled={reason.trim().length < 2}
          onClick={() => onDone(() => api.kbApproveSlotChange(c.ref_id, reason.trim()))}>认可</button>
      </span>}
    </li>
  );
}

export default function KbRuleCards({ summary = false }) {
  const { user } = useAuth();
  const can = hasRole(user, "knowledge_expert");
  const [d, setD] = useState(null);
  const [err, setErr] = useState("");
  const load = useCallback(() => Promise.all([api.kbDiscovery(), api.kbCalibration(), api.kbGolden()])
    .then(([disc, cal, gold]) => setD({ ...disc, cards: cal.cards || [], metrics: cal.metrics || {},
      golden: gold.cards || [] }))
    .catch((e) => setErr(e.message)), []);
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

  if (!d) return err ? <div className="pnl pad err">{err}</div> : null;
  const { proposals = [], changes = [], cards = [], metrics = {}, golden = [] } = d;
  if (!proposals.length && !changes.length && !cards.length && !golden.length) return null;
  if (summary) {
    const n = proposals.length + changes.length + cards.length + golden.length;
    return (
      <div className="pnl pad sb" aria-label="需求与规则校准">
        <span className="sub">需求与规则校准：{n} 张待认可</span>
        <a className="btn sm" href="/my-tasks">去我的任务</a>
      </div>
    );
  }
  const pair = (id, fn, yes = "采纳", no = "不采纳") => can && <span className="row">
    <button type="button" className="btn sm" onClick={() => act(() => fn(id, "accept"))}>{yes}</button>
    <button type="button" className="btn sm" onClick={() => act(() => fn(id, "dismiss"))}>{no}</button>
  </span>;
  return (
    <section className="pnl pad" aria-label="需求与规则校准" style={{ gap: 8 }}>
      <div className="sb"><h2 className="h2">需求与规则校准</h2>
        {metrics.rate != null && <span className="sub">签字校准一致率 {metrics.rate}%（{metrics.consistent}/{metrics.judged}）</span>}</div>
      {err && <div className="err">{err}</div>}
      {proposals.length > 0 && <><div className="cap">新增槽位提议（顾问同类检索反复零命中）</div>
        <ul className="lst">{proposals.map((p) => (
          <li key={p.ref_id} className="sb"><span>{p.title}</span>{pair(p.ref_id, api.kbDecideProposal)}</li>))}</ul></>}
      {changes.length > 0 && <><div className="cap">槽位删减 / 降级待认可（认可前仍按原槽位计）</div>
        <ul className="lst">{changes.map((c) => <ChangeRow key={c.ref_id} c={c} can={can} onDone={act} />)}</ul></>}
      {cards.length > 0 && <><div className="cap">规则校准（签字前改动与可写判断多次不符）</div>
        <ul className="lst">{cards.map((c) => (
          <li key={c.ref_id} className="sb"><span>{c.title}</span>{pair(c.ref_id, api.kbDecideCalibration)}</li>))}</ul></>}
      {golden.length > 0 && <><div className="cap">黄金样例认可（签署终版且客户验收后自动提名，每章保留 1～3 份）</div>
        <ul className="lst">{golden.map((g) => (
          <li key={g.ref_id} className="sb"><span><span className="mono">{g.slot}</span>
            <span className="sub"> 分数 {g.score} · {g.why}</span></span>
            {pair(g.ref_id, api.kbDecideGolden, "认可", "不认可")}</li>))}</ul></>}
    </section>
  );
}
