import { useCallback, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { api } from "../api.js";
import { onChange } from "../push.js";
import { hasRole, isKnowledge, useAuth } from "../auth.jsx";
import BatchUpload from "../components/BatchUpload.jsx";
import { PageHeader } from "../components/kit.jsx";
import { askConfirm } from "../components/ConfirmDialog.jsx";
import {
  Chip, DEID_CATEGORIES, EMPTY_META, fmtDate, fmtSize, MetaForm, UPLOAD_STATUS, useKbMeta,
} from "../components/kb.jsx";
import { EmptyState } from "../components/kit.jsx";
import { CHART_H, Legend, Ring } from "../components/charts.jsx";
import TimePoint from "../components/TimePoint.jsx";
import KbPending from "../components/KbPending.jsx";
import RelLink from "../components/RelLink.jsx";

const ACCEPT = ".docx,.pdf,.xlsx,.pptx,.json,.md,.markdown,.html,.htm,.txt";
const MAX_BYTES = 20 * 1024 * 1024;   // 与后端 parse.MAX_BYTES 一致
const BUSY = new Set(["received", "parsed"]);   // 后台还在处理，定时刷新

// 六期 A96 / #1224（54-v4 投料箱屏）：先拖放区，下面一行只问“来自哪个项目”+ 黄金样例 + 测试期免授权，再是 8 步处理进度。
// 平台上的项目不用投（结项时自动带走），下拉里没有平台项目。
export const STEPS = ["入口检查", "授权", "去标识", "类型与 8 标签", "挂本体", "去重选优", "两家模型审", "发布 / 认可卡"];
// 投料状态落到第几步（之前的步骤算完成）；没有投料时全灰
export function stepOf(u) {
  if (!u) return -1;
  if (u.published) return STEPS.length;
  return { received: 0, failed: 0, parsed: 2, deid_pending: 2, deid_rejected: 2, deid_passed: 6 }[u.status] ?? -1;
}

// issue 1586（v10 投料箱“进展汇总 · 只读”）：环形图取我投的真数，不写死。解析失败与去标识退回都算退回
export function intakeSummary(ups) {
  const published = ups.filter((u) => u.published).length;
  const rejected = ups.filter((u) => !u.published && ["deid_rejected", "failed"].includes(u.status)).length;
  return { total: ups.length, published, busy: ups.length - published - rejected, rejected };
}

function IntakeSummary({ ups }) {
  const s = intakeSummary(ups);
  const parts = [{ label: "已发布", value: s.published, color: "var(--ok)" },
    { label: "处理中", value: s.busy, color: "var(--cyan)" },
    { label: "退回", value: s.rejected, color: "var(--crim)" }];
  return (
    <section className="pnl pad mb8 row g14" aria-label="进展汇总">
      <Ring parts={parts} size={CHART_H.card} center={String(s.total)} label={`我投的 ${s.total} 份`} />
      <div><div className="cap">进展汇总 · 只读</div><Legend parts={parts} />{!s.total && <div className="sub">{/* 环图旁说明，非空态 */}暂无投料份数</div>}</div>
    </section>
  );
}

function Steps({ upload }) {
  const k = stepOf(upload);
  return (
    <>
      <div className="stp" aria-label="处理进度" title={upload ? `${upload.filename} 的处理进度` : undefined}>
        {STEPS.map((s, i) => <div key={s} className={i < k ? "ok" : i === k ? "on" : undefined}>{s}</div>)}
      </div>
      {k >= STEPS.length && (
        <div className="sub" aria-label="处理小结">
          {upload.filename} 已发布{upload.draft_count ? ` · 起草 ${upload.draft_count} 条` : ""}；需要专家认可的已生成认可卡，你不用再做什么
        </div>)}
    </>
  );
}

// 六期 A219：带程序锁定区标记的公司模板转模板候选（不进知识条目）；客户模板由后端 422“已拒收”，队列里原样显示
const doneText = (u) => (u.routed === "template_candidate" ? u.message
  : `编号 #${u.id}，平台正在处理${u.golden_note ? `；${u.golden_note}` : ""}`);

function Uploader({ onDone, gap, onClearGap, current }) {
  const [src, setSrc] = useState("other");   // 54-v4：第一项“平台外项目”在前且默认
  const [code, setCode] = useState("");
  const [golden, setGolden] = useState(false);   // #922 决定 10：可选，只作参考，由平台核对签章页和是否终版
  const needCode = src === "other" && !code.trim();
  const NEED_CODE = "先填客户代号（只填代号，不填客户名称），再点重试；不涉及客户的选“不涉及客户”";
  return (
    <section className="col g10" aria-label="上传资料">
      <BatchUpload accept={ACCEPT} maxBytes={MAX_BYTES} icon="⇣" label="把文件拖到这里，或点一下选择"
        send={(file, onProgress) => (needCode ? Promise.reject(Object.assign(new Error(NEED_CODE), { status: 429 }))
          : api.kbUpload(file, { client: src === "other" ? code.trim() : "", gap: gap?.id, golden }, onProgress))}
        onDone={onDone} doneText={doneText}>
        <span className="sub">模板、制度母版、做法、踩坑、培训课件、投标方案（只收方法结构，不收报价与客户信息）…</span>
      </BatchUpload>
      <div className="pnl pad">
        <div className="row">
          <label className="sub row g6">来自哪个项目
            <select className="inp" value={src} onChange={(e) => setSrc(e.target.value)}>
              <option value="other">平台外项目（填客户代号）</option>
              <option value="none">不涉及客户</option>
            </select>
          </label>
          <input className="inp w120" aria-label="客户代号" value={src === "other" ? code : ""} maxLength={24} placeholder="如 BANK-A"
            disabled={src !== "other"} onChange={(e) => setCode(e.target.value.replace(/[^A-Za-z0-9-]/g, ""))} />
          <label className="row sub g6">
            <input type="checkbox" checked={golden} onChange={(e) => setGolden(e.target.checked)} />
            我觉得可以推荐为黄金样例
          </label>
          <span className="f1" />
          <span className="sub">测试期 · 免授权（只针对公司内部资料）</span>
        </div>
        {gap && (
          <div className="row sub" aria-label="补缺口">已预填：挂到 {gap.label}，拖入文件即可
            <button type="button" className="u-btn sm" onClick={onClearGap}>不补了</button>
          </div>)}
        <Steps upload={current} />
      </div>
    </section>
  );
}

// “现在最缺”：取自对账缺口，最多 3 条；点“补这个”预填挂到哪
function Wanted({ rows, selected, onPick }) {
  return (
    <section className="pnl pad" aria-label="现在最缺">
      <h2 className="h2">现在最缺</h2>
      <div className="sub">取自对账缺口，最多 3 条；点“补这个”预填挂到哪</div>
      {rows.map((w) => (
        <div key={w.id} className="tk sb">
          <span title={w.key || undefined}><b>{w.label}</b>
            <div className="sub">缺{w.need}{w.demand ? ` · ${w.demand} 个项目要用` : ""}</div></span>
          <button type="button" className="u-btn sm" disabled={selected === w.id} onClick={() => onPick(w)}>
            {selected === w.id ? "已选，去投" : "补这个"}</button>
        </div>
      ))}
      {rows.length === 0 && <div className="sub">暂时不缺</div>}
    </section>
  );
}

function TermsEditor({ onRun, busy }) {
  const [rows, setRows] = useState([{ term: "", category: "客户名称" }]);
  const set = (i, k) => (e) => setRows((r) => r.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)));
  const ready = rows.some((r) => r.term.trim());
  return (
    <div className="col g6">
      <div className="sub">规则漏掉的客户简称、系统名、人名，在这里补充后重跑。补充的词只用于这一次替换，不保存、不进审计。</div>
      {rows.map((r, i) => (
        <div key={i} className="row">
          <input aria-label="要替换的词" className="inp f1" value={r.term} maxLength={100} placeholder="要替换的词" onChange={set(i, "term")} />
          <select aria-label="类别" className="inp" value={r.category} onChange={set(i, "category")}>
            {DEID_CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </div>
      ))}
      <div className="row">
        <button type="button" className="u-btn sm" onClick={() => setRows((r) => [...r, { term: "", category: "客户名称" }])}>＋ 再加一个</button>
        <button type="button" className="u-btn sm" disabled={!ready || busy}
          onClick={() => onRun(rows.filter((r) => r.term.trim()).map((r) => ({ term: r.term.trim(), category: r.category })))}>
          {busy ? "重跑中……" : "补充后重跑去标识"}
        </button>
      </div>
    </div>
  );
}

