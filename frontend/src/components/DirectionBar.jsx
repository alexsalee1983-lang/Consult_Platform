// 六期 A129 方案取舍：关键方向条与抽屉（54-v4 n4-plan 目标方案页签顶部，示意 47）。
// 每个关键方向单独选，不是整体三选一：点方向开抽屉看客户约束与 2～3 个候选（利弊、对目标方案 / 制度清单 / 路线图的影响），
// 选一个、都不合适就自定义、客户提的定制要求去变更登记；已定方向可改选，改选后目标方案、路线图标“需更新”；
// 未定方向自动列入方案评审材料“待您决定的取舍点”。后端利旧 A114 取舍卡（backend/app/project/tradeoffs.py）。
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { notifyTodos } from "../cockpit/view.js";
import { dirBrief, dirLabel, dirLight, needReason, staleText } from "../directions.js";
import { ChangeForm } from "./ChangeForm.jsx";
import { LoadFail } from "./common.jsx";
import { Drawer, EmptyState } from "./kit.jsx";

const TARGETS = [["D5", "目标方案"], ["D6", "制度清单"], ["D7", "路线图"]];
const base = (code) => `/project/${encodeURIComponent(code)}`;

function Candidate({ q, o, chosen, onPick, picked }) {
  return (
    <div className={`pnl pad${chosen ? " picked" : ""}`} aria-label={`候选 ${o.key}`}>
      <div className="sb">
        <b>{o.key} · {o.text}{q.recommendation === o.key && <> <span className="u-chip c-n">推荐</span></>}</b>
        {chosen ? <span className="u-chip c-g">已选</span>
          : <button className="u-btn sm" aria-pressed={picked} onClick={onPick}>选这个</button>}
      </div>
      <div className="sub">利：{o.pros || "—"}　弊：{o.cons || "—"}</div>
      {TARGETS.some(([t]) => o.impact?.[t]) && (
        <ul className="lst" aria-label="影响">
          {TARGETS.filter(([t]) => o.impact[t]).map(([t, n]) => <li key={t} className="sub">{n}：{o.impact[t]}</li>)}
        </ul>
      )}
    </div>
  );
}

