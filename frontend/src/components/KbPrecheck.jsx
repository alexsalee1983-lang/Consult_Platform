// 六期 #1147：立项 › 预检（总成 5.3：本项目缺口只在这里看；要用到不能写格时出“是否等补齐”取舍卡给业务负责人）。
// 从驾驶舱 hero 搬来（原 A101 预检一行 + #1128 取舍卡），驾驶舱只留一行摘要链到这里。后端 app/project/kb_precheck.py，不新增接口。
// issue 1362 按 54-v4 f-p-kb 对齐：四卡（可写章节/短板/无知识/最早要用）、逐章五列表、生成补齐计划、补一句经验。
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { notifyTodos } from "../cockpit/view.js";
import { can } from "../allowed.js";
import { mmdd, precheckCards, precheckPending, precheckRows, precheckText, tradeoffText } from "../kbWritable.js";
import { LoadFail, Loading } from "./common.jsx";
import { EmptyState } from "./kit.jsx";

// issue 1362：“补一句经验”复用投料箱接口（POST /api/kb/intake，来源项目 = 本项目），走机密级检测、去标识与知识审核后才入库
// 四卡数字一色一义：短板 = 琥珀，无知识 = 猩红（同逐章表状态标签）
const NUM_COLOR = { weak: "var(--amber)", blocked: "var(--crim)" };
const tipFile = (code, text) => new File([text], `经验-${code}.txt`, { type: "text/plain" });

export default function KbPrecheck({ code }) {
  const [pre, setPre] = useState(null);
  const [failed, setFailed] = useState(false);
  const [msg, setMsg] = useState("");
  const [note, setNote] = useState("");
  const [tip, setTip] = useState("");
  const [tipMsg, setTipMsg] = useState("");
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
  const rows = precheckRows(pre);
  const k = precheckCards(pre);
  const pending = precheckPending(pre);
  const sendTip = () => {
    setTipMsg("");
    api.kbUpload(tipFile(code, tip.trim()), { project: code })
      .then((r) => { setTip(""); setTipMsg(`已进入知识中心候选${r?.id ? `（投料编号 ${r.id}）` : ""}，去标识与审核后入库`); })
      // 机密级检测拦截时后端给对象（summary），只显示摘要，不回显原文
      .catch((e) => setTipMsg(typeof e.message === "string" ? e.message : e.message?.summary || "提交经验失败"));
  };
  return (
    <>
      <section className="pnl pad mb12" aria-label="预检结论">
        <div className="sb">
          <div>
            <div className="sub">按 产品 × 行业 × 地域（本项目 {pre.product} × {pre.industry} × {pre.jurisdiction}）逐章看知识能不能写；短板按交付件起草日排补齐期限
              {pre.writable_rate != null && <> · 可写率 <span className="mono">{pre.writable_rate}%</span></>}
              {/* K3（#1228，口径 K048）：立项当日的知识快照号，事后按它查当时的可写状态 */}
              <span aria-label="立项快照"> · 立项快照 <span className="mono">{pre.snapshot?.label || "无（立项当日还没有每日快照）"}</span></span></div>
          </div>
          <button type="button" className="u-btn pri" disabled={!pending}
            title={pending ? "把本项目的知识缺口按需要日期推入知识健康导入计划（项目经理）" : "缺口已全部推入导入计划"}
            onClick={() => run(() => api.kbPrecheckFill(code).then(setPre), "生成补齐计划失败")}>生成补齐计划</button>
        </div>
        <div className="kpis mt8" aria-label="预检四卡">
          <div className="pnl pad"><span className="cap">可写章节</span><span className="kpi-v">{k.writable}</span><div className="sub">共 {k.total} 章</div></div>
          <div className="pnl pad"><span className="cap">短板</span><span className="kpi-v" style={{ color: NUM_COLOR.weak }}>{k.weak}</span><div className="sub">起草前需补齐</div></div>
          <div className="pnl pad"><span className="cap">无知识</span><span className="kpi-v" style={{ color: NUM_COLOR.blocked }}>{k.blocked}</span><div className="sub">只能出骨架</div></div>
          <div className="pnl pad" title={k.earliestOf ? `${k.earliestOf} 起草要用` : pre.need_by_note}><span className="cap">最早要用</span>
            <span className="kpi-v">{mmdd(k.earliest)}</span><div className="sub">{k.earliestOf ? `${k.earliestOf.split(" · ")[0]}起草日` : "按立项日期估算"}</div></div>
        </div>
        {precheckText(pre) && <div className="sub mt8" title={pre.need_by_note}>{precheckText(pre)}</div>}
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
                <button key={o.key} type="button" className="u-btn sm" title={o.hint}
                  onClick={() => run(() => api.kbTradeoffDecide(code, o.key).then(() => { notifyTodos(); return load(); }), "决定失败")}>{o.label}</button>
              )) : <span className="sub">由业务负责人决定，已抄送项目经理</span>}
            </div>
          )}
          {(d?.notes || []).map((n, i) => <div key={i} className="sub">项目经理 {n.by} 补充：{n.text}</div>)}
          {d?.state === "pending" && can(d, "note") && (
            <div className="row mt8">
              <input className="inp" aria-label="补充意见" maxLength={200} value={note} placeholder="补充一句意见给业务负责人（勿写客户原文）"
                onChange={(e) => setNote(e.target.value)} />
              <button type="button" className="u-btn sm" disabled={!note.trim()}
                onClick={() => run(() => api.kbTradeoffNote(code, note.trim()).then(() => { setNote(""); return load(); }), "补充意见失败")}>补充意见</button>
            </div>
          )}
        </section>
      )}

      <section className="pnl pad" aria-label="逐章可写">
        <h2 className="h2">逐章可写 <span className="mono">{rows.length}</span></h2>
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>交付件 · 章节</th><th>状态</th><th>缺什么</th><th>哪天要用</th><th>补齐方式</th></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.key}>
                <td>{r.name}</td>
                <td><span className={`u-chip ${r.cls}`}>{r.label}</span></td>
                <td className={r.missing === "—" ? "sub" : ""}>{r.missing}</td>
                <td className="mono" title={r.needBy}>{mmdd(r.needBy)}</td>
                <td className="sub">{r.way}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
        <div className="cap mt8">补一句经验（可选，进入知识中心候选）</div>
        <textarea className="inp" aria-label="补一句经验" rows={2} maxLength={500} value={tip}
          placeholder="例：银行客户的跨境传输一般只涉及境外母行报送，可按报送场景写（勿写客户原文、口令、IP）"
          onChange={(e) => setTip(e.target.value)} />
        <div className="row mt8">
          <button type="button" className="u-btn sm" disabled={!tip.trim()} onClick={sendTip}>提交到知识中心候选</button>
          <Link to={pre.intake_link} title="有资料文件，去投料箱（勿写客户原文）">去投料箱</Link>
          {tipMsg && <span className="sub" role="status">{tipMsg}</span>}
        </div>
      </section>
    </>
  );
}
