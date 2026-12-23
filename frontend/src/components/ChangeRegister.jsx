// issue 1229（54-v4 M6.change / 交付管理 › 变更）：变更登记册只留一份表——编号、内容、类型、来源、对照基线、影响（Agent 评估）、状态；
// issue 1333：按底稿 f-change 加“对照基线”列（对照合同要点卡的一句结论，后端 baseline_check），判定并入状态列。
// 待判定的点“去判定”在抽屉里三选一（范围内澄清 / 范围内调整 / 正式变更）；正式变更出变更单给客户签，签回后基线升版。
// 页头一张图：合同工期对照“合同 + 已生效变更”的累计工期（天），待定的虚线外推，图旁一句结论（设计总成 v2 第 221 行“去文字墙”）。
// 六期去人日：影响只记工期（天）与交付件增减；每条可点“对照合同基线”看起止日、交付件清单的合同值 / 当前 / 变更后。
// issue 1688（v10 第 3336、3338 行）：未关的变更可“补影响说明”（事后补工期、交付件增减）；待签认的“登记签回”记签回日期与
// 签署人（客户角色，不写姓名），签回后状态列显示“日期 签回 · 角色”。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { blockedReason, can } from "../allowed.js";
import { notifyTodos } from "../cockpit/view.js";
import { delivName } from "../delivNames.js";
import { bjToday } from "../localDate.js";
import { LoadFail, Loading } from "./common.jsx";
import { EmptyState } from "./kit.jsx";
import ChangeDialog, { list } from "./ChangeForm.jsx";
import ClientFileBench from "./ClientFileBench.jsx";
import Drawer from "./Drawer.jsx";
import { askConfirm } from "./ConfirmDialog.jsx";
import { Link } from "react-router";

const VERDICTS = [["clarify", "范围内澄清", "只记录，不动计划"], ["adjust", "范围内调整", "不动费用工期，项目经理定"],
  ["formal", "正式变更", "客户书面确认 + 商务；签回后基线升版"]];
const VERDICT_TONE = { clarify: "c-n", adjust: "c-c", formal: "c-a" };
const JUDGE = ["clarify", "adjust", "formal"];
const OPEN = ["draft", "agreement"];
const fmt = (n) => `${n > 0 ? "+" : ""}${n}`;

// issue 2033（60-v10 交付管理 › 变更）：工期影响、交付件影响分列；来源按会名 / 批注 / 全景链到出处页
export const durText = (o) => { const n = o.impact?.duration_days; return n == null ? "待评估" : n ? `${fmt(n)} 天` : "+0"; };
export function delivDelta(o) {
  const dl = o.impact?.deliverables || {};
  const n = (dl.add?.length || 0) - (dl.remove?.length || 0);
  return dl.add || dl.remove ? `${fmt(n)}${dl.add?.length ? `（${dl.add.join("、")}）` : ""}` : "+0";
}
const SRC = [[/^启动会/, "n1-meet"], [/^中期/, "n3-meet"], [/^方案/, "n4-meet"], [/^结项/, "n5-meet"], [/批注/, "n3-report?tab=wb"], [/全景/, "p0-facts"]];
export function srcTo(code, text) {
  const hit = SRC.find(([re]) => re.test(text || ""));
  return hit ? `/project/${encodeURIComponent(code)}/${hit[1]}` : "";
}

export function impactText(o) {
  const parts = [];
  const im = o.impact || {};
  const dl = im.deliverables || {};
  if (im.duration_days) parts.push(`工期 ${fmt(im.duration_days)} 天`);
  if (dl.add?.length) parts.push(`新增 ${dl.add.join("、")}`);
  if (dl.remove?.length) parts.push(`去掉 ${dl.remove.map((x) => delivName(x)).join("、")}`);
  if (o.affects?.length) parts.push(`影响 ${o.affects.map((x) => delivName(x)).join("、")}`);
  if (o.commercial) parts.push("超出合同");
  return parts.join(" · ") || "待评估";
}

