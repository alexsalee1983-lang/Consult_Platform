// 六期 #1234 K2（总成 2.3 任务卡 → 卡内处理）：超期汇总、来源确认、批次合并三类卡在单卡处理页里办完，
// 不再落到旧审批队列八页签。只显示编号、标题、计数与派给谁，不含检索原文和交付件正文。
import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api, RUN_STATUS } from "../api.js";
import { Loading } from "./common.jsx";
import { EmptyState } from "./kit.jsx";
import PoolEntry from "./PoolEntry.jsx";
import { Group } from "./SourceConfirm.jsx";
import { CHECK_LABEL, Findings, ReviewActions, SampleActions } from "../pages/KbReview.jsx";

// 加载、出错、空三态；load 变了就重取
function useLoad(load) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const run = useCallback(() => { setError(null); return load().then(setData, setError); }, [load]);
  useEffect(() => { run(); }, [run]);
  return { data, error, run };
}

function Fail({ error, onRetry }) {
  return <><Loading error={error} /><button type="button" className="u-btn sm" onClick={onRetry}>重试</button></>;
}

// 超期汇总（业务负责人督办）：卡上带明细，按已等天数排
export function OverdueView() {
  const load = useCallback(() => api.myTasks().then((d) => d.tasks.find((t) => t.kind === "kb_overdue") || null), []);
  const { data, error, run } = useLoad(load);
  if (error) return <Fail error={error} onRetry={run} />;
  if (data === null) return <Loading />;
  if (!data) return <EmptyState title="已没有超 7 天未处理的知识待办">回我的任务看其他待办。</EmptyState>;
  return (
    <section className="pnl pad g8" aria-label="超期明细">
      <div className="sb"><h2 className="h2">{data.title}</h2><span className="sub">{data.situation}</span></div>
      <div className="tbl-wrap">
        <table className="tbl">
          <thead><tr><th>类型</th><th>事项</th><th>派给</th><th>已等</th></tr></thead>
          <tbody>
            {(data.items || []).map((r) => (
              <tr key={`${r.kind}-${r.title}`}><td>{r.kind_name}</td><td>{r.title}</td>
                <td>{r.assignee || "该角色任一人可办"}</td><td className="mono">{r.days} 天</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="sub">对应的人办完后这张卡自动消失；长期没人办，请在平台设置里调整知识专家 / 知识管理员的人手。</div>
    </section>
  );
}

// 来源确认（知识管理员）：只给任务卡这一组网址，确认或不做；本组办完回我的任务
export function SourceView({ refId, can, onAllDone }) {
  const load = useCallback(() => api.kbConfirmQueue().then((gs) =>
    (gs || []).find((g) => g.items.some((i) => String(i.id) === refId)) || false), [refId]);
  const { data, error, run } = useLoad(load);
  const after = async () => {
    const g = await load();
    if (g) run();
    else onAllDone();
  };
  if (error) return <Fail error={error} onRetry={run} />;
  if (data === null) return <Loading />;
  if (!data) return <EmptyState title="这组来源已处理或已不在待办里">回我的任务看其他待办。</EmptyState>;
  return <Group g={data} canDecide={can} onDone={after} />;
}

const BATCH_LOAD = {
  kb_content: (batch) => api.kbQueue({ batch }).then((r) => r.items),
  kb_compliance: (batch) => api.kbQueue({ batch }).then((r) => r.items),
  recheck: (batch) => api.kbRecheckQueue({ batch }).then((r) => r.items),
  sample: (batch) => api.kbSamples({ batch }).then((r) => r.items),
};
const REVIEW = new Set(["kb_content", "kb_compliance"]);

// 总成 6.0 第 5 条：卡内审阅视图。认可 = 条目 + 出处 + 知识审核 Agent 意见 + 认可 / 退回 + 一句理由；
// 抽检 = 左原文、右 Agent 意见，下方通过 / 不通过 + 一句理由；同一张卡连续审，“同意 Agent 意见”可批量。
const AGENT_ROLE = { review: "agent", sample: "sample_agent" };
const AGENT_DECISION = { approve: ["c-g", "建议通过"], reject: ["c-r", "建议不通过"], flag: ["c-a", "存疑"] };
export function agentOpinion(v, role) {
  const rs = (v?.reviews || []).filter((r) => r.review_role === role);
  return rs.length ? rs[rs.length - 1] : null;
}

function AgentOpinion({ r }) {
  if (!r) return <div className="sub">知识审核 Agent 还没给意见，请按原文自行判断。</div>;
  const [cls, label] = AGENT_DECISION[r.decision] || ["c-a", r.decision];
  return (
    <div className="col g6">
      <div className="row"><span className={`u-chip ${cls}`}>{label}</span>{r.comment && <span className="sub">{r.comment}</span>}</div>
      <Findings f={r.findings || {}} />
    </div>
  );
}

function Source({ v }) {
  const ref = [v.ref_document, v.ref_code, v.ref_version && `版本 ${v.ref_version}`].filter(Boolean).join(" · ");
  if (!v.source_detail && !ref) return <div className="sub">出处：未填</div>;
  return <div className="sub">出处：{[v.source_detail, ref].filter(Boolean).join("；")}</div>;
}

function ReviewView({ v, onDone }) {
  return (
    <div className="col g8" aria-label="认可视图">
      <div className="col g6">
        <span className="cap">条目</span>
        {v.summary && <div>{v.summary}</div>}
        {v.body && <details><summary className="sub">看正文</summary><pre className="inp">{v.body}</pre></details>}
        <Source v={v} />
      </div>
      <div className="col g6"><span className="cap">知识审核 Agent 意见</span><AgentOpinion r={agentOpinion(v, AGENT_ROLE.review)} /></div>
      <ReviewActions v={v} onDone={onDone} />
    </div>
  );
}

function SampleView({ v, onDone }) {
  return (
    <div className="col g8" aria-label="抽检视图">
      <div className="grid2">
        <section className="col g6" aria-label="原文"><span className="cap">原文</span><Source v={v} /><pre className="inp">{v.body || "（无正文）"}</pre></section>
        <section className="col g6" aria-label="Agent 意见"><span className="cap">Agent 意见</span><AgentOpinion r={agentOpinion(v, AGENT_ROLE.sample)} /></section>
      </div>
      <SampleActions v={v} onDone={onDone} />
    </div>
  );
}

function BatchRow({ row, kind, onDone }) {
  const [v, setV] = useState(null);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState(null);
  function toggle() {
    setOpen(!open);
    if (!open && !v) api.kbVersion(row.id).then(setV, setError);
  }
  const View = REVIEW.has(kind) ? ReviewView : SampleView;
  return (
    <li className="col g6">
      <div className="sb">
        <span><span className="mono sub">{row.doc_id}</span> {row.title}</span>
        <button type="button" className="u-btn sm" aria-expanded={open} onClick={toggle}>{open ? "收起" : "逐条审"}</button>
      </div>
      {open && (error ? <Loading error={error} /> : !v ? <Loading /> : <View v={v} onDone={() => onDone(row.id)} />)}
    </li>
  );
}

// 抽检批次：Agent 建议通过的那几条，一键按 Agent 意见判通过；建议不通过、存疑、没意见的留给人逐条看
function AgreeAgent({ rows, onDone }) {
  const ok = rows.filter((r) => agentOpinion(r, AGENT_ROLE.sample)?.decision === "approve");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (!ok.length) return null;
  async function run() {
    setBusy(true);
    setError("");
    try {
      for (const r of ok) {
        await api.kbSample(r.id, "pass", "同意 Agent 意见");
        onDone(r.id);
      }
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="row">
      <button type="button" className="u-btn" disabled={busy} onClick={run}>同意 Agent 意见（{ok.length} 条）</button>
      <span className="sub">只批 Agent 建议通过的；其余逐条看</span>
      {error && <span className="err" role="alert">{error}</span>}
    </div>
  );
}

// 裁决视图（总成 6.0 第 5 条，六期 G3）：两家模型结论冲突时，两方意见并排，选一个 + 一句理由。
// 以“通过”一方为准 = 采纳发布；以“存疑”一方为准 = 退回。理由只进审核记录（审计记哈希）。
export function dualOf(v) {
  for (const r of [...(v?.reviews || [])].reverse()) {
    const d = r.findings?.dual;
    if (d?.conflict) return d;
  }
  return null;
}

function Side({ s, name, picked, onPick }) {
  return (
    <section className="pnl pad col g6" aria-label={`${name}意见`}>
      <div className="sb"><span className="cap">{name} · {s.model || "模型"}{s.family ? `（${s.family}）` : ""}</span>
        <span className={`u-chip ${s.passed ? "c-g" : "c-a"}`}>{s.passed ? "通过" : "存疑"}</span></div>
      {s.conclusion && <div className="sub">结论：{s.conclusion}</div>}
      <button type="button" className={`u-btn sm${picked ? " on" : ""}`} aria-pressed={picked} onClick={onPick}>以{name}为准</button>
    </section>
  );
}

export function ArbitrateView({ refId, onAllDone }) {
  const load = useCallback(() => api.kbVersion(refId), [refId]);
  const { data, error, run } = useLoad(load);
  const [pick, setPick] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  if (error) return <Fail error={error} onRetry={run} />;
  if (data === null) return <Loading />;
  const d = dualOf(data);
  if (!d || data.status !== "in_review") return <EmptyState title="这张裁决卡已处理或已不在待办里">回我的任务看其他待办。</EmptyState>;
  const sides = [["first", "甲方"], ["second", "乙方"]];
  async function submit() {
    setBusy(true);
    setErr("");
    try {
      await api.kbReview(data.id, "content", d[pick].passed ? "approve" : "reject", `裁决：以${pick === "first" ? "甲方" : "乙方"}为准。${reason.trim()}`);
      onAllDone();
    } catch (e) {
      setErr(e.message);
      setBusy(false);
    }
  }
  return (
    <section className="pnl pad g8" aria-label="裁决视图">
      <div className="sb"><h2 className="h2">{data.title}</h2><span className="mono sub">{data.doc_id} v{data.version}</span></div>
      {data.summary && <div>{data.summary}</div>}
      <Source v={data} />
      {data.body && <details><summary className="sub">看正文</summary><pre className="inp">{data.body}</pre></details>}
      <div className="grid2">
        {sides.map(([k, name]) => <Side key={k} s={d[k] || {}} name={name} picked={pick === k} onPick={() => setPick(k)} />)}
      </div>
      {d.checks_diff?.length > 0 && <div className="sub">分歧在：{d.checks_diff.map((k) => CHECK_LABEL[k] || k).join("、")}</div>}
      <textarea className="inp" rows={2} maxLength={500} aria-label="裁决理由" value={reason}
        placeholder="一句理由（必填，勿写客户原文）" onChange={(e) => setReason(e.target.value)} />
      <div className="row g6">
        <button type="button" className="u-btn pri sm" disabled={busy || !pick || reason.trim().length < 2} onClick={submit}>
          {!pick ? "先选以哪一方为准" : d[pick].passed ? "裁决：采纳发布" : "裁决：退回"}</button>
      </div>
      {err && <div className="err" role="alert">{err}</div>}
    </section>
  );
}

// 批次合并卡（同一入库批次聚成一张）：在卡里逐条审，全部办完回我的任务
export function BatchView({ kind, batch, onAllDone }) {
  const load = useCallback(() => (BATCH_LOAD[kind] ? BATCH_LOAD[kind](batch) : Promise.resolve([])), [kind, batch]);
  const { data, error, run } = useLoad(load);
  const [done, setDone] = useState(() => new Set());
  const left = useRef(null);
  if (!BATCH_LOAD[kind]) return <EmptyState title="没有这类批次卡">请从我的任务的卡片进入。</EmptyState>;
  if (error) return <Fail error={error} onRetry={run} />;
  if (data === null) return <Loading />;
  const rest = data.filter((r) => !done.has(r.id));
  left.current = left.current ?? new Set(rest.map((r) => r.id));
  const finish = (id) => {
    left.current.delete(id);
    setDone((s) => new Set(s).add(id));
    if (!left.current.size) onAllDone();
  };
  if (!rest.length) return <EmptyState title="这一批已处理或已不在待办里">回我的任务看其他待办。</EmptyState>;
  return (
    <section className="pnl pad g8" aria-label={`批次 ${batch}`}>
      <div className="sb"><h2 className="h2">批次 <span className="mono">{batch}</span></h2><span className="sub">还剩 {rest.length} 条</span></div>
      {kind === "sample" && <AgreeAgent rows={rest} onDone={finish} />}
      <ul className="lst">{rest.map((r) => <BatchRow key={r.id} row={r} kind={kind} onDone={finish} />)}</ul>
    </section>
  );
}

// 卡住任务（交付链延迟，项目经理）：卡里看卡在哪一步，停止这次运行或暂停项目；重跑在项目交付管理页发起。
// 权限由后端把关（非项目经理 403、非成员 404），这里不再按全局角色拦。
export function StuckView({ refId, project, onAllDone }) {
  const load = useCallback(() => api.run(project, refId), [project, refId]);
  const { data, error, run } = useLoad(load);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  async function act(fn) {
    setBusy(true);
    setErr("");
    try {
      await fn();
      onAllDone();
    } catch (e) {
      setErr(e.message);
      setBusy(false);
    }
  }
  if (error) return <Fail error={error} onRetry={run} />;
  if (data === null) return <Loading />;
  const live = ["queued", "running", "waiting"].includes(data.status);
  return (
    <section className="pnl pad g8" aria-label="卡住任务">
      <div className="sb"><h2 className="h2">{project} · 交付链运行 #{data.id}</h2><span className="sub">{RUN_STATUS[data.status]?.label || data.status}</span></div>
      <ol className="lst" aria-label="各步状态">
        {(data.steps || []).map((s) => (
          <li key={s.step}>{s.name} <span className="sub">· {RUN_STATUS[s.status]?.label || s.status}</span></li>
        ))}
      </ol>
      {data.error && <div className="sub">出错摘要：{data.error}</div>}
      <div className="sub">已完成的步骤不受影响；停止后可在项目交付管理页重新发起。</div>
      <textarea className="inp" rows={2} maxLength={500} aria-label="暂停理由" value={reason}
        placeholder="暂停理由（暂停项目时必填，勿写客户原文）" onChange={(e) => setReason(e.target.value)} />
      <div className="row g6">
        {live && <button type="button" className="u-btn pri sm" disabled={busy} onClick={() => act(() => api.cancelRun(project, refId))}>停止这次运行</button>}
        <button type="button" className="u-btn sm" disabled={busy || reason.trim().length < 2}
          onClick={() => act(() => api.pauseProject(project, reason.trim()))}>暂停项目</button>
        <Link className="u-btn sm" to={`/project/${encodeURIComponent(project)}/docs`}>去交付管理</Link>
      </div>
      {err && <div className="err" role="alert">{err}</div>}
    </section>
  );
}

// 修改设置（网关排队，系统管理员）：卡上带排队情况，卡里改模型绑定；理由必填，敏感项进负责人审批，批准前旧值继续生效。
// 排队告警门槛 LLM_QUEUE_ALERT 在部署机 .env，不在页面改。
export function SettingView({ can, onAllDone }) {
  const load = useCallback(() => Promise.all([
    api.myTasks().then((d) => (d.tasks || []).find((t) => t.kind === "gateway_queue") || false),
    can ? api.configRegistry().then((r) => ((r.layers || []).find((l) => l.key === "runtime")?.items || [])
      .filter((i) => i.key.startsWith("llm_model_"))) : Promise.resolve([]),
  ]), [can]);
  const { data, error, run } = useLoad(load);
  const [key, setKey] = useState("");
  const [value, setValue] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [notice, setNotice] = useState("");
  if (error) return <Fail error={error} onRetry={run} />;
  if (data === null) return <Loading />;
  const [card, items] = data;
  const item = items.find((i) => i.key === key) || items[0];
  async function submit() {
    setBusy(true);
    setErr("");
    try {
      const r = await api.runtimeChange(reason.trim(), { [item.key]: value.trim() });
      if (r?.status === "pending") setNotice("已提交，含敏感项，已生成负责人审批卡，批准前旧值继续生效");
      else onAllDone();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="pnl pad g8" aria-label="修改设置">
      <div className="sb"><h2 className="h2">{card ? card.title : "网关排队已恢复正常"}</h2>{card && <span className="sub">{card.situation}</span>}</div>
      <div className="sub">排队告警门槛在部署机配置（LLM_QUEUE_ALERT），这里只改模型绑定。</div>
      {!can ? <span className="sub">只读：设置由系统管理员修改。</span> : !item ? <EmptyState title="没有可改的模型绑定">请在平台设置的运行层配置里查看。</EmptyState> : (
        <div className="col g6">
          <div className="row g6">
            <select className="inp" aria-label="设置项" value={item.key} onChange={(e) => setKey(e.target.value)}>
              {items.map((i) => <option key={i.key} value={i.key}>{i.label}</option>)}
            </select>
            <input className="inp" aria-label="新值" value={value} placeholder={`当前 ${item.value || "未设"}`}
              onChange={(e) => setValue(e.target.value)} />
          </div>
          <textarea className="inp" rows={2} maxLength={500} aria-label="理由" value={reason}
            placeholder="理由（必填，审计只记哈希）" onChange={(e) => setReason(e.target.value)} />
          <div className="row g6">
            <button type="button" className="u-btn pri sm" disabled={busy || !value.trim() || reason.trim().length < 2} onClick={submit}>提交</button>
          </div>
          {notice && <div className="sub" role="status">{notice}</div>}
          {err && <div className="err" role="alert">{err}</div>}
        </div>
      )}
    </section>
  );
}

// 确认低置信标签（待挂载池汇总卡，#1234 K2 ②）：规则挂不上、Agent 只给中低置信候选的条目，逐条选控制项挂上，池空即收卡。
// 知识管理员看全部，知识专家只看本专业（后端按专长过滤）；挂上按人工写的算，换版重挂不动。
export function LowView({ onAllDone }) {
  const { data, error, run } = useLoad(api.kbLinkPool);
  const [linked, setLinked] = useState(0);
  const done = () => { setLinked((n) => n + 1); run(); };
  useEffect(() => { if (linked && data && !data.entries.length) onAllDone(); }, [linked, data, onAllDone]);
  if (error) return <Fail error={error} onRetry={run} />;
  if (data === null) return <Loading />;
  if (!data.entries.length) return <EmptyState title="这张卡已处理或已不在待办里">待挂载池里没有等你确认的条目。</EmptyState>;
  return (
    <section className="pnl pad g8" aria-label="确认低置信标签">
      <div className="sub">待挂载 {data.pool.count} 条{data.pool.oldest ? ` · 最早 ${data.pool.oldest.slice(5, 10)} 进池` : ""}；Agent 只给了中低置信候选，选一个控制项挂上，挂上即出池。</div>
      <div className="tbl-wrap">
        <table className="tbl" aria-label="待挂载池">
          <thead><tr><th>产品</th><th>条目</th><th>挂到控制项</th><th /></tr></thead>
          <tbody>{data.entries.map((e) => <PoolEntry key={e.version_id} e={e} onDone={done} />)}</tbody>
        </table>
      </div>
    </section>
  );
}
