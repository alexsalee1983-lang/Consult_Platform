import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api.js";
import { hasRole, useAuth } from "../auth.jsx";
import { Loading } from "../components/common.jsx";
import { PageHeader } from "../components/kit.jsx";
import { Chip, EMPTY_META, fmtDate, MetaForm, useKbMeta, VERSION_STATUS } from "../components/kb.jsx";
import ManualDownload from "../components/ManualDownload.jsx";
import SourceConfirm from "../components/SourceConfirm.jsx";
import KbFlags from "../components/KbFlags.jsx";
import { askConfirm } from "../components/ConfirmDialog.jsx";
import { EmptyState } from "../components/kit.jsx";
import { useDoneBack } from "../components/FromBack.jsx";
import { conflictFields, conflictHint, isConflict } from "../editConflict.js";

const PAGE = 100;
const TABS = [
  ["queue", "待审"], ["recheck", "待复审"], ["sample", "抽检"], ["draft", "我的草稿"], ["rejected", "已退回"], ["published", "已发布"], ["confirm", "来源确认"], ["manual", "需人工下载"],
];
const ROLE_LABEL = { content: "内容", compliance: "合规", platform: "平台核验", sample: "抽检", agent: "知识审核 Agent", sample_agent: "Agent 抽检" };
const DECISION = { approve: ["c-g", "采纳"], reject: ["c-r", "退回"], flag: ["c-a", "存疑"] };
const AUTO_LABEL = { platform: "平台核验发布", agent: "Agent 审核后发布" };
const CHECK_LABEL = { faithful: "忠于原文", no_addition: "不添加要求", citation_fit: "引用对得上", boundary: "资质边界",
  confidential: "无客户与机密信息", no_conflict: "不重复、不冲突", applicability: "适用条件清楚" };

export function Findings({ f }) {
  const failed = Object.entries(f.checks || {}).filter(([, c]) => !c.pass);
  if (!failed.length && !(f.issues || []).length) return null;
  return (
    <ul className="lst" aria-label="Agent 标出的问题">
      {failed.map(([k, c]) => <li key={k} className="sub">未过：{CHECK_LABEL[k] || k} · {c.reason}</li>)}
      {(f.issues || []).map((x, i) => (
        <li key={`i${i}`} className="sub"><span className={`u-chip ${x.severity === "建议" ? "c-c" : "c-r"}`}>{x.severity}</span> {x.location}：{x.problem}{x.suggestion ? ` → ${x.suggestion}` : ""}</li>
      ))}
    </ul>
  );
}
const RECHECK_STATE = { pending: ["c-a", "待复查（使用反馈）"], passed: ["c-g", "复查通过"], failed: ["c-r", "复查不通过"] };
const SAMPLE_STATE = { pending: ["c-a", "待抽检"], passed: ["c-g", "抽检通过"], failed: ["c-r", "抽检不通过"] };