function DeidReport({ upload, report, reload }) {
  const { user } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [comment, setComment] = useState("");
  const pending = report.status === "pending" && upload.status === "deid_pending";
  // 六期 B62：例外涉及客户/机构时，知识管理员通过后转业务负责人批准（负责人≠管理员≠上传者）
  const ownerPending = report.status === "owner_pending" && upload.status === "deid_pending";
  const canOwner = ownerPending && hasRole(user, "project_lead")
    && ![upload.uploaded_by, report.reviewed_by].includes(user?.username);
  // #969 AD33：没有第二位知识管理员时转业务负责人确认（负责人≠上传者）
  const canLead = pending && report.to_lead && hasRole(user, "project_lead") && upload.uploaded_by !== user?.username;
  const canDecide = (pending && hasRole(user, "knowledge_admin") && upload.uploaded_by !== user?.username)
    || canOwner || canLead;

  async function act(fn) {
    setBusy(true);
    setError("");
    try {
      await fn();
      await reload();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const agentCls = { ok: "c-g", skipped: "c-a", failed: "c-r" }[report.agent_status] || "c-n";
  const agentLabel = { ok: "已复查", skipped: "未复查", failed: "复查失败" }[report.agent_status] || "—";
  return (
    <section className="pnl pad" aria-label="去标识报告">
      <div className="sb">
        <h2 className="h2">去标识报告</h2>
        <span className="row g4">
          <span className={`u-chip ${agentCls}`}>脱敏检查：{agentLabel}</span>
          {report.conclusion && <span className={`u-chip ${report.conclusion === "退回" ? "c-r" : report.conclusion === "通过" ? "c-g" : "c-a"}`}>结论：{report.conclusion}</span>}
          {report.risk_level && <span className="u-chip c-n">残余风险：{report.risk_level}</span>}
        </span>
      </div>
      <div className="sub">共替换 {report.total} 处 · 去标识后文件名：<span className="mono">{report.safe_filename}</span>{report.agent_note ? ` · ${report.agent_note}` : ""}</div>
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>类别</th><th>替换为</th><th>次数</th><th>章节</th></tr></thead>
        <tbody>
          {report.replacements.map((r, i) => (
            <tr key={i}><td>{r.category}</td><td className="mono">{r.placeholder}</td><td>{r.count}</td>
              <td className="sub">{r.sections.map((s) => (s < 0 ? "文件名" : `第 ${s + 1} 节`)).join("、")}</td></tr>
          ))}
          {report.replacements.length === 0 && <tr><td colSpan={4} className="sub">规则没有发现需要替换的内容</td></tr>}
        </tbody>
      </table>
      </div>
      {report.combination_risks.length > 0 && (
        <div>
          <div className="cap">组合推断风险</div>
          <ul className="lst">{report.combination_risks.map((r, i) => <li key={i}>{r.description}<div className="sub">处理：{r.handling}</div></li>)}</ul>
        </div>
      )}
      {report.manual_items.length > 0 && (
        <div className="note-amber">
          <b>需人工确认</b>
          <ul className="ul-in">{report.manual_items.map((m, i) => <li key={i}>{m}</li>)}</ul>
        </div>
      )}
      <div>
        <div className="cap">去标识后预览（前 {report.preview.length} 段）</div>
        <div className="preview">
          {report.preview.map((c, i) => (
            <div key={i}>{c.heading && <div className="sub mono">{c.heading}</div>}<div>{c.text}</div></div>
          ))}
        </div>
      </div>
      {pending && isKnowledge(user) && <TermsEditor busy={busy} onRun={(terms) => act(() => api.kbDeidRerun(upload.id, terms))} />}
      {canDecide && (
        <div className="col g6">
          <label className="field"><span>确认意见</span>
            <input value={comment} maxLength={1000} onChange={(e) => setComment(e.target.value)} placeholder={canOwner ? "例如：同意，客户相关内容已泛化" : "例如：已逐段核对，无残留客户信息"} />
          </label>
          <div className="row">
            <button type="button" className="u-btn pri" disabled={busy || report.conclusion === "退回"}
              onClick={async () => (await askConfirm({ title: "去标识通过？", risk: "通过后原件和未去标识的解析结果会被删除，不能恢复。", okText: "去标识通过" }))
                && act(() => api.kbDeidDecide(upload.id, "pass", comment))}>{canOwner ? "批准通过" : "去标识通过"}</button>
            <button type="button" className="u-btn" disabled={busy}
              onClick={async () => (await askConfirm({ title: "退回这份资料？", risk: "原件和全部解析结果都会被删除，不能恢复。", okText: "退回资料" }))
                && act(() => api.kbDeidDecide(upload.id, "reject", comment))}>退回</button>
          </div>
          {report.conclusion === "退回" && <div className="sub">Agent 结论为退回：请补充替换词重跑，或直接退回。</div>}
        </div>
      )}
      {pending && hasRole(user, "knowledge_admin") && upload.uploaded_by === user?.username && (
        <div className="sub">{report.to_lead ? "这是你上传的资料，没有其他知识管理员，已转业务负责人确认。"
          : "这是你上传的资料，需由另一位知识管理员确认。"}</div>
      )}
      {pending && !hasRole(user, "knowledge_admin") && <div className="sub">{report.to_lead
        ? "没有其他知识管理员，已转业务负责人确认。" : "等待知识管理员确认去标识结果。"}</div>}
      {ownerPending && (
        <div className="note-amber">知识管理员 {report.reviewed_by} 已确认 · 例外涉及客户或机构，待业务负责人批准{report.comment ? ` · ${report.comment}` : ""}</div>
      )}
      {!["pending", "owner_pending"].includes(report.status) && (
        <div className="sub">{report.status === "passed" ? "已通过" : "已退回"} · {report.reviewed_by} · {fmtDate(report.reviewed_at)}{report.comment ? ` · ${report.comment}` : ""}</div>
      )}
      {error && <div className="err" role="alert">{error}</div>}
    </section>
  );
}

// #746：自动起草推不出来源信息（来源行业、保密协议是否允许脱敏复用）时，上传人在这里补齐；不填默认值
function SourceFields({ upload, reload }) {
  const [industry, setIndustry] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const needIndustry = upload.pending_fields.includes("来源行业");
  const send = async (reuse) => {
    setBusy(true);
    setError("");
    try { await api.kbSourceFields(upload.id, industry.trim(), reuse); await reload(); } catch (e) { setError(e.message); }
    setBusy(false);
  };
  return (
    <section className="pnl pad" aria-label="补来源字段">
      <h2 className="h2">补来源字段</h2>
      <div className="sub">Agent 已按这份投料起草条目，但推不出{upload.pending_fields.join("、")}；补齐后草稿才能提交审核。</div>
      {needIndustry && (
        <label className="sub">来源行业
          <input className="inp" value={industry} maxLength={32} onChange={(e) => setIndustry(e.target.value)} placeholder="如 银行、电力" />
        </label>
      )}
      <div className="row g8 mt8">
        <button type="button" className="u-btn pri" disabled={busy || (needIndustry && !industry.trim())}
          onClick={() => send("allowed")}>我已核对：保密协议允许脱敏复用</button>
        <button type="button" className="u-btn" disabled={busy}
          onClick={async () => (await askConfirm({ title: "保密协议不允许复用？", risk: "这份投料起草的草稿将全部退回。", okText: "不允许复用" })) && send("denied")}>不允许复用，退回草稿</button>
      </div>
      {error && <div className="err" role="alert">{error}</div>}
    </section>
  );
}

function CreateItem({ upload }) {
  const navigate = useNavigate();
  const meta = useKbMeta();
  const [m, setM] = useState(EMPTY_META);
  const [c, setC] = useState({ title: "", summary: "", applicability: "", source_type: "project", source_detail: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setC((x) => ({ ...x, [k]: e.target.value }));

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const v = await api.kbCreateItem({ meta: m, content: { ...c, body: "" }, upload_id: upload.id });
      navigate(`/kb/card/version?version=${v.id}`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="pnl pad" aria-label="建知识条目">
      <h2 className="h2">建知识条目</h2>
      <div className="sub" role="note">平台没有自动起草出草稿（可能还在排队、模型暂不可用、保密协议不允许复用或内容被机密级检测拦下），可在这里手工建条目兜底。</div>
      <div className="sub">正文取去标识后的内容，建好后是草稿；提交后由平台自动审核后发布，需要专家认可的会进“我的任务”。</div>
      <form onSubmit={submit} className="col g10">
        <label className="field"><span>标题 *（简明，不含客户信息）</span><input value={c.title} maxLength={200} onChange={set("title")} required /></label>
        <MetaForm value={m} onChange={setM} />
        <div className="form-grid">
          <label className="field"><span>来源 *</span>
            <select value={c.source_type} onChange={set("source_type")}>
              {meta && Object.entries(meta.source_types).filter(([k]) => k !== "public").map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
          <label className="field"><span>来源说明</span>
            <input value={c.source_detail} maxLength={300} onChange={set("source_detail")} />
          </label>
        </div>
        <label className="field"><span>摘要</span><input value={c.summary} maxLength={1000} onChange={set("summary")} /></label>
        <label className="field"><span>适用条件</span><input value={c.applicability} maxLength={500} onChange={set("applicability")} placeholder="例如：有 7×24 值守的客户" /></label>
        {error && <div className="err" role="alert">{error}</div>}
        <div className="row"><button className="u-btn pri" type="submit" disabled={busy || !c.title.trim()}>{busy ? "创建中……" : "建草稿"}</button></div>
      </form>
    </section>
  );
}

// #1129“我投的”状态：产出条目已发布显示“已发布”；退回带一句原因；其余照投料进度。
function MineStatus({ u }) {
  if (u.published) return <span className="u-chip c-g">已发布</span>;
  if (u.status === "deid_rejected" && u.reject_reason) return <span className="u-chip c-r">退回 · {u.reject_reason}</span>;
  return <Chip map={UPLOAD_STATUS} value={u.status} />;
}

export default function KbIntake() {
  const { user } = useAuth();
  const [params] = useSearchParams();
  const [list, setList] = useState([]);
  const entry = Number(params.get("fill") || params.get("id")) || null;   // 我的任务卡带 ?fill= / ?id= 进来处理例外
  const [selected, setSelected] = useState(entry);
  const [detail, setDetail] = useState(null);
  const [report, setReport] = useState(null);
  const [error, setError] = useState("");
  const [routed, setRouted] = useState([]);   // #1869（6.4 v3.5）：误投模板已转候选，只留去向行
  const [wanted, setWanted] = useState([]);
  const [wantedError, setWantedError] = useState("");
  const [gap, setGap] = useState(() => (Number(params.get("gap")) ? { id: Number(params.get("gap")), label: `缺口 #${params.get("gap")}` }
    : params.get("topic") ? { id: undefined, label: params.get("topic") } : null));   // 六期 F2（CS7）：写稿缺口带 ?topic= 预填

  useEffect(() => { api.kbWanted().then((rows) => {
    setWanted(rows);
    setGap((g) => (g ? rows.find((w) => (g.id ? w.id === g.id : (w.label || "").includes(g.label))) || g : g));   // 我的任务带 ?gap=编号 进来时换成可读名称
  }).catch((e) => setWantedError(e.message)); }, []);   // A158：失败不当成“现在不缺”

  const loadList = useCallback(() => {
    api.kbRouted().then(setRouted).catch(() => setRouted([]));   // 去向行取不到不挡主列表
    return api.kbUploads().then(setList).catch((e) => setError(e.message));
  }, []);
  const loadDetail = useCallback(async (id) => {
    if (!id) return;
    const d = await api.kbUpload1(id);
    setDetail(d);
    setReport(d.status.startsWith("deid_") ? await api.kbDeid(id).catch((e) => { setError(`去标识报告没取到：${e.message}`); return null; }) : null);
  }, []);

  useEffect(() => { loadList(); }, [loadList]);
  useEffect(() => { loadDetail(selected).catch((e) => setError(e.message)); }, [selected, loadDetail]);
  // 后台还在解析、去标识时，有变化推送就刷新（六期 A198 单一推送通道，替代 3 秒轮询）
  const busyId = detail && BUSY.has(detail.status) ? detail.id : null;
  useEffect(() => {
    if (busyId == null) return undefined;
    return onChange(null, () => { loadDetail(busyId); loadList(); });
  }, [busyId, loadDetail, loadList]);

  const reload = async () => { await loadDetail(selected); await loadList(); };
  // #1228 K1：知识角色也只看自己投的；右栏旧详情只在任务卡带编号进来处理例外时出现，点“我投的”只切进度条
  const mine = list.filter((u) => !u.uploaded_by || u.uploaded_by === user?.username);
  const ex = detail && detail.id === entry ? detail : null;

  return (
    <>
      {/* issue 2617（v10 投料箱 c-2-1）：页头 知识中心 · 我来补；左栏 拖放区 + 现在最缺，右栏 我投的（含例外处理） */}
      <PageHeader cap="知识中心 · 我来补" title="投料箱" desc="拖进来就行。类型、门槛、标签、流程都由 Agent 自动做，只在出例外时找你" />
      <div className="row g8 wrap sub mb8" aria-label="状态条"><TimePoint className="u-chip c" />
        <span>我投的 {mine.length} 份 · 现在最缺 {wanted.length} 条</span></div>
      <KbPending page="intake" />
      <IntakeSummary ups={mine} />
      <div className="cap">工作区</div>
      <div className="kbin ch-pair c-2-1">
        <div className="col g14 mw0">
          <Uploader gap={gap} current={detail || mine[0]} onClearGap={() => setGap(null)} onDone={(up) => { loadList(); if (up.id) setSelected(up.id); }} />
          {wantedError && <div className="err" role="alert">“现在最缺”加载失败：{wantedError}</div>}
          <Wanted rows={wanted} selected={gap?.id} onPick={setGap} />
        </div>
        <div className="col g14 mw0">
          <section className="pnl" aria-label="投料列表">
            <div className="sb pnl-h"><h2 className="h2">我投的</h2><span className="sub">投进去的去向</span></div>
            {error && <div className="err">{error}</div>}
            <div className="tbl-wrap">
            <table className="tbl">
              <thead><tr><th>名称</th><th>状态</th><th>被引用</th></tr></thead>
              <tbody>
                {mine.map((u) => (
                  <tr key={u.id} className={selected === u.id ? "on" : undefined}>
                    <td><button type="button" className="tbl-btn" onClick={() => setSelected(u.id)}>{u.filename}</button>
                      {u.pending_reason && <div className="sub" aria-label="待确认原因">{u.pending_reason}</div>}
                      {u.golden_note && <div className="sub" aria-label="黄金样例核对">黄金样例：{u.golden_note}</div>}</td>
                    <td><MineStatus u={u} /></td>
                    <td className="mono">{u.status === "deid_rejected" ? "—" : u.cited || 0}</td>
                  </tr>
                ))}
                {routed.map((t) => (
                  <tr key={`tpl-${t.template_candidate}`} aria-label="去向">
                    <td>公司模板 {t.label}{t.stage_name && <div className="sub">{t.stage_name}</div>}</td>
                    <td><RelLink to={t.link}><span className="u-chip c-c">{t.status}</span></RelLink></td>
                    <td className="mono">—</td>
                  </tr>
                ))}
                {mine.length === 0 && routed.length === 0 && <tr><td colSpan={3}><EmptyState title="还没有投料">把资料拖进左边的拖放区。</EmptyState></td></tr>}
              </tbody>
            </table>
            </div>
          </section>
          {ex && (
            <section className="pnl pad" aria-label="投料详情">
              <div className="sb"><h2 className="h2">{ex.filename}</h2><Chip map={UPLOAD_STATUS} value={ex.status} /></div>
              <div className="sub">
                {String(ex.kind).toUpperCase()} 文件 · {fmtSize(ex.size)} · {ex.section_count} 节 · {ex.char_count} 字
                {ex.page_count ? ` · ${ex.page_count} 页` : ""} · 上传人 {ex.uploaded_by}
              </div>
              {BUSY.has(ex.status) && <div className="sub">后台正在解析和去标识，页面会自动刷新……</div>}
              {ex.status === "failed" && <div className="err">{ex.error}</div>}
              {ex.pending_reason && <div className="sub">为什么待确认：{ex.pending_reason}</div>}
              {ex.status === "deid_rejected" && <div className="sub">已退回，原件和解析结果已删除。</div>}
            </section>
          )}
          {ex?.pending_fields?.length > 0 && ex.uploaded_by === user?.username
            && <SourceFields upload={ex} reload={reload} />}
          {ex && report && <DeidReport upload={ex} report={report} reload={reload} />}
          {ex?.status === "deid_passed" && ex.draft_count > 0 && (
            <section className="pnl pad sub" aria-label="自动起草">
              平台已按这份投料自动起草 {ex.draft_count} 条草稿，按审核流程处理即可，不需要再手填条目。
            </section>
          )}
          {ex?.status === "deid_passed" && !ex.draft_count && isKnowledge(user) && <CreateItem upload={ex} />}
        </div>
      </div>
    </>
  );
}