export function chartConclusion(s) {
  const c = s.contract_duration || 0, e = s.duration_effective || 0, p = s.duration_pending || 0;
  if (!c) return s.conclusion;
  const pct = Math.round((e / c) * 100);
  let t = `合同工期 ${c} 天，已生效变更 ${fmt(e)} → ${c + e} 天（${fmt(pct)}%）`;
  if (p) t += `；待判定和待签认的 ${fmt(p)} 天若都生效，到 ${c + e + p} 天`;
  return t;
}

// 累计工期对照合同工期：灰虚线 = 合同；青色阶梯 = 合同 + 已生效变更累计；琥珀虚线 = 加上待定变更后的预测
export function CumChart({ s }) {
  const W = 640, H = 130, L = 8, R = 120, T = 14, B = 22;
  const c = s.contract_duration || 0;
  const pts = [{ label: "合同", v: c }, ...(s.series || []).map((x) => ({ label: x.reg_code, v: c + x.cum }))];
  const last = pts[pts.length - 1].v;
  const end = last + (s.duration_pending || 0);
  const vals = [c, ...pts.map((x) => x.v), end];
  const lo = Math.min(...vals) * 0.9, hi = Math.max(...vals) * 1.05 || 1;
  const n = pts.length + (s.duration_pending ? 1 : 0);
  const x = (i) => L + (n > 1 ? (i * (W - L - R)) / (n - 1) : 0);
  const y = (v) => T + (H - T - B) * (1 - (v - lo) / (hi - lo || 1));
  const step = pts.map((p, i) => (i ? `L${x(i)},${y(pts[i - 1].v)} L${x(i)},${y(p.v)}` : `M${x(0)},${y(p.v)}`)).join(" ");
  return (
    <figure className="m0" aria-label="累计工期对照合同工期">
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img">
        <line x1={L} x2={W - R} y1={y(c)} y2={y(c)} stroke="var(--tx3)" strokeDasharray="4 3" />
        <text x={W - R + 6} y={y(c) + 4} fill="var(--tx3)" fontSize="11">合同 {c} 天</text>
        <path d={step} fill="none" stroke="var(--cyan)" strokeWidth="2" />
        {pts.map((p, i) => <g key={p.label}><circle cx={x(i)} cy={y(p.v)} r={3.5} fill="var(--cyan)" />
          <text x={x(i)} y={H - 6} fill="var(--tx3)" fontSize="10" textAnchor="middle">{p.label}</text></g>)}
        {s.duration_pending ? <g>
          <line x1={x(pts.length - 1)} x2={x(n - 1)} y1={y(last)} y2={y(end)} stroke="var(--amber)" strokeWidth="2" strokeDasharray="4 3" />
          <circle cx={x(n - 1)} cy={y(end)} r={3.5} fill="var(--amber)" />
          <text x={x(n - 1)} y={H - 6} fill="var(--tx3)" fontSize="10" textAnchor="middle">待定</text></g> : null}
        <text x={W - R + 6} y={y(s.duration_pending ? end : last) - 4} fill="var(--cyan)" fontSize="11">{s.duration_pending ? end : last} 天</text>
      </svg>
      <figcaption className="sub">{chartConclusion(s)}</figcaption>
    </figure>
  );
}

// 对照合同基线：关口 0 锁定的合同值 / 当前（含已接受的变更）/ 本条变更后
function Impact({ code, o, onClose }) {
  const [d, setD] = useState(null);
  const [failed, setFailed] = useState(false);
  const load = useCallback(() => {
    setFailed(false);
    api.changeImpact(code, o.id).then(setD).catch(() => setFailed(true));
  }, [code, o.id]);
  useEffect(load, [load]);
  return (
    <Drawer title={`对照合同基线 · ${o.reg_code}`} onClose={onClose}>
      {failed ? <LoadFail what="对照合同基线" onRetry={load} /> : !d ? <Loading /> : <>
        <div className="sub">{d.locked ? `合同基线：项目启动放行时锁定；当前范围基线 v${d.baseline_version}` : "还没锁定合同基线，按全景当前值对照"}</div>
        <div className="note-amber">{d.conclusion}</div>
        {d.rows.length ? (
          <div className="tbl-wrap">
            <table className="tbl" aria-label="对照合同基线">
              <thead><tr><th>项</th><th>合同基线</th><th>当前</th><th>变更后</th></tr></thead>
              <tbody>{d.rows.map((x) => (
                <tr key={x.key}><td>{x.label}</td><td>{x.baseline || "—"}</td><td>{x.current || "—"}</td>
                  <td>{x.changed ? <span className="u-chip c-a">{x.after}</span> : (x.after || "—")}</td></tr>))}</tbody>
            </table>
          </div>) : null}
      </>}
    </Drawer>
  );
}

