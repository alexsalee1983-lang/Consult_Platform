import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { LoadFail, Loading } from "./common.jsx";

// 六期 #1149 D15（54-v4 交付管理 › 异常处理）：上方三个发起按钮——发起暂停 / 中止（下方处置区）、
// 登记客户换人（交付设置 › 团队与转交的客户关键人）、记录结论异议（本组件表单）。
// 结论异议：成员登记，项目经理升级级别或结案；仍不一致时报告保留差距项并加“客户意见”栏。
const LEVELS = [[1, "第 1 级 · 顾问与对接人"], [2, "第 2 级 · 专家复核"], [3, "第 3 级 · 交付总监"]];
const EMPTY = { conclusion: "", client_view: "", level: 1 };

export function ExcActions({ code, onDispute }) {
  return (
    <div className="row g6 mt8" role="group" aria-label="发起">
      <a className="btn sm" href="#closeout">发起暂停 / 中止</a>
      <Link className="btn sm" to={`/project/${encodeURIComponent(code)}/settings?tab=team`}>登记客户换人</Link>
      <button className="btn sm" onClick={onDispute}>记录结论异议</button>
    </div>
  );
}

export default function Disputes({ code, open, onClose }) {
  const [d, setD] = useState(null);
  const [failed, setFailed] = useState(false);
  const [form, setForm] = useState(EMPTY);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => { setFailed(false); api.disputes(code).then(setD, () => setFailed(true)); }, [code]);
  useEffect(load, [load]);

  async function run(fn, ok) {
    setBusy(true); setMsg("");
    try { await fn(); setMsg(ok); load(); return true; } catch (e) { setMsg(e.message); return false; } finally { setBusy(false); }
  }
  async function submit() {
    if (await run(() => api.addDispute(code, form), "已登记，进第 " + form.level + " 级处理")) { setForm(EMPTY); onClose(); }
  }

  if (failed) return <LoadFail what="结论异议" onRetry={load} />;
  if (!d) return <Loading />;
  return (
    <section className="pnl pad mt8" aria-label="结论异议">
      <div className="sb"><span className="row"><b>结论异议</b><span className="chip c-n">处理中 {d.open}</span></span>
        <span className="sub">仍不一致时报告保留该差距项，加“客户意见”栏列出双方说法</span></div>
      {open && (
        <div className="col g6 mt8" role="form" aria-label="记录结论异议">
          <label className="sub">涉及结论
            <input value={form.conclusion} maxLength={200} placeholder="如：差距项 G-07 分类分级未覆盖非结构化数据"
              onChange={(e) => setForm({ ...form, conclusion: e.target.value })} /></label>
          <label className="sub">客户说法（不写口令、IP 规划、个人信息样本）
            <textarea rows={3} maxLength={1000} value={form.client_view} onChange={(e) => setForm({ ...form, client_view: e.target.value })} /></label>
          <div className="row g6" role="radiogroup" aria-label="处理级别">
            {LEVELS.map(([v, n]) => (
              <label key={v} className="sub">
                <input type="radio" name="dispute-level" checked={form.level === v} onChange={() => setForm({ ...form, level: v })} /> {n}
              </label>))}
          </div>
          <div className="sub">客户补充的证据走资料上传；用语只用差距分析、符合性初判、整改建议。</div>
          <div className="row g6 mt8">
            <button className="btnp sm" disabled={busy || !form.conclusion.trim()} onClick={submit}>登记</button>
            <button className="btn sm" onClick={onClose}>取消</button>
          </div>
        </div>
      )}
      {d.disputes.length ? (
        <div className="tbl-wrap">
          <table className="tbl">
          <thead><tr><th>涉及结论</th><th>客户说法</th><th>处理级别</th><th>状态</th>{d.manager && <th>处置</th>}</tr></thead>
          <tbody>{d.disputes.map((x) => (
            <tr key={x.id}>
              <td>{x.conclusion}</td><td>{x.client_view || "—"}</td><td>{x.level_name}</td>
              <td>{x.status === "open" ? <span className="chip c-a">处理中</span> : <span className="chip c-n">{x.outcome_name}</span>}</td>
              {d.manager && <td>{x.status === "open" && (
                <span className="row g6">
                  {x.level < 3 && <button className="btn sm" disabled={busy} onClick={() => run(() => api.updateDispute(code, x.id, { level: x.level + 1 }), "已升级")}>升级</button>}
                  <button className="btn sm" disabled={busy} onClick={() => run(() => api.updateDispute(code, x.id, { outcome: "kept" }), "已结案：保留差距项并列客户意见")}>保留并列客户意见</button>
                  <button className="btn sm" disabled={busy} onClick={() => run(() => api.updateDispute(code, x.id, { outcome: "revised" }), "已结案：已修订")}>已修订</button>
                </span>)}</td>}
            </tr>))}</tbody>
        </table></div>
      ) : <div className="sub">暂无结论异议。</div>}
      {msg && <div className="sub" role="status">{msg}</div>}
    </section>
  );
}
