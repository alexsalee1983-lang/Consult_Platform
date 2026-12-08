import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api.js";
import { LOADING_TEXT, Loading } from "../components/common.jsx";
import { askConfirm } from "../components/ConfirmDialog.jsx";
import { Legend, Ring } from "../components/charts.jsx";
import { levelBoxes, rootCauses, stepProgress } from "../indicatorsBoard.js";
import KbPoison from "./KbPoison.jsx";
import { onEnter, PageHeader } from "../components/kit.jsx";
import {
  ACTIONS, CATEGORIES, LEVELS, LEVEL_CLS, NOTE_MAX, REF_KINDS, ROOT_CAUSES, STEPS, STEP_LABEL,
  dueText, eventPayload, nextStep, rollbackVersions, statusLabel, validateEvent, versionLabel,
} from "../qualityIncidents.js";
import { delivName } from "../delivNames.js";   // 六期 #920：界面只写中文名

// AI 质量事件台账与处置（四期 F3②）：只给咨询业务负责人。描述与处置说明只记长度和摘要哈希，页面不回显原文。
// 六期 A143（示意 54）：投毒处置并入为页签（/kb/poison 路由保留）；P1～P3 未关闭计数带遏制倒计时、近 90 天根因环形、
// 每行八步进度条；遏制超时进“我的任务”（后端 incident_contain 卡）。八步、回滚、只追加都不变。
const STATUS_FILTER = [["", "全部"], ["open", "未关闭"], ["closed", "已关闭"]];
const RC_COLORS = ["var(--cyan)", "var(--amber)", "var(--crim)", "var(--tx2)", "var(--tx3)"];   // 根因待定恒为最后一色
const STEP_BG = { d: "var(--ok)", c: "var(--cyan)", late: "var(--crim)", "": "var(--s3)" };

function Steps({ inc }) {
  return (
    <span style={{ display: "inline-flex", gap: 3, verticalAlign: "middle" }} aria-label="八步进度">
      {stepProgress(inc).map((k, i) => (
        <i key={STEPS[i].key} title={STEPS[i].label} data-step={k || "todo"}
          style={{ width: 16, height: 6, borderRadius: 3, background: STEP_BG[k] }} />
      ))}
    </span>
  );
}

function Board({ items }) {
  const boxes = levelBoxes(items);
  const rc = rootCauses(items);
  const parts = rc.parts.map((p, i) => ({ ...p, color: p.label === "根因待定" ? RC_COLORS[4] : RC_COLORS[i] }));
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr)) minmax(0, 2.2fr)", gap: 12 }}>
      {boxes.map((b) => (
        <div key={b.level} className="pnl pad" data-level={b.level}
          style={b.hot && b.level === "P1" ? { borderColor: "var(--crim)", background: "var(--crim-d)" } : undefined}>
          <b className="mono" style={{ fontSize: 34, lineHeight: 1.1, display: "block",
            color: b.hot ? "var(--crim)" : "var(--tx)" }}>{b.n}</b>
          <span style={{ color: "var(--tx2)" }}>{b.level} 未关闭</span>
          <div className="sub" style={{ color: b.hot ? "var(--crim)" : undefined }}>{b.hint}</div>
        </div>
      ))}
      <div className="pnl pad" aria-label="近 90 天根因">
        <b>近 90 天根因</b> <span className="sub">— {rc.total} 起</span>
        {rc.total ? (
          <div style={{ display: "flex", gap: 12, alignItems: "center", marginTop: 6 }}>
            <Ring parts={parts} size={96} center={rc.total} label="近 90 天根因分布" />
            <Legend parts={parts} />
          </div>
        ) : <div className="sub">近 90 天没有登记事件</div>}
      </div>
    </div>
  );
}

function fmt(t) {
  return t ? new Date(t).toLocaleString("zh-CN", { hour12: false }) : "—";
}