function Judge({ code, o, onClose, onDone }) {
  const [pick, setPick] = useState(o.commercial ? "formal" : "adjust");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function go(decision) {
    setBusy(true);
    setError("");
    try {
      await api.decideChangeOrder(code, o.id, decision, comment.trim());
      onDone();
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }
  return (
    <Drawer title={`变更判定 · ${o.reg_code}`} onClose={onClose}>
      <div className="sub">{o.request} · 来源 {o.origin || o.source} · 记录人 {o.created_by}</div>
      <div className="note-amber">影响评估：{impactText(o)}。建议：{o.commercial ? "正式变更" : "范围内调整"}。</div>
      <div className="opts" role="radiogroup" aria-label="三选一判定">
        {VERDICTS.map(([k, n, d]) => {
          const off = k === "adjust" && o.commercial;
          return (
            <button key={k} type="button" role="radio" aria-checked={pick === k} disabled={off || !can(o, k)}
              className={`opt${pick === k ? " rec" : ""}`} onClick={() => setPick(k)}>
              <b>{n}</b><span className="sub">{off ? "超出合同的只能判为正式变更" : d}</span>
            </button>);
        })}
      </div>
      <textarea aria-label="判定意见" rows={2} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="可写一句意见（选填）" />
      {error && <div className="sub err" role="alert">{error}</div>}
      <div className="row g6">
        <button className="u-btn pri" disabled={busy} onClick={() => go(pick)}>确定</button>
        <button className="u-btn sm" onClick={onClose}>稍后</button>
        {can(o, "reject") && <button className="u-btn sm" disabled={busy} onClick={() => go("reject")}>不通过</button>}
      </div>
    </Drawer>
  );
}

function AmendImpact({ code, o, onClose, onDone }) {
  const im = o.impact || {};
  const dl = im.deliverables || {};
  const [dur, setDur] = useState(im.duration_days == null ? "" : String(im.duration_days));
  const [add, setAdd] = useState((dl.add || []).join("、"));
  const [remove, setRemove] = useState((dl.remove || []).join("、"));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function save() {
    setBusy(true);
    setError("");
    try {
      await api.updateChangeImpact(code, o.id, { duration_days: dur === "" ? null : Math.round(Number(dur)),
        deliverables_add: list(add), deliverables_remove: list(remove) });
      onDone(`${o.reg_code} 影响说明已保存`);
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }
  return (
    <Drawer title={`补影响说明 · ${o.reg_code}`} onClose={onClose}>
      <div className="sub">{o.request} · 登记后补填影响；人员变化不记人日，写进变更说明。</div>
      <div className="row wrap g6">
        <label className="field">工期影响（天）<input type="number" step="1" aria-label="工期影响" value={dur} onChange={(e) => setDur(e.target.value)} /></label>
        <label className="field">新增交付件<input aria-label="新增交付件" value={add} onChange={(e) => setAdd(e.target.value)} placeholder="名称，多项用顿号隔开" /></label>
        <label className="field">去掉的交付件<input aria-label="去掉的交付件" value={remove} onChange={(e) => setRemove(e.target.value)} placeholder="代号或名称" /></label>
      </div>
      {o.verdict === "formal" && <div className="sub">正式变更改了影响后，请在下方变更单工作台重新导出给客户签。</div>}
      {error && <div className="sub err" role="alert">{error}</div>}
      <div className="row g6">
        <button className="u-btn pri" disabled={busy} onClick={save}>保存影响说明</button>
        <button className="u-btn sm" onClick={onClose}>取消</button>
      </div>
    </Drawer>
  );
}

function SignBack({ code, o, signers, onClose, onDone }) {
  const [on, setOn] = useState(bjToday());
  const [signer, setSigner] = useState(signers[0]?.key || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function save() {
    setBusy(true);
    setError("");
    try {
      await api.decideChangeOrder(code, o.id, "agreement_signed", "", { signed_on: on, signer });
      onDone(`${o.reg_code} 已登记签回，变更生效、范围基线升版`);
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }
  return (
    <Drawer title={`登记签回 · ${o.reg_code}`} onClose={onClose}>
      <div className="sub">{o.request} · 客户签回变更单后登记；签署人只选角色，不写姓名。</div>
      <div className="row wrap g6">
        <label className="field">签回日期<input type="date" aria-label="签回日期" value={on} onChange={(e) => setOn(e.target.value)} /></label>
        <label className="field">签署人（客户）
          <select aria-label="签署人（客户）" value={signer} onChange={(e) => setSigner(e.target.value)}>
            {signers.map((x) => <option key={x.key} value={x.key}>{x.name}</option>)}
          </select></label>
      </div>
      {error && <div className="sub err" role="alert">{error}</div>}
      <div className="row g6">
        <button className="u-btn pri" disabled={busy || !on || !signer} onClick={save}>确认签回</button>
        <button className="u-btn sm" onClick={onClose}>取消</button>
      </div>
    </Drawer>
  );
}

export default function ChangeRegister({ code, addSignal = 0 }) {
  const [d, setD] = useState(null);
  const [failed, setFailed] = useState(false);
  const [judge, setJudge] = useState(null);
  const [view, setView] = useState(null);
  const [adding, setAdding] = useState(false);
  const [amend, setAmend] = useState(null);
  const [sign, setSign] = useState(null);
  const [msg, setMsg] = useState("");
  const load = useCallback(() => {
    setFailed(false);
    api.changeOrders(code).then(setD).catch(() => setFailed(true));
  }, [code]);
  useEffect(load, [load]);
  useEffect(() => { if (addSignal) setAdding(true); }, [addSignal]);   // issue 2033：页头“登记变更”
  if (failed) return <LoadFail what="变更登记册" onRetry={load} />;
  if (!d) return <Loading />;
  const items = d.items || [];
  const s = d.summary || {};
  const done = (m) => { setAmend(null); setSign(null); setMsg(m); load(); notifyTodos(); };
  const formal = items.filter((o) => o.verdict === "formal" && ["agreement", "effective"].includes(o.status));
  const back = async (o) => {
    const r = await askConfirm({ title: `退回 ${o.reg_code}？`, okText: "退回", reason: "退回理由（记一句）", risk: "退回后本条关闭，不动计划与交付件。" });
    if (r) api.decideChangeOrder(code, o.id, "reject", r).then(() => done(`已退回 ${o.reg_code}`), (e) => setMsg(e.message || "退回失败"));
  };
  return (
    <>
    <section className="pnl pad mb12" aria-label="影响对照合同基线">
      <div className="row g8"><h3 className="h2">影响对照合同基线</h3><span className="sub">只记工期与交付件影响</span></div>
      {s.contract_duration ? <CumChart s={s} /> : <div className="sub">{s.conclusion || "合同要点卡写明工期后出对照图"}</div>}
    </section>
    <section className="pnl pad mb12" aria-label="变更登记册">
      <div className="sb">
        <span className="row g6"><h3 className="h2">变更登记册</h3><span className="u-chip c-n">范围基线 v{s.baseline || 1}</span></span>
        <button className="u-btn pri" onClick={() => setAdding(true)}>＋ 记为变更</button>
      </div>
      <div className="sub">客户额外需求、范围、时间、人员变化都记在这里；任何页面点“记为变更”即可。锁定后的改动由项目经理三选一判定。</div>
      {msg && <div className="sub" role="status">{msg}</div>}
      {items.length ? (
        <div className="tbl-wrap">
          <table className="tbl" aria-label="变更登记表">
            <thead><tr><th>编号</th><th>登记</th><th>内容</th><th>类型</th><th>来源</th><th>对照基线</th><th>工期影响</th><th>交付件影响</th><th>影响（Agent 评估）</th><th>状态</th><th>判定</th></tr></thead>
            <tbody>{items.map((o) => {
              const judgeable = JUDGE.some((k) => can(o, k)) && o.status === "draft";
              return (
                <tr key={o.id}>
                  <td>{o.reg_code}</td><td className="mono">{(o.created_at || "").slice(5, 10) || "—"}</td><td>{o.request}</td><td>{o.kind_name}</td>
                  <td>{srcTo(code, o.origin || o.source) ? <Link to={srcTo(code, o.origin || o.source)}>{o.origin || o.source}</Link> : o.origin || o.source}</td>
                  <td>{o.baseline_check || "—"}</td><td className="mono">{durText(o)}</td><td className="mono">{delivDelta(o)}</td>
                  <td><span className="row g6">{impactText(o)}<button className="u-btn sm" onClick={() => setView(o)}>对照合同基线</button>
                    {OPEN.includes(o.status) && <button className="u-btn sm" onClick={() => setAmend(o)}>补影响说明</button>}</span></td>
                  <td>{o.status === "draft"
                    ? <span className="row g6"><span className="u-chip c-a">待项目经理评估</span>
                      <span className="sub">建议：{o.commercial ? "正式变更" : "范围内调整"}</span></span>
                    : <span className="row g6">{o.verdict && <span className={`u-chip ${VERDICT_TONE[o.verdict]}`}>{o.verdict_name}</span>}
                      <span className={`u-chip ${o.status === "effective" || o.status === "recorded" ? "c-g" : o.status === "rejected" ? "c-n" : "c-a"}`}>{o.status_name}</span>
                      {o.signed && <span className="sub">{o.signed.on} 签回{o.signed.signer_name && ` · ${o.signed.signer_name}`}</span>}
                      {o.status === "agreement" && can(o, "agreement_signed") && <button className="u-btn sm" onClick={() => setSign(o)}>登记签回</button>}</span>}</td>
                  <td><span className="row g6">{o.status === "draft"
                    ? judgeable ? <button className="u-btn sm pri" onClick={() => setJudge(o)}>判定</button>
                      : <span className="sub" role="note">待项目经理判定 · {blockedReason(o, "formal")}</span>
                    : <button className="u-btn sm" onClick={() => setView(o)}>看判定</button>}
                    {OPEN.includes(o.status) && can(o, "reject") && <button className="u-btn sm" onClick={() => back(o)}>退回</button>}</span></td>
                </tr>);
            })}</tbody>
          </table>
        </div>
      ) : <EmptyState title="变更登记册还是空的">客户提出范围、时间、交付件的改动时，在任何页面点“记为变更”就进这里。</EmptyState>}
      {formal.map((o) => (
        <ClientFileBench key={o.id} code={code} kind="change_order" title={`变更单（${o.reg_code}）`} fileRef={o.id}
          onExport={() => api.exportChangeOrder(code, o.id)} />))}
      {judge && <Judge code={code} o={judge} onClose={() => setJudge(null)} onDone={() => { setJudge(null); load(); notifyTodos(); }} />}
      {view && <Impact code={code} o={view} onClose={() => setView(null)} />}
      {amend && <AmendImpact code={code} o={amend} onClose={() => setAmend(null)} onDone={done} />}
      {sign && <SignBack code={code} o={sign} signers={d.signers || []} onClose={() => setSign(null)} onDone={done} />}
      {adding && <ChangeDialog code={code} origin="变更登记册" onClose={() => setAdding(false)} onDone={(m) => { setMsg(m); load(); }} />}
    </section>
    </>
  );
}