export function SampleActions({ v, onDone }) {
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function act(decision) {
    setBusy(true);
    setError("");
    try {
      await api.kbSample(v.id, decision, comment);
      setComment("");
      await onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="col g8">
      <div className="sub">对照原件核对条号、条文是否逐字一致，以及文号、现行状态是否与原件相符。</div>
      <textarea aria-label="核对意见" rows={2} placeholder="不通过时写明问题：哪一条、哪里与原件不一致" value={comment}
        onChange={(e) => setComment(e.target.value)} />
      <div className="row">
        <button type="button" className="u-btn pri" disabled={busy} onClick={() => act("pass")}>抽检通过</button>
        <button type="button" className="u-btn" disabled={busy} onClick={() => act("fail")}>不通过</button>
      </div>
      {error && <div className="err" role="alert">{error}</div>}
    </div>
  );
}

function Diff({ lines }) {
  const body = lines.filter((l) => !l.startsWith("---") && !l.startsWith("+++"));
  const plus = body.filter((l) => l.startsWith("+")).length;
  const minus = body.filter((l) => l.startsWith("-")).length;
  return (
    <section className="diff" aria-label="版本差异">
      <div className="sb diff-h"><span className="cap">与现行版本的差异</span><span className="sub">+{plus} −{minus}</span></div>
      <div className="mono diff-b">
        {body.map((l, i) => (
          <div key={i} className={l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : l.startsWith("@@") ? "hunk" : "ctx"}>
            {l.startsWith("@@") ? "· · ·" : l}
          </div>
        ))}
      </div>
    </section>
  );
}

const DRAFT_LABELS = { title: "标题", summary: "摘要", applicability: "适用条件", change_note: "差异说明", body: "正文" };

function EditDraft({ v, onSaved, onSubmitted }) {
  const [f, setF] = useState({ title: v.title, summary: v.summary, applicability: v.applicability,
    change_note: v.change_note, body: v.body });
  const [rev, setRev] = useState(v.rev ?? 0);        // A199：基于哪次修改，保存时带回
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [latest, setLatest] = useState(null);       // A199：冲突时他人保存的最新稿
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));

  async function run(fn, after = onSaved) {
    setBusy(true);
    setError("");
    try {
      await fn();
      setLatest(null);
      await after();
    } catch (e) {
      if (isConflict(e)) {
        const cur = await api.kbVersion(v.id).catch(() => null);
        setLatest(cur);
        setError(`${e.message}${cur ? `。${conflictHint(conflictFields(f, cur, DRAFT_LABELS))}` : ""}`);
      } else setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="pnl pad" aria-label="修改草稿">
      <h2 className="h2">修改草稿</h2>
      <label className="field"><span>标题</span><input value={f.title} maxLength={200} onChange={set("title")} /></label>
      <label className="field"><span>摘要</span><input value={f.summary} maxLength={1000} onChange={set("summary")} /></label>
      <label className="field"><span>适用条件</span><input value={f.applicability} maxLength={500} onChange={set("applicability")} /></label>
      <label className="field"><span>与上一版的差异说明</span><input value={f.change_note} maxLength={1000} onChange={set("change_note")} /></label>
      <label className="field"><span>正文（Markdown，用 ## 分章节）</span>
        <textarea className="inp" rows={14} value={f.body} onChange={set("body")} />
      </label>
      {error && <div className="err" role="alert">{error}</div>}
      {latest && (
        <details className="pnl pad" open>
          <summary>最新稿（他人保存，第 {latest.rev} 次修改）</summary>
          {conflictFields(f, latest, DRAFT_LABELS).map((name) => {
            const k = Object.keys(DRAFT_LABELS).find((x) => DRAFT_LABELS[x] === name);
            return <div key={k} className="field"><span>{name}</span><pre className="inp">{latest[k]}</pre></div>;
          })}
          <button type="button" className="u-btn" disabled={busy}
            onClick={() => run(async () => { const r = await api.kbEditVersion(v.id, { ...f, base_rev: latest.rev }); setRev(r.rev); })}>
            以最新稿为基础保存（用我表单里的内容）</button>
        </details>
      )}
      <div className="row">
        <button type="button" className="u-btn" disabled={busy}
          onClick={() => run(async () => { const r = await api.kbEditVersion(v.id, { ...f, base_rev: rev }); setRev(r.rev); })}>保存</button>
        <button type="button" className="u-btn pri" disabled={busy}
          onClick={() => run(async () => { await api.kbEditVersion(v.id, { ...f, base_rev: rev }); await api.kbSubmit(v.id); }, onSubmitted || onSaved)}>保存并提交审核</button>
      </div>
    </section>
  );
}

