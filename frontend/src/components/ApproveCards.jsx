import { useEffect, useState } from "react";
import { notifyTodos } from "../cockpit/view.js";
import { api } from "../api.js";
import { askConfirm } from "./ConfirmDialog.jsx";
import { blockedReason, can } from "../allowed.js";

// issue 2071（负责人 12-23“按建议”，总成 5.x“业务负责人在 我的任务›审批与认可 批准”）：先行启动、知识取舍两张卡的卡内视图，
// 从项目总览迁到“我的任务”抽屉；only 给项目代号时只列那个项目（抽屉里用），不给列全部。
const pick = (rows, only) => (only ? rows.filter((x) => x.code === only) : rows);

// 四期 A32 / 六期 F2（LD5）：先行启动待确认 / 合同超期未签；A150：确认是担责操作，先弹确认写明商务风险
export function EarlyStarts({ only = "", onChange }) {
  const [rows, setRows] = useState(null);
  const [err, setErr] = useState("");
  const load = () => api.earlyStarts().then((r) => { setRows(r); setErr(""); }).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, []);
  const approve = async (x) => {
    if (!(await askConfirm({ title: `确认 ${x.code} 先行启动？`,
      risk: `合同未签就投入人力是商务风险，由你担责；授权签署前项目不收客户资料。${x.code} · ${x.service} · 第 ${x.days} 天`,
      okText: "确认先行启动" }))) return;
    try { await api.approveEarlyStart(x.code); notifyTodos(); onChange?.(); } catch (e) { setErr(e.message); }
    load();
  };
  if (err && !rows) return <div className="err" role="alert">先行启动清单加载失败：{err}</div>;   // A158：失败不当成“没有先行启动”
  if (!rows) return null;
  const list = pick(rows, only);
  if (!list.some((x) => !x.approved)) return <section className="pnl pad sub" role="status">{only || "这些项目"} 的先行启动已确认，或已签合同。</section>;
  return (
    <section className="pnl pad" aria-label="先行启动">
      <h2 className="h2">先行启动（合同未签）</h2>
      <div className="sub">不签合同就投入人力是商务风险，须由部门负责人确认；授权签署前项目不收客户资料。</div>
      {err && <div className="err" role="alert">{err}</div>}
      <ul className="lst">
        {list.map((x) => (
          <li key={x.code} className="sb">
            <span><span className="mono">{x.code}</span> · {x.service} · 项目经理 {x.manager || "未指定"} · 第 {x.days} 天
              {x.overdue && <span className="u-chip c-r ml6">已满 {x.escalate_days} 天未签合同</span>}</span>
            {x.approved ? <span className="u-chip c-g">已确认</span>
              : can(x, "approve") ? <button className="u-btn sm" onClick={() => approve(x)}>确认先行启动</button>
                : <span className="sub" role="note">{blockedReason(x, "approve")}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

// #1128：知识取舍卡（是否等补齐）由业务负责人决定，项目经理抄送、意见附在卡上；不拦立项
export function KbTradeoffs({ only = "", onChange }) {
  const [rows, setRows] = useState(null);
  const [err, setErr] = useState("");
  const load = () => api.kbTradeoffs().then((r) => { setRows(r); setErr(""); }).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, []);
  const decide = async (x, o) => {
    setErr("");
    try { await api.kbTradeoffDecide(x.code, o.key); notifyTodos(); onChange?.(); } catch (e) { setErr(e.message); }
    load();
  };
  if (err && !rows) return <div className="err" role="alert">知识取舍清单加载失败：{err}</div>;
  if (!rows) return null;
  const list = pick(rows, only);
  if (!list.length) return <section className="pnl pad sub" role="status">{only || "这些项目"} 的知识取舍已决定，或不能写的章已补齐。</section>;
  return (
    <section className="pnl pad" aria-label="知识取舍">
      <h2 className="h2">知识取舍（是否等补齐）</h2>
      <div className="sub">项目有章节知识不能写，由你决定等补齐还是不等（按勉强写）；项目经理抄送，可补充意见。不拦立项。</div>
      {err && <div className="err" role="alert">{err}</div>}
      <ul className="lst">
        {list.map((x) => (
          <li key={x.code} className="col g4">
            <div className="sb">
              <span><span className="mono">{x.code}</span> · {x.service} · 项目经理 {x.manager || "未指定"} · {x.blocked} 章不能写 ·
                {x.expected_by ? ` 预计 ${x.expected_by} 补齐` : " 补齐日期未排"}
                {x.late && <span className="u-chip c-r ml6">晚于需要日期</span>}</span>
              {can(x, "decide") ? (
                <span>{x.options.map((o) => <button key={o.key} type="button" className="u-btn sm ml6" onClick={() => decide(x, o)}>{o.label}</button>)}</span>
              ) : <span className="sub" role="note">{blockedReason(x, "decide")}</span>}
            </div>
            {x.notes.map((n, i) => <div key={i} className="sub">项目经理 {n.by} 补充：{n.text}</div>)}
          </li>
        ))}
      </ul>
    </section>
  );
}
