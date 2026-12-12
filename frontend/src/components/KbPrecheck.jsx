// 六期 #1147：立项 › 预检（总成 5.3：本项目缺口只在这里看；要用到不能写格时出“是否等补齐”取舍卡给业务负责人）。
// 从驾驶舱 hero 搬来（原 A101 预检一行 + #1128 取舍卡），驾驶舱只留一行摘要链到这里。后端 app/project/kb_precheck.py，不新增接口。
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { notifyTodos } from "../cockpit/view.js";
import { can } from "../allowed.js";
import { precheckPending, precheckText, tradeoffText } from "../kbWritable.js";
import { LoadFail, Loading } from "./common.jsx";
import { EmptyState } from "./kit.jsx";

const CH_CLS = { writable: "c-g", weak: "c-a", blocked: "c-r" };
const GAP_CLS = { pending: "c-a", open: "c-c", closed: "c-g" };

export default function KbPrecheck({ code }) {
  const [pre, setPre] = useState(null);
  const [failed, setFailed] = useState(false);
  const [msg, setMsg] = useState("");
  const [note, setNote] = useState("");
  const load = useCallback(() => {
    setFailed(false);
    return api.kbPrecheck(code).then(setPre).catch(() => setFailed(true));
  }, [code]);
  useEffect(() => { load(); }, [load]);
  const run = (fn, fail) => { setMsg(""); fn().catch((e) => setMsg(e.message || fail)); };

  if (failed) return <LoadFail what="知识预检" onRetry={load} />;
  if (!pre) return <Loading what="知识预检" />;
  if (!pre.defined) {
    return <EmptyState title="本产品还没有定义章节知识需求">预检按 产品 × 行业 × 地区 逐章检查；需求未定义时不计缺口，不拦立项。</EmptyState>;
  }
  const d = pre.decision;
  const counts = pre.counts || {};
  return (
    <>
      <section className="pnl pad mb12" aria-label="预检结论">
        <div className="sb">
          <h2 className="h2">预检结论</h2>
          <span className="sub">{pre.product} × {pre.industry} × {pre.jurisdiction}
            {/* K3（#1228，口径 K048）：立项当日的知识快照号，事后按它查当时的可写状态 */}
            <span aria-label="立项快照"> · 立项快照 <span className="mono">{pre.snapshot?.label || "无（立项当日还没有每日快照）"}</span></span></span>
        </div>
        <div className="kpis">
          <div className="pnl pad"><span className="cap">可写率</span><span className="kpi-v">{pre.writable_rate == null ? "—" : `${pre.writable_rate}%`}</span></div>
          <div className="pnl pad"><span className="cap">可写 / 勉强 / 不能写</span><span className="kpi-v">{counts.writable || 0} / {counts.weak || 0} / {counts.blocked || 0}</span></div>
          <div className="pnl pad"><span className="cap">缺口</span><span className="kpi-v">{pre.gaps.length}</span></div>
          <div className="pnl pad" title={pre.need_by_note}><span className="cap">需在此前补齐</span><span className="kpi-v">{pre.need_by}</span></div>
        </div>
        {precheckText(pre) && <div className="sub mt8" title={pre.need_by_note}>{precheckText(pre)}</div>}
        <div className="row mt8">
          {precheckPending(pre) && (
            <button type="button" className="btnp" title="把本项目的知识缺口按需要日期推入知识健康导入计划（项目经理）"
              onClick={() => run(() => api.kbPrecheckFill(code).then(setPre), "生成补齐失败")}>生成补齐</button>
          )}
          <Link to={pre.intake_link} title="有一句经验或资料，去投料箱（勿写客户原文）">去投料箱</Link>
        </div>
        {msg && <div className="err" role="alert">{msg}</div>}
      </section>

      {pre.tradeoff && (
        <section className="pnl pad mb12" role="group" aria-label="知识取舍" title={pre.tradeoff.note}>
          <h2 className="h2">是否等补齐 <span className="sub">发给{pre.tradeoff.to} · 抄送{pre.tradeoff.cc} · {pre.tradeoff.note}</span></h2>
          <div style={{ color: pre.tradeoff.late ? "var(--crim)" : "var(--amber)" }}>{tradeoffText(pre)}</div>
          <div className="sub">{pre.tradeoff.question}</div>
          {d?.state === "decided" && <div className="mt8">业务负责人 {d.by} 已决定「{d.choice_name}」</div>}
          {d?.state === "pending" && (
            <div className="row mt8">
              {can(d, "decide") ? pre.tradeoff.options.map((o) => (
                <button key={o.key} type="button" className="btn sm" title={o.hint}
                  onClick={() => run(() => api.kbTradeoffDecide(code, o.key).then(() => { notifyTodos(); return load(); }), "决定失败")}>{o.label}</button>
              )) : <span className="sub">由业务负责人决定，已抄送项目经理</span>}
            </div>
          )}
          {(d?.notes || []).map((n, i) => <div key={i} className="sub">项目经理 {n.by} 补充：{n.text}</div>)}
          {d?.state === "pending" && can(d, "note") && (
            <div className="row mt8">
              <input className="inp" aria-label="补充意见" maxLength={200} value={note} placeholder="补充一句意见给业务负责人（勿写客户原文）"
                onChange={(e) => setNote(e.target.value)} />
              <button type="button" className="btn sm" disabled={!note.trim()}
                onClick={() => run(() => api.kbTradeoffNote(code, note.trim()).then(() => { setNote(""); return load(); }), "补充意见失败")}>补充意见</button>
            </div>
          )}
        </section>
      )}

      <div className="grid-main">
        <section className="pnl pad" aria-label="逐章可写">
          <h2 className="h2">逐章可写 <span className="mono">{pre.chapters.length}</span></h2>
          <div className="tbl-wrap">
            <table className="tbl">
            <thead><tr><th>章节</th><th>知识</th></tr></thead>
            <tbody>{pre.chapters.map((c) => (
              <tr key={c.chapter}><td>{c.chapter.replace(`${pre.product}.`, "")}</td><td><span className={`chip ${CH_CLS[c.status] || "c-n"}`}>{c.label}</span></td></tr>
            ))}</tbody>
          </table></div>
        </section>
        <section className="pnl pad" aria-label="本项目缺口">
          <h2 className="h2">本项目缺口 <span className="mono">{pre.gaps.length}</span></h2>
          {pre.gaps.length === 0 ? <div className="sub">没有缺口。</div> : (
            <ul className="lst">{pre.gaps.map((g) => (
              <li key={g.key}>
                <div className="sb"><b>{g.layer}</b><span className={`chip ${GAP_CLS[g.state] || "c-n"}`}>{g.state_label}</span></div>
                <div className="sub">
                  影响：{(g.chapters || []).join("、") || "—"}{g.route_label ? ` · ${g.route_label}` : ""}{g.need_by ? ` · 需在 ${g.need_by} 前` : ""}
                </div>
              </li>
            ))}</ul>
          )}
        </section>
      </div>
    </>
  );
}