export function ReviewActions({ v, onDone }) {
  const { user } = useAuth();
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const need = v.required_roles?.length ? v.required_roles : ["content", "compliance"];
  const roles = [["content", "knowledge_expert", need.length === 1 ? "拍板（内容审核）" : "内容审核"], ["compliance", "knowledge_admin", "合规审核"]]
    .filter(([role, r]) => need.includes(role) && hasRole(user, r));
  const mine = [v.created_by, v.submitted_by].includes(user?.username) && !v.self_review_allowed;
  const done = new Set(v.reviews.filter((r) => r.decision === "approve").map((r) => r.review_role));

  async function act(role, decision) {
    if (decision === "reject" && !comment.trim()) { setError("退回须写理由：哪里不对、要怎么改"); return; }
    if (decision === "reject" && !(await askConfirm({ title: "确认退回？", risk: "退回后这个版本不能再改，需要建新版本重新提交。" }))) return;
    setBusy(true);
    setError("");
    try {
      await api.kbReview(v.id, role, decision, comment);
      await onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  if (mine) return <div className="sub">这是你创建或提交的版本，需由其他人审核。</div>;
  return (
    <div className="col g8">
      <label className="field"><span>审核意见（退回必填理由）</span>
        <input value={comment} maxLength={1000} onChange={(e) => setComment(e.target.value)} />
      </label>
      {roles.map(([role, , label]) => (
        <div key={role} className="row">
          <span className="sub w-64">{label}</span>
          {done.has(role) ? <span className="u-chip c-g">已有人通过</span> : (
            <>
              <button type="button" className="u-btn" disabled={busy} onClick={() => act(role, "approve")}>采纳</button>
              <button type="button" className="u-btn" disabled={busy} onClick={() => act(role, "reject")}>退回</button>
            </>
          )}
        </div>
      ))}
      {roles.length === 0 && <EmptyState title="你没有审核角色">需要审核权限请找知识管理员。</EmptyState>}
      {error && <div className="err" role="alert">{error}</div>}
    </div>
  );
}

function PublishedActions({ v, onDone }) {
  const { user } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function act(fn) {
    setBusy(true);
    setError("");
    try {
      await fn();
      await onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="row wrap">
      <button type="button" className="u-btn" disabled={busy}
        onClick={() => act(() => api.kbRevise(v.doc_id, { content: { title: v.title, source_type: v.source_type, source_detail: v.source_detail } }))}>修订（建新版本）</button>
      {hasRole(user, "knowledge_expert") && (
        <button type="button" className="u-btn" disabled={busy} onClick={() => act(() => api.kbReconfirm(v.doc_id))}>复审确认仍有效</button>
      )}
      {hasRole(user, "knowledge_admin") && (
        <button type="button" className="u-btn" disabled={busy}
          onClick={async () => { const r = await askConfirm({ title: "下线这份知识？", risk: "下线后检索不再命中，Agent 不再引用。", reason: "下线原因" }); if (r) act(() => api.kbRetire(v.doc_id, r)); }}>下线</button>
      )}
      {error && <div className="err" role="alert">{error}</div>}
    </div>
  );
}

function NewPublicItem({ onCreated, onCancel }) {
  const meta = useKbMeta();
  const [m, setM] = useState(EMPTY_META);
  const [c, setC] = useState({ title: "", body: "", source_detail: "", ref_document: "", ref_version: "", ref_status: "current" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setC((x) => ({ ...x, [k]: e.target.value }));

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const content = { title: c.title, body: c.body, source_type: "public", source_detail: c.source_detail };
      if (m.layer === "L4") Object.assign(content, { ref_document: c.ref_document, ref_version: c.ref_version, ref_status: c.ref_status });
      onCreated(await api.kbCreateItem({ meta: m, content }));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="pnl pad" aria-label="新建公开资料条目">
      <h2 className="h2">新建公开资料条目</h2>
      <div className="sub">只适用于公开标准、法规、行业资料的整理。项目沉淀、专家萃取、内部制度改造请先在投料箱投料、通过去标识。</div>
      <form onSubmit={submit} className="col g10">
        <label className="field"><span>标题 *</span><input value={c.title} maxLength={200} onChange={set("title")} required /></label>
        <MetaForm value={m} onChange={setM} />
        <label className="field"><span>来源说明（标准编号、文件名）</span><input value={c.source_detail} maxLength={300} onChange={set("source_detail")} /></label>
        {m.layer === "L4" && meta && (
          <div className="form-grid">
            <label className="field"><span>依据文件名 *</span><input value={c.ref_document} onChange={set("ref_document")} placeholder="GB/T 22239" /></label>
            <label className="field"><span>版本号 *</span><input value={c.ref_version} onChange={set("ref_version")} placeholder="2019" /></label>
            <label className="field"><span>生效状态 *</span>
              <select value={c.ref_status} onChange={set("ref_status")}>
                {Object.entries(meta.ref_statuses).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </label>
          </div>
        )}
        <label className="field"><span>正文 *（Markdown，用 ## 分章节；依据类用条款号作章节标题，如“## 8.1.5 集中管控”）</span>
          <textarea className="inp" rows={12} value={c.body} onChange={set("body")} required />
        </label>
        {error && <div className="err" role="alert">{error}</div>}
        <div className="row">
          <button className="u-btn pri" type="submit" disabled={busy || !c.title.trim() || !c.body.trim()}>{busy ? "创建中……" : "建草稿"}</button>
          <button className="u-btn" type="button" onClick={onCancel}>取消</button>
        </div>
      </form>
    </section>
  );
}

// #697：发布影响显示当前引用此条目的项目、交付件、章节数（只有计数，不含项目代号和内容）
export function ImpactPanel({ docId }) {
  const [u, setU] = useState(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    if (!docId) return;
    setU(null); setErr("");
    api.kbItemUsage(docId).then(setU, (e) => setErr(e.message));
  }, [docId]);
  return (
    <section className="pnl pad" aria-label="发布影响">
      <div className="cap">发布影响</div>
      {err ? <div className="sub">引用情况暂时取不到：{err}</div>
        : !u ? <div className="sub">读取中…</div>
        : u.sections === 0 ? <div className="sub">{/* 影响说明，非空态 */}目前没有交付件引用此条目，发布或修订不影响在做的交付件。</div>
        : <div className="sub">目前有 {u.projects} 个项目、{u.deliverables} 份交付件的 {u.sections} 个章节引用此条目；发布新版本或下线后，这些章节的项目顾问会收到复核提醒。</div>}
    </section>
  );
}

export default function KbReview() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  // 六期 A97 续（#916，总成 2.2 / 54-v4）：从任务卡带 version 进来就是这一张卡的工作页，办完回我的任务（重算收卡）
  const [single] = useState(() => Boolean(params.get("version")));
  const done = useDoneBack();   // 六期 A186：办完 replace 回来源
  const backToTasks = () => done();
  const urlTab = params.get("tab");
  const [tab, setTab] = useState(TABS.some(([k]) => k === urlTab) ? urlTab : params.get("version") ? "draft" : "queue");
  const [total, setTotal] = useState(null);
  const [list, setList] = useState([]);
  const [batch, setBatch] = useState(params.get("batch") || "");   // 五期 A93：我的任务聚合卡带来的批次筛选
  const [selected, setSelected] = useState(params.get("version") ? Number(params.get("version")) : null);
  const [v, setV] = useState(null);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const [stats, setStats] = useState(null);

  const [more, setMore] = useState(false);
  const loadList = useCallback(async (append = false) => {
    setError("");
    if (single || tab === "confirm" || tab === "manual") return;
    const offset = append ? list.length : 0;
    const page = { limit: PAGE, offset, ...(batch ? { batch } : {}) };
    const merge = (rows) => { setList(append ? [...list, ...rows] : rows); return rows.length === PAGE; };
    try {
      setTotal(null);
      if (tab === "queue" || tab === "recheck") {
        const r = await (tab === "queue" ? api.kbQueue(page) : api.kbRecheckQueue(page));
        merge(r.items); setTotal(r.total); setMore(offset + r.items.length < r.total);
      } else if (tab === "sample") { const s = await api.kbSamples(batch ? { batch } : {}); setStats(s); setList(s.items); setMore(false); }
      else if (tab === "published") setMore(merge(await api.kbVersions({ status: "published", ...page })));
      else setMore(merge(await api.kbVersions({ status: tab, mine: true, ...page })));
    } catch (e) {
      setError(e.message);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab, list.length, batch]);
  const loadV = useCallback(async (id) => {
    if (!id) { setV(null); return; }
    try {
      setV(await api.kbVersion(id));
    } catch (e) {
      setError(e.message);
    }
  }, []);

  useEffect(() => { loadList(); // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab, batch]);
  useEffect(() => { loadV(selected); }, [selected, loadV]);

  const tabBar = (
    <div className="u-tabs" role="tablist">
      {TABS.map(([k, l]) => (
        <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "on" : undefined}
          onClick={() => { setTab(k); setParams({}); }}>{l}</button>
      ))}
    </div>
  );
  const select = (id) => { setSelected(id); setCreating(false); setParams(id ? { version: String(id) } : {}); };
  const refresh = async () => { await loadList(); await loadV(selected); };

  const detail = v && (
    <section className="pnl" aria-label="版本详情">
      <div className="vhead">
        <div className="row"><span className="mono sub">{v.doc_id} · v{v.version}</span><Chip map={VERSION_STATUS} value={v.status} /></div>
        <h2 className="vh-t">{v.title}</h2>
        <div className="row wrap g6">
          <span className="u-chip c-c">来源：{{ public: "公开资料", expert: "专家萃取", project: "项目沉淀", internal: "内部制度改造" }[v.source_type] || v.source_type}</span>
          <span className="u-chip c-n">去标识：{{ passed: "已通过", not_needed: "无需", virtual: "虚拟基线免去标识", pending: "未完成" }[v.deid_status] || v.deid_status}</span>
          {v.applicability && <span className="u-chip c-n">适用：{v.applicability}</span>}
          {v.ref_document && <span className="u-chip c-c">依据：{v.ref_document} {v.ref_version}</span>}
          {v.review_date && <span className="u-chip c-n">复审 {v.review_date}</span>}
          {v.single_review && <span className="u-chip c-a">单人发布 · 待补复审</span>}
          {AUTO_LABEL[v.auto_review] && <span className="u-chip c-c">{AUTO_LABEL[v.auto_review]}</span>}
          {SAMPLE_STATE[v.sample_state] && <span className={`u-chip ${SAMPLE_STATE[v.sample_state][0]}`}>{SAMPLE_STATE[v.sample_state][1]}</span>}
          {RECHECK_STATE[v.recheck_state] && <span className={`u-chip ${RECHECK_STATE[v.recheck_state][0]}`}>{RECHECK_STATE[v.recheck_state][1]}</span>}
        </div>
        <KbFlags key={v.id} docId={v.doc_id} versionId={v.id} singleSource={v.single_source}
          canCorroborate={hasRole(user, "knowledge_expert")} onChanged={refresh} />
        {v.recheck_reason && <div className="sub">{v.recheck_reason}。请按七项清单复查：通过清除标记；不通过写明问题，改出新版本或下线后移出队列。</div>}
      </div>
      <div className="pad g14">
        {v.summary && <p className="vh-p">{v.summary}</p>}
        {v.change_note && <div className="sub">修订说明：{v.change_note}</div>}
        {v.diff.length > 0 && <Diff lines={v.diff} />}
        <details open={v.diff.length === 0}>
          <summary className="cap ptr">正文</summary>
          <div className="preview pre">{v.body}</div>
        </details>
      </div>
    </section>
  );
  const side = (done) => (
    <>
      <section className="pnl pad" aria-label="审核">
        <h2 className="h2">审核</h2>
        <ul className="lst">
          {v.reviews.map((r, i) => (
            <li key={i} className="sb">
              <span>{r.reviewer}<span className="sub">（{ROLE_LABEL[r.review_role] || r.review_role}）</span>
                {r.comment && <div className="sub">{r.comment}</div>}
                {r.review_role === "agent" && r.findings && <Findings f={r.findings} />}</span>
              <span className={`u-chip ${(DECISION[r.decision] || DECISION.reject)[0]}`}>{(DECISION[r.decision] || DECISION.reject)[1]}</span>
            </li>
          ))}
          {v.reviews.length === 0 && <li><EmptyState title="还没有审核记录">在下方写意见，选“采纳”或“退回”。</EmptyState></li>}
        </ul>
        {v.auto_review === "platform" ? <div className="sub">依据原文：平台核验官方来源、原件哈希、文号和切分后自动发布，按比例抽检</div> : v.auto_review === "agent" ? <div className="sub">程序规则和知识审核 Agent 逐项检查通过后自动发布，按比例抽检</div> : v.required_roles?.length === 1 ? <div className="sub">项目沉淀、专家经验、内部制度改造：合规已在去标识确认时完成；知识审核 Agent 先审、只出意见，一位知识专家（不能是作者）拍板发布</div> : <div className="sub">内容、合规两项审核 · 已通过 {new Set(v.reviews.filter((r) => r.decision === "approve" && ["content", "compliance"].includes(r.review_role)).map((r) => r.review_role)).size} / 2 项{v.self_review_allowed && v.status === "in_review" ? " · 公开资料可单人发布（发布后待补复审）" : ""}</div>}
        {v.status === "published" && ((AUTO_LABEL[v.auto_review] && !["passed", "failed"].includes(v.sample_state)) || v.recheck_state === "pending") && hasRole(user, "knowledge_expert") && <SampleActions v={v} onDone={done} />}
        {v.status === "in_review" && <ReviewActions v={v} onDone={done} />}
        {v.status === "published" && <PublishedActions v={v} onDone={refresh} />}
      </section>
      {(v.citations || []).length > 0 && (
        <section className="pnl pad" aria-label="引用核对">
          <div className="sb"><span className="cap">引用核对（对照依据原文）</span>
            <span className="sub">待核 {v.citations.filter((c) => !c.found).length} / {v.citations.length}</span></div>
          <ul className="lst">
            {v.citations.map((c, i) => (
              <li key={i} className="col g4">
                <div className="sb">
                  <span>{c.document} <span className="mono">{c.clause}</span></span>
                  {!c.found ? <span className="u-chip c-a">待核</span>
                    : c.ref_status === "current" ? <span className="u-chip c-g">原文已核对</span>
                      : <span className="u-chip c-a">{{ upcoming: "即将实施", repealed: "已废止", superseded: "已被替代" }[c.ref_status] || c.ref_status}</span>}
                </div>
                {c.found && !c.catalog && <div className="preview mh-140">{c.excerpt}</div>}
                {c.found && c.catalog && <div className="sub">条款目录（标准原文不入库，请查阅原件）· {c.src_doc_id}</div>}
                {!c.found && <div className="sub">{/* 核对结果，非空态 */}库里没有对应的依据原文或条款目录：先切条入库原文，或改正引用</div>}
              </li>
            ))}
          </ul>
        </section>
      )}
      <section className="pnl pad" aria-label="相似条目">
        <div className="cap">相似的已发布条目（可能重复或冲突）</div>
        <ul className="lst">
          {v.similar.map((s) => <li key={s.doc_id}><span className="mono sub">{s.doc_id}</span> {s.title}</li>)}
          {v.similar.length === 0 && <li className="sub">没有发现</li>}
        </ul>
      </section>
      <ImpactPanel docId={v.doc_id} />
    </>
  );

  if (single) {
    return (
      <div className="col g12">
        <PageHeader cap={<><Link to="/my-tasks">我的任务</Link> / 知识审批</>} title={v ? v.title : "知识审批"} />
        {error && <section className="pnl pad err" role="alert">{error}<Link className="u-btn sm" to="/my-tasks">回我的任务</Link></section>}
        {!v && !error && <Loading />}
        {v && (
          <div className="grid-side w320 g14 ai-s">
            <div className="col g14 mw0">
              {detail}
              {v.status === "draft" && <EditDraft key={v.id} v={v} onSaved={refresh} onSubmitted={backToTasks} />}
            </div>
            <div className="col g12 mw0">{side(backToTasks)}</div>
          </div>
        )}
      </div>
    );
  }
  return (
    <>
      <PageHeader cap="知识中心 · 知识专家、知识管理员" title="知识审核" desc="知识审核 Agent 先审，人只处理例外：知识专家看内容，知识管理员看合规">
        <button type="button" className="u-btn pri" onClick={() => { setCreating(true); setSelected(null); }}>＋ 新建公开资料条目</button>
      </PageHeader>
      {(tab === "confirm" || tab === "manual") && (
        <div className="col g12">
          <section className="pnl pad" aria-label="版本列表">{tabBar}</section>
          {tab === "confirm" ? <SourceConfirm /> : <ManualDownload />}
        </div>
      )}
      {tab !== "confirm" && tab !== "manual" && <div className="kb3">
        <section className="pnl pad" aria-label="版本列表">
          {tabBar}
          {error && <div className="err">{error}</div>}
          {batch && (tab === "queue" || tab === "recheck" || tab === "sample") && (
            <div className="sub">只看批次 <span className="mono">{batch}</span>{" "}
              <button type="button" className="u-btn sm" onClick={() => setBatch("")}>看全部</button></div>
          )}
          {tab === "sample" && stats && (
            <div className={stats.suspended || !stats.enabled ? "err" : "sub"}>
              平台核验自动发布的依据原文按比例抽检 · 最近 {stats.checked} 次不通过 {stats.failed} 次
              {stats.suspended ? `，超过 ${Math.round(stats.fail_max * 100)}%：自动发布已暂停，新入库的转人工审核` : ""}
              {!stats.enabled ? " · 自动发布已关闭" : ""}
            </div>
          )}
          {tab === "sample" && stats?.agent && (
            <div className={stats.agent.suspended || !stats.agent.enabled ? "err" : "sub"}>
              知识审核 Agent 自动发布的解读、映射等按比例抽检 · 最近 {stats.agent.checked} 次不通过 {stats.agent.failed} 次
              {stats.agent.suspended ? `，超过 ${Math.round(stats.agent.fail_max * 100)}%：自动发布已暂停，转人工审核` : ""}
              {!stats.agent.enabled ? " · 自动发布已关闭" : ""}
            </div>
          )}
          {total != null && <div className="sub">共 {total} 条，已显示 {list.length} 条</div>}
          <ul className="pick">
            {list.map((x) => (
              <li key={x.id}>
                <button type="button" className={selected === x.id ? "on" : undefined} onClick={() => select(x.id)}>
                  <span className="sb"><span className="t">{x.title}</span><Chip map={VERSION_STATUS} value={x.status} /></span>
                  <span className="sub mono">{x.doc_id} · v{x.version}</span>
                  <span className="sub">{x.submitted_by || x.created_by} · {fmtDate(x.created_at)}</span>
                </button>
              </li>
            ))}
            {more && <li><button type="button" className="u-btn" onClick={() => loadList(true)}>加载更多</button></li>}
            {list.length === 0 && <li className="sub">没有{TABS.find(([k]) => k === tab)[1]}的版本</li>}
          </ul>
        </section>

        <div className="col g14 mw0">
          {creating && <NewPublicItem onCancel={() => setCreating(false)} onCreated={(nv) => { setTab("draft"); select(nv.id); loadList(); }} />}
          {!creating && !v && <section className="pnl pad sub">选择左边的一个版本查看详情。</section>}
          {!creating && v && detail}
          {!creating && v?.status === "draft" && <EditDraft key={v.id} v={v} onSaved={refresh} />}
        </div>

        <div className="col g12 mw0">
          {v && !creating && side(refresh)}
          {!v && !creating && hasRole(user, "knowledge_admin") && <section className="pnl pad sub">知识管理员审合规；知识专家审内容。两人都采纳后自动发布。</section>}
        </div>
      </div>}
    </>
  );
}