function DirectionDrawer({ code, d, q, constraints, onClose, onDone }) {
  const [pick, setPick] = useState("");          // 候选字母；"custom" 为自定义
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [chg, setChg] = useState(false);       // issue 1229：客户定制要求就地“记为变更”，不跳页
  const [evalv, setEvalv] = useState(null);     // issue 1273：自定义方案 Agent 初评 {text, r?, error?}
  const [evaluating, setEvaluating] = useState(false);
  const change = d.state !== "pending";
  const custom = pick === "custom";
  const must = custom || needReason(q, pick);
  const plan = text.trim();
  const judged = evalv && evalv.text === plan;    // 初评对应当前写的方案（改了方案要重评）
  async function assess() {
    setEvaluating(true);
    setError("");
    try {
      setEvalv({ text: plan, r: await api.tradeoffCustomAssess(code, q.id, plan) });
    } catch (e) {
      setEvalv({ text: plan, error: e.message });
    } finally {
      setEvaluating(false);
    }
  }
  async function submit() {
    setBusy(true);
    setError("");
    try {
      await api.tradeoffChoose(code, q.id, { choice: custom ? "" : pick, reason: text.trim(), change });
      await onDone(change ? `方向 ${d.no} 已改选：目标方案、路线图受影响的地方已标“需更新”` : `方向 ${d.no} 已定`);
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }
  return (
    <Drawer title={`方向 ${d.no} · ${d.title}`} onClose={onClose}>
      <div className="row sub"><span className={`l l-${dirLight(d)}`} /> {dirLabel(d)}
        {d.stale.length > 0 && <span className="u-chip c-a">{staleText(d)}需更新</span>}</div>
      {q.reason && <div className="sub">推荐理由：{q.reason}</div>}
      <section aria-label="客户约束">
        <div className="cap">客户约束</div>
        {constraints.length === 0 ? <div className="sub">还没有约束；启动会、中期汇报回流定下的会列在这里。</div> : (
          <div className="row wrap g6">
            {constraints.map((c, i) => <span key={i} className={`u-chip ${c.pending ? "c-a" : "c-n"}`} title={c.source}>
              {c.label}：{c.pending ? "待定" : c.value}</span>)}
          </div>
        )}
      </section>
      <section aria-label="候选" className="col g8">
        <div className="cap">候选</div>
        {q.options.map((o) => (
          <Candidate key={o.key} q={q} o={o} chosen={d.state === "decided" && d.choice === o.key} picked={pick === o.key}
            onPick={() => { setPick(pick === o.key ? "" : o.key); setError(""); }} />
        ))}
        {d.state === "custom" && (
          <div className="pnl pad picked" aria-label="自定义方案">
            <div className="sb"><b>自定义</b><span className="u-chip c-g">已选</span></div>
            <div className="sub">{d.custom}</div>
          </div>
        )}
      </section>
      {custom && (
        <section className="pnl pad col g6" aria-label="客户自定义方案">
          <b>客户自定义方案</b>
          <div className="sub">候选只是起点。客户要的组合不在候选里时，在这里写；Agent 评估与合同、现状的差距与成本，超出合同范围的走“记为变更”。</div>
          <textarea aria-label="自定义方案" rows={3} value={text} onChange={(e) => setText(e.target.value)}
            placeholder="写下自定义方案（一句话，不写口令、IP、人名）" />
          {judged && evalv.r && (
            <div className="pnl pad col g6" role="status" aria-label="Agent 初评">
              <span><span className={`u-chip ${evalv.r.need_change ? "c-a" : "c-g"}`}>{evalv.r.feasible_name}</span> Agent 初评：{evalv.r.line}</span>
              {evalv.r.reason && <span className="sub">{evalv.r.reason}</span>}
              {evalv.r.need_change && !chg && <div><button className="u-btn sm" onClick={() => setChg(true)}>超出范围 → 记为变更</button></div>}
            </div>
          )}
          {judged && evalv.error && <div className="sub err" role="alert">{evalv.error}；可先加入，项目经理判定时再核范围。</div>}
          <div className="row wrap g6">
            <button className="u-btn sm" disabled={evaluating || !plan} onClick={assess}>
              {evaluating ? "Agent 初评中…" : judged ? "重新初评" : "请 Agent 初评"}</button>
            <button className="u-btn pri" disabled={busy || !plan || !judged} onClick={submit}
              title={judged ? "" : "先请 Agent 初评"}>
              {change ? "改选" : `作为第 ${q.options.length + 1} 个选项加入`}</button>
          </div>
        </section>
      )}
      {pick && !custom && (
        <div className="col g6">
          <textarea aria-label="一句理由" rows={2} value={text} onChange={(e) => setText(e.target.value)}
            placeholder={must ? "没有选推荐，请写一句理由" : "可写一句理由（选填）"} />
          <div><button className="u-btn pri" disabled={busy || (must && !text.trim())} onClick={submit}>{change ? "改选" : "选定"}</button></div>
        </div>
      )}
      {error && <div className="sub err" role="alert">{error}</div>}
      <div className="row wrap g6">
        <button className="u-btn sm" aria-pressed={custom} onClick={() => { setPick(custom ? "" : "custom"); setError(""); }}>＋ 自定义</button>
        <button className="u-btn sm" aria-pressed={chg} onClick={() => setChg(!chg)}>客户定制要求 → 记为变更</button>
        {d.state === "pending" && <button className="u-btn sm" onClick={() => onClose("已列入方案评审材料“待您决定的取舍点”")}>带到评审会让客户定</button>}
      </div>
      {chg && <ChangeForm key={judged && evalv.r?.change ? "init" : "blank"} code={code} origin={`方案取舍 · 方向 ${d.no}`}
        init={custom && judged ? evalv.r?.change : null} onCancel={() => setChg(false)} onDone={(m) => onClose(m)} />}
      <div className="sub">选定后结果带入目标方案和路线图；改选时受影响的地方标“需更新”。</div>
    </Drawer>
  );
}

export default function DirectionBar({ code, onChanged }) {
  const [v, setV] = useState(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(0);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    setFailed(false);
    try {
      setV(await api.tradeoffs(code));
    } catch {
      setFailed(true);
    }
  }, [code]);
  useEffect(() => { load(); }, [load]);
  if (failed) return <LoadFail what="关键方向" onRetry={load} />;
  if (!v) return null;
  const dirs = v.directions || [];
  const s = v.summary || { total: 0, decided: 0, pending: 0, stale: 0 };
  const running = v.job.status === "queued" || v.job.status === "running";
  const cur = dirs.find((d) => d.id === open);
  const q = cur && v.questions.find((x) => x.id === cur.id);
  async function generate() {
    setError("");
    try {
      await api.tradeoffsGenerate(code);
      await load();
    } catch (e) {
      setError(e.message);
    }
  }
  const close = (msg) => { setOpen(0); if (typeof msg === "string") setNotice(msg); };
  async function done(msg) {
    setOpen(0);
    setNotice(msg);
    await load();
    notifyTodos();
    onChanged?.();
  }
  return (
    <section aria-label="关键方向" className="mb12">
      <div className="sb">
        <span className="row"><b>关键方向</b><span className={`u-chip ${s.pending ? "c-a" : "c-g"}`}>已定 {s.decided} / {s.total} 方向</span></span>
        <button className="u-btn sm" disabled={running} onClick={generate}>{running ? "Agent 出题中…" : dirs.length ? "请 Agent 补充方向" : "请 Agent 出题"}</button>
      </div>
      {dirs.length === 0 ? (
        <EmptyState title="还没有关键方向">Agent 按客户约束和差距分析找出要拍板的方向，每个方向给 2～3 个候选。</EmptyState>
      ) : (
        <div role="list" className="dirs mt8">
          {dirs.map((d) => (
            <button key={d.id} role="listitem" className="pnl pad dir"
              aria-label={`方向 ${d.no} ${d.title}`} onClick={() => { setOpen(d.id); setNotice(""); }}>
              <div className="sub">方向 {d.no}</div>
              <b className="sm">{d.title}</b>
              <div className="row sub"><span className={`l l-${dirLight(d)}`} /> {dirLabel(d)}
                {d.stale.length > 0 && <span className="u-chip c-a">需更新</span>}</div>
              <div className="sub">{dirBrief(d)}</div>
            </button>
          ))}
        </div>
      )}
      {s.stale > 0 && (
        <div className="sub mt8" role="status">
          <span className="u-chip c-a">需更新</span> 方向改选后，{dirs.filter((d) => d.stale.length).map((d) => `方向 ${d.no}（${staleText(d)}）`).join("、")}要按新取舍更新。
        </div>
      )}
      {s.pending > 0 && (
        <div className="sub mt8">
          未定方向 {s.pending} 个已自动列入 <Link to={`${base(code)}/n4-plan?part=slides`}>方案评审材料 · 待您决定的取舍点</Link>
        </div>
      )}
      {notice && <div className="sub mt8" role="status">{notice}</div>}
      {v.job.error && <div className="sub err" role="alert">出题失败：{v.job.error}</div>}
      {error && <div className="sub err" role="alert">{error}</div>}
      {cur && q && <DirectionDrawer key={cur.id} code={code} d={cur} q={q} constraints={v.constraints} onClose={close} onDone={done} />}
    </section>
  );
}