function Summary({ s }) {
  if (!s) return null;
  return (
    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
      <span className="chip c-c">未关闭 {s.open}</span>
      {LEVELS.map((lv) => <span key={lv} className={`chip ${LEVEL_CLS[lv]}`}>{lv} {s.by_level?.[lv] ?? 0}</span>)}
      <span className="chip c-n">未分级 {s.by_level?.ungraded ?? 0}</span>
      <span className={`chip ${s.overdue ? "c-r" : "c-g"}`}>遏制超时 {s.overdue}</span>
    </div>
  );
}

// 遏制“回滚 Agent 版本”（四期 F3②g）：选 Agent 与版本库里的已合入版本；已回滚的可带理由撤销。
function AgentRollback({ agent, version, onChange }) {
  const [agents, setAgents] = useState([]);
  const [h, setH] = useState(null);
  const [reason, setReason] = useState("");
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.agents().then(setAgents).catch((e) => setMsg(e.message)); }, []);
  const loadH = useCallback(() => {
    setH(null);
    if (agent) api.agentMdVersions(agent).then(setH).catch((e) => setMsg(e.message));
  }, [agent]);
  useEffect(() => { loadH(); }, [loadH]);
  const unpin = async () => {
    if (!(await askConfirm(`确定撤销 ${agent} 的回滚、恢复仓库当前版本？`))) return;
    setBusy(true);
    setMsg(null);
    try {
      await api.agentMdUnpin(agent, reason.trim());
      setReason("");
      setMsg("已撤销回滚");
      loadH();
    } catch (e) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  };
  const targets = rollbackVersions(h);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6, width: "100%" }}>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <select className="inp" aria-label="回滚的 Agent" value={agent}
          onChange={(e) => onChange({ agent: e.target.value, version: "" })}>
          <option value="">选 Agent</option>
          {agents.map((a) => <option key={a.code} value={a.code}>{a.code} {a.name}</option>)}
        </select>
        {agent && (
          <select className="inp" aria-label="回滚到版本" value={version} onChange={(e) => onChange({ agent, version: e.target.value })}>
            <option value="">{h ? (targets.length ? "选目标版本" : "版本库里没有可回滚的旧版本") : LOADING_TEXT}</option>
            {targets.map((x) => <option key={x.version} value={x.version}>{versionLabel(x, h)}</option>)}
          </select>
        )}
      </div>
      {h && (
        <div className="sub">
          仓库当前 <span className="mono">{h.current || "—"}</span>
          {h.pinned
            ? <> · 已回滚到 <span className="mono">{h.pinned}</span>{h.pinned_incident ? `（事件 #${h.pinned_incident}）` : ""}</>
            : " · 未回滚"}
          {" "}· 只能回滚到已合入的版本
        </div>
      )}
      {h?.pinned && (
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <input className="inp" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)}
            placeholder="撤销理由（只记长度）" aria-label="撤销理由" />
          <button type="button" className="btn" disabled={busy || !reason.trim()} onClick={unpin}>撤销回滚</button>
        </div>
      )}
      {msg && <span className="sub" role="status">{msg}</span>}
    </div>
  );
}

