import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { notifyTodos } from "../cockpit/view.js";
import { api, DELETION_COUNTS, DELETION_KIND, DELETION_STATUS, FLOWBACK, TIER } from "../api.js";
import { Loading } from "../components/common.jsx";
import ClientFileBench from "../components/ClientFileBench.jsx";
import DeletionHero from "../components/DeletionHero.jsx";
import { PageHeader } from "../components/kit.jsx";
import { blockedReason, can } from "../allowed.js";
import { fmtDate } from "../components/kb.jsx";

const FILTERS = [["open", "待处理"], ["done", "已删除"], ["cancelled", "已撤销"], ["all", "全部"]];

function Counts({ counts }) {
  const rows = Object.entries(DELETION_COUNTS).filter(([k]) => counts?.[k]);
  if (!rows.length) return <div className="sub">没有要删除的内容。</div>;
  return (
    <div className="row wrap g6">
      {rows.map(([k, name]) => <span key={k} className="u-chip c-n">{name} {counts[k]}</span>)}
    </div>
  );
}

// 可交给客户的删除记录：只有编号、日期、计数和回流情况，不含客户内容
function Record({ rec }) {
  return (
    <div className="col g4 sub">
      <span>删除记录 #{rec.deletion_id} · 项目 <span className="mono">{rec.project_code}</span> · {rec.kind_name}</span>
      {rec.certificate_no && <span>删除确认书 <span className="mono">{rec.certificate_no}</span> · {rec.certificate_status}</span>}
      {rec.request_ref && <span>客户书面要求 {rec.request_ref} · 收到日 {rec.received_on}</span>}
      {rec.accepted_on && <span>验收日 {rec.accepted_on} · 保留 {rec.retention_months} 个月 · 到期日 {rec.deletion_due_on}</span>}
      <span>应完成 {rec.due_by} · 完成 {fmtDate(rec.completed_at)} · {rec.on_time ? "按期完成" : "逾期完成"}</span>
      <span>确认人 {rec.confirmed_by} · 经验回流：{rec.flowback_name}
        {rec.flowback_refs?.length ? `（投料编号 ${rec.flowback_refs.join("、")}）` : ""}</span>
      <Counts counts={rec.counts} />
      <span>已删除：{rec.scope.join("；")}</span>
      <span>保留：{rec.kept.join("；")}</span>
      {rec.backups_purged_by && <span>备份中的副本随备份轮换清除，最迟 {rec.backups_purged_by}</span>}
    </div>
  );
}

// 六期 2009（60-v10）：范围计数后一句结论；法定须保留底稿按份数单列，不随删除
function ScopeNote({ counts }) {
  const held = counts?.statutory_held || 0;
  return (
    <div className="sub" aria-label="范围计数结论"><b>结论：</b>
      {held ? `以上全部在删除范围内；法定须保留底稿 ${held} 份按清单单列，不随删除。` : "以上全部在删除范围内；没有标注法定须保留的底稿。"}
    </div>
  );
}

// 六期 A166：发起与终确认都要输入项目代号并勾确认声明
export function DeclareInputs({ code, value, setValue, declared, setDeclared, text }) {
  return (
    <>
      <label className="sub">请输入项目代号 <span className="mono">{code}</span> 以确认
        <input className="inp" aria-label="项目代号" value={value} onChange={(e) => setValue(e.target.value)} />
      </label>
      <label className="sub">
        <input type="checkbox" aria-label="确认声明" checked={declared} onChange={(e) => setDeclared(e.target.checked)} /> {text}
      </label>
    </>
  );
}