function EventForm({ inc, onDone }) {
  const suggested = nextStep(inc.events || []);
  const [f, setF] = useState({ step: suggested || "assess", level: "", action: "", root_cause: "", note: "", agent: "", version: "" });
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  if (inc.status === "closed") return <div className="sub">已复盘关闭，处置记录只追加、不能再改。</div>;
  const submit = async () => {
    const msg = validateEvent(f);
    if (msg) return setError(msg);
    if (f.step === "review" && !(await askConfirm({ title: "确定复盘关闭？", risk: "复盘关闭后不能再追加处置。" }))) return;
    setBusy(true);
    setError(null);
    try {
      await api.addIncidentEvent(inc.id, eventPayload(f));
      setF({ step: "assess", level: "", action: "", root_cause: "", note: "", agent: "", version: "" });
      onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="col g8">
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <select className="inp" aria-label="处置步骤" value={f.step} onChange={set("step")}>
          {STEPS.slice(1).map((s) => (
            <option key={s.key} value={s.key}>{s.label}{s.key === suggested ? "（建议）" : ""}</option>
          ))}
        </select>
        {f.step === "grade" && (
          <select className="inp" aria-label="分级" value={f.level} onChange={set("level")}>
            <option value="">选分级</option>
            {LEVELS.map((lv) => <option key={lv} value={lv}>{lv}</option>)}
          </select>
        )}
        {f.step === "contain" && (
          <select className="inp" aria-label="遏制措施" value={f.action} onChange={set("action")}>
            <option value="">选遏制措施</option>
            {Object.entries(ACTIONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        )}
        {f.step === "contain" && f.action === "rollback_agent" && (
          <AgentRollback agent={f.agent} version={f.version} onChange={(x) => setF({ ...f, ...x })} />
        )}
        {f.step === "root_cause" && (
          <select className="inp" aria-label="根因类别" value={f.root_cause} onChange={set("root_cause")}>
            <option value="">选根因类别</option>
            {Object.entries(ROOT_CAUSES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        )}
      </div>
      <textarea aria-label="处置说明" className="inp" style={{ height: 72, padding: 8 }} maxLength={NOTE_MAX} value={f.note}
        onChange={set("note")} placeholder="处置说明（只存长度与摘要哈希，不存原文；不要写客户原文和机密级内容）" />
      <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
        <button className="btnp" disabled={busy} onClick={submit}>追加处置</button>
        {error && <span className="err" role="alert">{error}</span>}
      </div>
    </div>
  );
}

function Detail({ id, onChanged }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => {
    setError(null);
    api.qualityIncident(id).then(setD).catch((e) => setError(e.message));
  }, [id]);
  useEffect(() => { setD(null); load(); }, [load]);
  if (error) return <section className="pnl pad err" role="alert">{error}</section>;
  if (!d) return <Loading />;
  return (
    <section className="pnl pad col g10">
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <b>事件 {d.no || `#${d.id}`}</b>
        <span className="chip c-n">{d.category_label || CATEGORIES[d.category] || d.category}</span>
        {d.level ? <span className={`chip ${LEVEL_CLS[d.level]}`}>{d.level}</span> : <span className="chip c-n">未分级</span>}
        <span className={`chip ${d.status === "closed" ? "c-g" : "c-a"}`}>{statusLabel(d.status)}</span>
        <span className={`chip ${d.overdue ? "c-r" : "c-n"}`}>{dueText(d)}</span>
      </div>
      <div className="sub">
        挂在 {REF_KINDS[d.ref_kind] || d.ref_kind} <span className="mono">{d.ref_id}</span>
        {d.project && <> · 项目 <span className="mono">{d.project}</span></>} · 登记人 {d.reported_by} · {fmt(d.created_at)}
        · 描述 {d.description_len} 字 <span className="mono">{(d.description_sha || "").slice(0, 12)}</span>
      </div>
      <div>
        <div className="sub">影响面</div>
        {d.impact?.length ? d.impact.map((x) => (
          <Link key={`${x.project}/${x.deliverable}`} className="mono" style={{ marginRight: 12 }}
            to={`/project/${encodeURIComponent(x.project)}/deliverables/${encodeURIComponent(x.deliverable)}`}>
            {x.project} · {delivName(x.deliverable)}
          </Link>
        )) : <span className="sub">没有查到受影响的交付件</span>}
      </div>
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>步骤</th><th>内容</th><th>说明</th><th>处置人</th><th>时间</th></tr></thead>
        <tbody>
          {(d.events || []).map((e, i) => (
            <tr key={i}>
              <td>{STEP_LABEL[e.step] || e.step}</td>
              <td>{e.level || ACTIONS[e.action] || ROOT_CAUSES[e.root_cause] || "—"}</td>
              <td className="sub">{e.note_len ? <>{e.note_len} 字 <span className="mono">{(e.note_sha || "").slice(0, 12)}</span></> : "—"}</td>
              <td>{e.actor}</td>
              <td className="sub">{fmt(e.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      <EventForm inc={d} onDone={() => { load(); onChanged(); }} />
    </section>
  );
}

function Incidents({ initialId }) {
  const [status, setStatus] = useState("open");
  const [level, setLevel] = useState("");
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [sel, setSel] = useState(initialId);
  const load = useCallback(() => {      // 一次取全部，计数与环形不受筛选影响；筛选在页面上做
    setError(null);
    api.qualityIncidents("", "").then(setData).catch((e) => setError(e.message));
  }, []);
  useEffect(() => { load(); }, [load]);
  const items = (data?.items || []).filter((i) => (!status || (i.status === "closed") === (status === "closed"))
    && (!level || i.level === level));
  return (
    <>
      <div className="sub">按八步处置：登记 → 分级 → 遏制 → 影响评估 → 纠正 → 根因 → 预防 → 复盘关闭。P1 4 小时内遏制，P2 1 个工作日；遏制超时标红并进“我的任务”。处置记录只追加。</div>
      {data && <Board items={data.items} />}
      <Summary s={data?.summary} />
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        {STATUS_FILTER.map(([v, label]) => (
          <button key={v || "all"} className="btn sm" disabled={v === status} onClick={() => setStatus(v)}>{label}</button>
        ))}
        <select className="inp" aria-label="按分级过滤" value={level} onChange={(e) => setLevel(e.target.value)}>
          <option value="">全部分级</option>
          {LEVELS.map((lv) => <option key={lv} value={lv}>{lv}</option>)}
        </select>
      </div>
      {error && <div className="err" role="alert">{error}</div>}
      {!data && !error && <Loading />}
      {data && (
        <section className="pnl pad">
          {items.length === 0 ? <div className="sub">没有符合条件的事件</div> : (
            <div className="tbl-wrap">
            <table className="tbl">
              <thead><tr><th>编号</th><th>分级</th><th>类别</th><th>挂在</th><th>项目</th><th>遏制时限</th><th>进度</th><th>卡在</th><th>登记</th></tr></thead>
              <tbody>
                {items.map((i) => (
                  <tr key={i.id} onClick={() => setSel(i.id)} style={{ cursor: "pointer" }} aria-selected={sel === i.id} tabIndex={0} onKeyDown={onEnter(() => setSel(i.id))}>
                    <td className="mono">{i.no || `#${i.id}`}</td>
                    <td>{i.level ? <span className={`chip ${LEVEL_CLS[i.level]}`}>{i.level}</span> : <span className="sub">未分级</span>}</td>
                    <td>{i.category_label || CATEGORIES[i.category] || i.category}</td>
                    <td>{REF_KINDS[i.ref_kind] || i.ref_kind} <span className="mono">{i.ref_id}</span></td>
                    <td className="mono">{i.project || "—"}</td>
                    <td><span className={i.overdue ? "err" : "sub"}>{dueText(i)}</span></td>
                    <td><Steps inc={i} /></td>
                    <td>{statusLabel(i.status)}</td>
                    <td className="sub">{i.reported_by} · {fmt(i.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          )}
        </section>
      )}
      {sel && <Detail id={sel} onChanged={load} />}
    </>
  );
}

export default function QualityIncidents() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "poison" ? "poison" : "incidents";
  const [poisonOpen, setPoisonOpen] = useState(0);
  useEffect(() => {
    api.kbPoisonList("").then((xs) => setPoisonOpen((xs || []).filter((x) => x.status !== "closed").length))
      .catch(() => setPoisonOpen(0));
  }, []);
  const go = (t) => setParams(t === "poison" ? { tab: "poison" } : {});
  return (
    <div className="col g12">
      <PageHeader cap="咨询业务负责人 · 仅负责人" title="AI 质量事件" />
      <div className="tabs" role="tablist">
        <button type="button" role="tab" aria-selected={tab === "incidents"} className={tab === "incidents" ? "on" : undefined}
          onClick={() => go("incidents")}>质量事件</button>
        <button type="button" role="tab" aria-selected={tab === "poison"} className={tab === "poison" ? "on" : undefined}
          onClick={() => go("poison")}>投毒处置{poisonOpen > 0 && <span className="chip c-a" style={{ marginLeft: 6 }}>{poisonOpen}</span>}</button>
      </div>
      {tab === "poison" ? <KbPoison embedded /> : <Incidents initialId={Number(params.get("id")) || null} />}
    </div>
  );
}