function Detail({ id, onChange, readOnly, back }) {
  const [d, setD] = useState(null);
  const [flowback, setFlowback] = useState("");
  const [refs, setRefs] = useState("");
  const [reason, setReason] = useState("");
  const [typed, setTyped] = useState("");
  const [declared, setDeclared] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(() => api.deletion(id).then((x) => {
    setD(x);
    const pre = x.flowback_suggested || [];
    setFlowback(!x.flowback_allowed ? "client_refused" : pre.length ? "done" : "");
    setRefs(pre.join(", "));
  }).catch((e) => setError(e.message)), [id]);
  useEffect(() => { load(); }, [load]);
  const reasonRef = useRef(null);
  useEffect(() => { if (back && d) reasonRef.current?.focus?.(); }, [back, d]);   // issue 2032：英雄区“退回”聚焦撤销理由
  const certLedger = useCallback(() => api.deletionCertificateExports(id), [id]);

  async function act(fn) {
    setBusy(true);
    setError("");
    try {
      await fn();
      await load();
      onChange();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  const refList = refs.split(/[\s,，、]+/).filter(Boolean).map(Number);
  const refsOk = flowback !== "done" || (refList.length > 0 && refList.every((n) => Number.isInteger(n) && n > 0));

  if (!d) return error ? <div className="err" role="alert">{error}</div> : null;
  return (
    <div className="col g8 mt8">
      {d.status === "pending" && readOnly && (
        <>
          <div className="sub">待业务负责人终确认。将删除：</div>
          <Counts counts={d.pending_counts} />
          <ScopeNote counts={d.pending_counts} />
        </>
      )}
      {d.status === "pending" && !readOnly && (
        <>
          <div className="sub">确认后平台删除以下内容（不可恢复）。已签署的交付件也会删除，客户需要的版本请提前导出。</div>
          <Counts counts={d.pending_counts} />
          <ScopeNote counts={d.pending_counts} />
          <label className="sub">经验回流情况（必选，不影响删除）
            <select className="inp" value={flowback} disabled={!d.flowback_allowed} onChange={(e) => setFlowback(e.target.value)}>
              <option value="">请选择</option>
              {Object.entries(FLOWBACK).map(([k, v]) => (
                <option key={k} value={k} disabled={!d.flowback_allowed && k !== "client_refused"}>{v}</option>))}
            </select>
          </label>
          {!d.flowback_allowed && <div className="sub">项目经理已标记客户不同意回流，只能选“客户不同意回流”。</div>}
          {d.flowback_suggested?.length > 0 && (
            <div className="sub">已按来源项目预填去标识通过的投料编号，请核对后确认。</div>)}
          {flowback === "done" && (
            <label className="sub">投料编号（投料箱里的编号，多个用逗号分隔）
              <input className="inp" value={refs} onChange={(e) => setRefs(e.target.value)} placeholder="如 12, 15" />
            </label>
          )}
          <DeclareInputs code={d.project_code} value={typed} setValue={setTyped} declared={declared} setDeclared={setDeclared}
            text="本人已核对删除清单，确认按告知书承诺删除并对此负责" />
          <div className="row">
            <button className="u-btn pri" disabled={busy || !flowback || !refsOk || !declared || typed.trim() !== d.project_code || !can(d, "confirm")}
              title={blockedReason(d, "confirm")}
              onClick={() => act(() => api.confirmDeletion(d.id, flowback, flowback === "done" ? refList : [], typed.trim(), declared))}>
              终确认删除
            </button>
          </div>
          {!can(d, "confirm") && <div className="sub" role="note">{blockedReason(d, "confirm")}</div>}
          {d.kind !== "expiry" && (
            <div className="row">
              <input ref={reasonRef} aria-label="撤销理由" className="inp f1" maxLength={200} value={reason}
                placeholder="撤销理由（如客户书面撤回），不写客户名称" onChange={(e) => setReason(e.target.value)} />
              <button className="u-btn" disabled={busy || reason.trim().length < 4}
                onClick={() => act(() => api.cancelDeletion(d.id, reason.trim()))}>撤销申请</button>
            </div>
          )}
        </>
      )}
      {d.status === "confirmed" && <div className="sub">已终确认（{d.confirmed_by}），删除正在后台执行；删除确认书 <span className="mono">{d.certificate_no}</span> 待客户签收。</div>}
      {d.certificate_no && (
        <div className="pnl pad">
          <ClientFileBench code={d.project_code} kind="deletion" title={`删除确认书 ${d.certificate_no}`} fileRef={String(d.id)}
            importable={false} loadLedger={certLedger} onExport={readOnly ? undefined : () => api.deletionCertificate(d.id)} />
          <div className="sub mt6">交客户签收；平台不发邮件，请经公司渠道发送。</div>
        </div>
      )}
      {d.status === "cancelled" && <div className="sub">已撤销（{d.cancelled_by}）：{d.cancel_reason || "保留期已更正"}</div>}
      {d.record && <Record rec={d.record} />}
      {error && <div className="err" role="alert">{error}</div>}
    </div>
  );
}

// 六期 A151：导出删除记录 Word（只含编号、日期、计数、确认人、备份清除日期），按项目导出，交给该项目的客户
// #1029 合并后按钮可见性改走 allowed_actions；现在按页面本身的负责人角色显示
// #1150 D18：项目经理在项目“验收与保留期”里也用它导出本项目的删除记录
export function ExportButton({ code }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  async function run() {
    setBusy(true);
    setMsg("");
    try {
      const r = await api.exportDeletions(code);
      setMsg(`已导出 ${r.name}`);
    } catch (e) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <button className="u-btn sm" disabled={busy} onClick={run}>{busy ? "导出中…" : "导出删除记录"}</button>
      {msg && <span className="sub" role="status">{msg}</span>}
    </>
  );
}

// 业务负责人：项目资料删除确认队列（M4 ②）；六期 A166 安全审计员只读（readOnly）
export default function Deletions({ embedded = false, readOnly = false }) {
  const [filter, setFilter] = useState("open");
  const [rows, setRows] = useState(null);
  const [params] = useSearchParams();
  const want = Number(params.get("id")) || null;  // 六期 F2（LD9）：任务卡带 ?id= 直接展开该申请
  const [openId, setOpenId] = useState(want);
  const [back, setBack] = useState(false);
  const openFrom = (id, b) => {                   // issue 2032：英雄区按钮展开该申请并滚到它
    setOpenId(id);
    setBack(b);
    setTimeout(() => document.querySelector(`[aria-label="删除申请 ${id}"]`)?.scrollIntoView?.({ block: "start" }), 0);
  };
  const [error, setError] = useState("");

  const load = useCallback(() => api.deletions(filter).then(setRows).catch((e) => setError(e.message)), [filter]);
  useEffect(() => { setRows(null); setError(""); load(); }, [load]);   // 切换筛选时显示加载态

  const filterBtns = FILTERS.map(([k, v]) => (
    <button key={k} className={`u-btn sm${k === filter ? " on" : ""}`} onClick={() => setFilter(k)}>{v}</button>));
  return (
    <div className="col g12">
      {embedded ? (
        <div className="row">{filterBtns}</div>
      ) : (
        <PageHeader cap={readOnly ? "系统 · 只读" : "业务负责人"} title="资料删除">{filterBtns}</PageHeader>
      )}
      <div className="sub">兑现告知书承诺：项目经理在收尾“处置”节点发起（输项目代号）→ 业务负责人在这里终确认（再输代号 + 确认声明）→ 生成删除确认书交客户签收{readOnly ? "；审计员只读" : ""}。保留期到期由平台自动发起，客户书面要求提前删除 10 个工作日内完成；发起人不能自己确认。审计只记份数与哈希，不记原文。</div>
      {error && <div className="err" role="alert">{error}</div>}
      {!rows && !error && <Loading inline />}
      {want && rows && filter === "open" && !rows.some((d) => d.id === want) && (
        <section className="pnl pad sub" role="status">删除申请 #{want} 已处理，不在待处理里。</section>)}
      {rows?.length > 0 && <DeletionHero rows={rows} readOnly={readOnly} onOpen={openFrom} />}
      {rows && !rows.length && <section className="pnl pad sub">没有删除申请。</section>}
      {rows?.map((d) => {
        const st = DELETION_STATUS[d.status] || DELETION_STATUS.pending;
        const tier = TIER[d.tier] || TIER.standard;
        return (
          <section key={d.id} className="pnl pad" aria-label={`删除申请 ${d.id}`}>
            <div className="sb">
              <div className="row wrap">
                <span className="mono">{d.project_code}</span>
                <span className={`u-chip ${st.cls}`}>{st.label}</span>
                <span className={`u-chip ${tier.cls}`}>{tier.label}</span>
                <span className="sub">{DELETION_KIND[d.kind]} · 发起 {d.requested_by === "platform" ? "平台" : d.requested_by}
                  · 应完成 {d.due_by}</span>
                {d.certificate_no && <span className="u-chip c-g">确认书 {d.certificate_no}</span>}
                {d.overdue && <span className="u-chip c-r">已逾期</span>}
                {!d.flowback_allowed && <span className="u-chip c-n">客户不同意回流</span>}
              </div>
              <div className="row">
                {d.status === "done" && !readOnly && <ExportButton code={d.project_code} />}
                <button className="u-btn sm" onClick={() => { setBack(false); setOpenId(openId === d.id ? null : d.id); }}>
                  {openId === d.id ? "收起" : "查看"}
                </button>
              </div>
            </div>
            {openId === d.id && <Detail id={d.id} onChange={() => { load(); notifyTodos(); }} readOnly={readOnly} back={back} />}
          </section>
        );
      })}
    </div>
  );
}
