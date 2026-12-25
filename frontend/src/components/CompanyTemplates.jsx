// 六期 A168（#985）：规则与阈值 › 公司模板。知识管理员上传新版本（写修订说明），可试导出样张、与生效版对比；
// 业务负责人审批后生效（批准前旧版继续用，不需要专家认可）；项目经理只读。
// 程序锁定区（资质边界页脚、密级标识、修订说明位）缺一项即拒收。系统管理员只管存储与备份，不在这里。
// 六期 A209（#1496）：页签“版本与审批”——新版候选（四种来源、涉及项目数，多的排前）、与生效版逐处差异、
// 审批流状态条（审 → 批 → 生效）；知识管理员审、业务负责人批、版式变更或签级模板另需知识专家认可；项目经理只读。
// 六期 A214（#1501）：版本按类分组——公司 Word 母版 + 模板库五类文本模板（授权与告知书、范围与计划确认单、验收单、
// 数据处置确认书、会议纪要客户版 / 内部版）；每类显示变量表与锁定区（只读）、各版本“在用项目”数（读导出时记下的版本号）。
import { useEffect, useState } from "react";
import { Link } from "react-router";
import RelLink from "./RelLink.jsx";
import { api } from "../api.js";
import { notifyTodos } from "../cockpit/view.js";
import { useAuth } from "../auth.jsx";
import { Loading } from "./common.jsx";
import { Legend, Ring } from "./charts.jsx";
import { EmptyState, StatusChip } from "./kit.jsx";
import TemplatePacks from "./TemplatePacks.jsx";
import { StackBar, StepChain } from "./V10Charts.jsx";

// 四种来源（后端 doc_templates.ORIGINS），只生成新版候选
const ORIGINS = ["依据变了", "项目里改过", "复盘沉淀", "主动上传"];
// 审批链五段（60-v10 rules-ver）：候选总数 → 知识管理员审 → 版式变更：专家认可 → 业务负责人批 → 生效
const at = (v) => (v.stage === "active" ? "生效" : v.stage === "candidate" ? "审" : v.needs_expert && !v.expert_by ? "认可" : "批");
const STAGE_NAME = { 审: "待知识管理员审", 认可: "待专家认可版式", 批: "待业务负责人批", 生效: "已生效" };

const TONE = { active: "ok", pending: "warn", rejected: "danger", superseded: "muted" };

function errText(e) {
  const d = e?.detail;
  if (d && typeof d === "object") return [d.summary, d.hint].filter(Boolean).join("。");
  return String(d || e?.message || "操作失败");
}

// 审批流状态条：绿 = 已过，青 = 当前这一步，灰 = 未到（一色一义）
function FlowBar({ v }) {
  const steps = [["审", v.stage !== "candidate"], ...(v.needs_expert ? [["专家认可", !!v.expert_by]] : []), ["批", v.stage === "active"], ["生效", v.stage === "active"]];
  const cur = steps.findIndex(([, done]) => !done);
  return (
    <span className="row g6" aria-label="审批流">
      <span className="steps">{steps.map(([n, done], i) => <i key={n} data-step={done ? "d" : i === cur ? "c" : undefined} />)}</span>
      <span className="t3 sm">{steps.map(([n]) => n).join(" → ")}</span>
    </span>
  );
}

function DiffView({ cmp, onClose }) {
  return (
    <div className="pnl flat mt8" aria-label="版本对比">
      <div className="row"><b className="sm">对比 · {cmp.version} 与 {cmp.base}</b><span className="sp" /><button className="u-btn sm" onClick={onClose}>关闭</button></div>
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>部位</th><th /><th>逐处差异</th></tr></thead>
        <tbody>
          {cmp.rows.map((r) => (
            <tr key={r.part}><td>{r.part}{r.layout && r.changed ? <span className="t3">（版式）</span> : null}</td>
              <td><StatusChip tone={r.locked ? "muted" : r.changed ? "warn" : "muted"}>{r.locked ? "锁定" : r.changed ? "改动" : "一致"}</StatusChip></td>
              <td>{(r.diff || []).map((d, i) => (
                <div key={i} className="sm" data-op={d.op}><StatusChip tone={d.op === "+" ? "ok" : "danger"}>{d.op === "+" ? "新增" : "删去"}</StatusChip> {d.text}</div>
              ))}</td></tr>
          ))}
        </tbody>
      </table>
      </div>
    </div>
  );
}

// 页签“版本与审批”：新版候选
export function TemplateCandidates() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [cmp, setCmp] = useState(null);
  const [returning, setReturning] = useState(null);
  const [reason, setReason] = useState("");
  const [stage, setStage] = useState("");
  const load = () => api.companyTemplateCandidates().then((d) => { setData(d); setError(""); })
    .catch((e) => setError(e?.status === 403 ? "没有权限查看版本与审批" : errText(e)));
  useEffect(() => { load(); }, []);

  async function run(fn, ok) {
    setBusy(true);
    setMsg("");
    try { await fn(); notifyTodos(); setMsg(ok); await load(); } catch (e) { setMsg(errText(e)); } finally { setBusy(false); }
  }

  if (!data) return <Loading error={error} what="版本与审批" />;
  const { mode, candidates } = data;
  const doReturn = (v) => (mode === "maintain" ? api.reviewCompanyTemplate(v, false, reason.trim()) : api.rejectCompanyTemplate(v, reason.trim()));
  return (
    <section className="pnl pad mb8" aria-label="版本与审批">
      <div className="row mb8">
        <h3 className="h2">模板与产品基线 · 新版候选</h3>
        <span className="sub">知识管理员审 → 业务负责人批；版式变更另需知识专家认可；生效后上一版停用</span>
        <span className="sp" />
        {mode === "readonly" && <StatusChip>只读</StatusChip>}
      </div>
      {/* issue 2188：审批流程降为表头上方一行文字链（点一步筛表，再点取消） */}
      <div className="row g6 wrap mb8 sub" aria-label="审批链">
        <span>审批流程：</span>
        {[["生成候选", candidates.length], ["知识管理员审", "审"], ["版式变更：专家认可", "认可"], ["业务负责人批", "批"], ["生效 v(n+1)", "生效"]].map(([n, k], i) => (
          <span key={n} className="row g6">{i > 0 && <span className="t3">→</span>}
            <button type="button" className={`u-btn sm ghost${stage === k ? " on" : ""}`} aria-pressed={stage === k}
              onClick={() => setStage(stage === k || typeof k === "number" ? "" : k)}>{n} {typeof k === "number" ? k : candidates.filter((v) => at(v) === k).length}</button></span>
        ))}
      </div>
      {candidates.length === 0
        ? <EmptyState title="没有待处理的新版候选">依据变了、项目里改过、复盘沉淀、主动上传都会在这里出现候选。</EmptyState>
        : (
          <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>候选</th><th>触发</th><th>涉及项目</th><th>差异</th><th>状态</th><th /></tr></thead>
            <tbody>
              {candidates.filter((v) => !stage || at(v) === stage).map((v) => (
                <tr key={v.id} data-id={v.id}>
                  <td>{v.label}{v.needs_expert && <> <StatusChip tone="warn">{v.sign_level ? "签级模板" : "版式变更"}</StatusChip></>}</td>
                  <td><StatusChip tone="info">{v.origin_name}</StatusChip>{v.source_ref ? <span className="t3 sm"> {v.source_ref}</span> : null}</td>
                  <td>{v.project_count > 0 ? `${v.project_count} 个` : "—"}</td>
                  <td>{v.note}</td>
                  <td><StatusChip tone={at(v) === "生效" ? "ok" : at(v) === "认可" ? "warn" : "info"}>{STAGE_NAME[at(v)]}</StatusChip> <FlowBar v={v} /></td>
                  <td className="row g6">
                    <button className="u-btn sm" onClick={() => api.companyTemplateCompare(v.id).then(setCmp).catch((e) => setMsg(errText(e)))}>看差异</button>
                    {mode === "maintain" && v.stage === "candidate" && (
                      <>
                        <button className="u-btn pri sm" disabled={busy} onClick={() => run(() => api.reviewCompanyTemplate(v.id, true), `${v.label} 已审，等业务负责人批`)}>审</button>
                        <button className="u-btn sm" disabled={busy} onClick={() => { setReturning(v.id); setReason(""); }}>退回</button>
                      </>
                    )}
                    {mode === "expert" && v.needs_expert && !v.expert_by && (
                      <button className="u-btn pri sm" disabled={busy} onClick={() => run(() => api.expertAckCompanyTemplate(v.id), `${v.label} 版式变更已认可`)}>认可（版式）</button>
                    )}
                    {mode === "approve" && v.stage === "reviewed" && (
                      <>
                        <button className="u-btn pri sm" disabled={busy || (v.needs_expert && !v.expert_by)} title={v.needs_expert && !v.expert_by ? "等知识专家认可版式变更" : undefined}
                          onClick={() => run(() => api.approveCompanyTemplate(v.id), `${v.label} 已批准生效，上一版自动停用`)}>批</button>
                        <button className="u-btn sm" disabled={busy} onClick={() => { setReturning(v.id); setReason(""); }}>退回</button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        )}
      {returning && (
        <div className="row mt8 g6">
          <input aria-label="退回理由" placeholder="退回理由（必填）" value={reason} onChange={(e) => setReason(e.target.value)} />
          <button className="u-btn pri sm" disabled={busy || !reason.trim()}
            onClick={() => run(() => doReturn(returning), "已退回").then(() => setReturning(null))}>确认退回</button>
          <button className="u-btn sm" onClick={() => setReturning(null)}>取消</button>
        </div>
      )}
      {cmp && <DiffView cmp={cmp} onClose={() => setCmp(null)} />}
      {msg && <div className="sub mt8" role="status">{msg}</div>}
      <div className="sub t2 mt12 lh19">
        候选只在这里审批，不直接生效：知识管理员审 → 业务负责人批 → 生效为新版，上一版自动停用。<br />
        版式变更和签级模板另需知识专家认可；多个项目改同一处的排在前面。在途项目不被动替换，已外发的不动。
      </div>
    </section>
  );
}

// 模板库清单 v1（60-v10 p59-templates；段 × 审阅级，合计 41 项）。模板 = 壳 × 基线 × 知识
const LIBRARY = [
  ["立项", "合同要点卡、全景字段清单", 0, 0, 1, 1],
  ["启动", "待确认事项表、离线确认表、确认单、告知书、议程、PPT、纪要两版", 2, 4, 2, 0],
  ["调研", "部门分工矩阵、问卷、提纲、观察清单、资料清单、追问规则、日程与通知、调研周报（可选）", 0, 5, 3, 0],
  ["中期", "事实清单、事实确认表、差距报告、中期 PPT", 1, 2, 1, 0],
  ["方案", "取舍决策卡、路线图、目标方案、制度包、评审 PPT", 3, 2, 0, 0],
  ["结项", "结项 PPT、交付件清单、验收单", 2, 1, 0, 0],
  ["收尾", "复盘表、归档包目录、数据处置确认书", 1, 0, 1, 1],
  ["通用", "预判问答、通知文本、离线记录表、变更单、延期通知、PPT 母版、Word 样式、Excel 通用壳", 1, 1, 2, 4],
];
const sumCol = (j) => LIBRARY.reduce((s, r) => s + r[j], 0);
const LIB_TOTAL = [2, 3, 4, 5].reduce((s, j) => s + sumCol(j), 0);

function LibraryList() {
  const n = (v) => (v ? v : "—");
  return (
    <section className="pnl pad mb8" aria-label="模板库清单">
      <div className="row g6 wrap mb8"><h3 className="h2">模板库清单 v1 · {LIB_TOTAL} 项</h3>
        <span className="sub">模板 = 壳（公司版式与锁定条款） × 基线（产品默认内容） × 知识（条款依据）</span></div>
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>段</th><th>模板</th><th>签</th><th>审</th><th>看</th><th>免</th><th>合计</th></tr></thead>
        <tbody>
          {LIBRARY.map((r) => (
            <tr key={r[0]}><td>{r[0]}</td><td>{r[1]}</td><td>{n(r[2])}</td><td>{n(r[3])}</td><td>{n(r[4])}</td><td>{n(r[5])}</td><td className="mono">{r[2] + r[3] + r[4] + r[5]}</td></tr>
          ))}
          <tr><td>合计</td><td /><td className="mono">{sumCol(2)}</td><td className="mono">{sumCol(3)}</td><td className="mono">{sumCol(4)}</td><td className="mono">{sumCol(5)}</td><td className="mono">{LIB_TOTAL}</td></tr>
        </tbody>
      </table>
      </div>
      <div className="sub mt6">升版规则：四种触发只生成“新版候选”，在途项目不被动替换，已外发、已签的不动，客户模板不受影响；项目只记版本号，出“有新版”角标由项目经理按新版重套。</div>
    </section>
  );
}

// 新版候选 · 4 种触发：按来源计数，详情去 版本与审批
function TriggerPanel() {
  const [cands, setCands] = useState(null);
  useEffect(() => { api.companyTemplateCandidates().then((d) => setCands(d.candidates || []), () => setCands([])); }, []);
  const xs = cands || [];
  const layout = xs.filter((v) => v.needs_expert).length;
  return (
    <section className="pnl pad mb8" aria-label="新版候选触发">
      <div className="row g6 wrap mb8"><h3 className="h2">新版候选 · 4 种触发</h3><span className="sp" />
        <RelLink to="/settings/rules?tab=ver">去 版本与审批</RelLink></div>
      <StepChain label="新版候选四种触发" steps={ORIGINS.map((o) => { const k = xs.filter((v) => v.origin_name === o).length; return { label: o, n: k, state: k ? "c" : "" }; })} />
      <div className="sub mt6"><b>结论：</b>{cands === null ? "读取中" : `${xs.length} 条候选待审${layout ? `，其中 ${layout} 条含版式变更，需知识专家认可` : ""}；严格保护项目不产生候选`}。</div>
    </section>
  );
}

// 产品级基线（问卷、资料清单、观察清单）：有候选标“候选 n”，否则“生效”；点开去 产品与模块配置
function BaselineList() {
  const [rows, setRows] = useState([]);
  useEffect(() => { api.catalogProducts().then((ps) => setRows(ps.flatMap((p) => (p.baselines || []).map((b) => ({ ...b, product: p })))), () => setRows([])); }, []);
  if (!rows.length) return null;
  const kinds = [...new Set(rows.map((b) => b.kind))];
  return (
    <div className="row g6 wrap mb8" aria-label="产品级基线">
      <span className="sub">产品级基线：</span>
      {kinds.map((k) => { const c = rows.filter((b) => b.kind === k && b.candidate).length; return (
        <Link key={k} className="u-btn sm" to="/settings/rules?tab=prod">{k}基线{c ? `候选 ${c}` : "生效"}</Link>); })}
    </div>
  );
}

// 规则与阈值 › 公司模板（60-v10 p59-templates）：公司模板版本 + 模板库清单 + 产品模板包 + 新版候选触发；候选审批在 版本与审批 页签
export default function CompanyTemplates() {
  return (
    <>
      <BaselineList />
      <TemplateVersions />
      <LibraryList />
      <div className="grid-main">
        <TemplatePacks part="list" />
        <TriggerPanel />
      </div>
    </>
  );
}

// 变量表与锁定区只读展示：变量由项目数据填，锁定区项目里不能改
function KindSpec({ g }) {
  const locked = g.sections.filter((s) => s.locked).map((s) => (s.text.length > 12 ? `${s.text.slice(0, 12)}…` : s.text));
  return (
    <div className="mb8">
      <StackBar label={`${g.name}锁定条款与变量`} parts={[{ label: "锁定条款", value: locked.length, color: "var(--s3)" }, { label: "变量", value: g.variables.length, color: "var(--amber)" }]} />
      {g.note && <div className="sub t2 mb8">{g.note}</div>}
      <div className="tbl-wrap">
        <table className="tbl" aria-label={`${g.name}变量表`}>
          <thead><tr><th>变量</th><th>本项目取值</th><th>来源</th><th>必填</th></tr></thead>
          <tbody>
            {g.variables.map((x) => (
              <tr key={x.name}><td>{`{{${x.name}}}`}</td><td>{x.example || "—"}</td><td className="t3">{x.source}</td><td>{x.required ? "是" : "否"}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="sub t3 mt8">锁定区 {locked.length} 段：{locked.join("；")}</div>
    </div>
  );
}

function VersionRows({ rows, word, mode, busy, setMsg, setCmp, onApprove, onReject }) {
  return (
    <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>版本</th><th>状态</th><th>修订说明</th><th>在用项目</th><th>上传</th><th /></tr></thead>
        <tbody>
          {rows.map((v) => (
            <tr key={v.id}>
              <td>{v.label}</td>
              <td><StatusChip tone={TONE[v.status] || "muted"}>{v.status_name}</StatusChip></td>
              <td>{v.note}{v.clause_change ? "（含条款改动）" : ""}{v.reject_reason ? `（退回理由：${v.reject_reason}）` : ""}</td>
              <td data-testid="used-by">{v.used_by || 0} 个</td>
              <td className="t3">{v.uploaded_by}</td>
              <td className="row g6">
                {word && mode !== "readonly" && mode !== "expert" && <button className="u-btn sm" onClick={() => api.companyTemplateTrial(v.id).catch((e) => setMsg(errText(e)))}>试导出</button>}
                <button className="u-btn sm" onClick={() => api.companyTemplateCompare(v.id).then(setCmp).catch((e) => setMsg(errText(e)))}>对比</button>
                {mode === "approve" && v.status === "pending" && v.stage !== "candidate" && (
                  <>
                    <button className="u-btn pri sm" disabled={busy} onClick={() => onApprove(v)}>批准</button>
                    <button className="u-btn sm" disabled={busy} onClick={() => onReject(v)}>退回</button>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function TemplateVersions() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [file, setFile] = useState(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [cmp, setCmp] = useState(null);
  const [rejecting, setRejecting] = useState(null);
  const [reason, setReason] = useState("");
  const [kinds, setKinds] = useState([]);

  const load = () => {
    api.companyTemplateKinds().then((d) => setKinds(d.kinds || [])).catch(() => setKinds([]));
    return api.companyTemplates().then((d) => { setData(d); setError(""); })
      .catch((e) => setError(e?.status === 403 ? "没有权限查看公司模板" : errText(e)));
  };
  useEffect(() => { load(); }, []);

  async function run(fn, ok) {
    setBusy(true);
    setMsg("");
    try {
      await fn();
      notifyTodos();   // #1092：批准 / 退回模板审批卡后，深链进来的 TaskBack 回我的任务
      setMsg(ok);
      await load();
    } catch (e) {
      setMsg(errText(e));
    } finally {
      setBusy(false);
    }
  }

  if (!data) return <Loading error={error} what="公司模板" />;
  const { mode, versions, locks } = data;
  const groups = [{ kind: "word", name: "公司 Word 母版" }, ...kinds];
  return (
    <section className="pnl pad" aria-label="公司模板">
      <div className="row mb8">
        <span className="sub">公司模板（Word 报告母版与模板库文本模板）</span>
        <span className="sp" />
        {mode === "readonly" && <StatusChip>只读</StatusChip>}
      </div>
      {!data.storage && <div className="sub" role="status">对象存储未启用，暂不能上传模板，导出使用内置模板。</div>}
      {groups.map((g) => {
        const rows = versions.filter((v) => (v.kind || "word") === g.kind);
        return (
          <div key={g.kind} className="mt12" role="group" aria-label={g.name}>
            <div className="row g6 mb8">
              <h3 className="h2">{g.name}</h3>
              {g.clause_change && <StatusChip tone="warn">条款改动须业务负责人批准</StatusChip>}
              {g.outward === false && <StatusChip>不外发</StatusChip>}
            </div>
            {g.variables && <KindSpec g={g} />}
            {rows.length === 0
              ? <EmptyState title={g.kind === "word" ? "还没有公司模板" : `还没有${g.name}模板`}>{g.kind === "word" ? "导出使用内置模板。" : "生成时使用内置版文本。"}</EmptyState>
              : <VersionRows rows={rows} word={g.kind === "word"} mode={mode} busy={busy} setMsg={setMsg} setCmp={setCmp}
                  onApprove={(v) => run(() => api.approveCompanyTemplate(v.id), `${v.label} 已批准，新导出起用这一版`)}
                  onReject={(v) => { setRejecting(v.id); setReason(""); }} />}
          </div>
        );
      })}
      {rejecting && (
        <div className="row mt8 g6">
          <input aria-label="退回理由" placeholder="退回理由（必填）" value={reason} onChange={(e) => setReason(e.target.value)} />
          <button className="u-btn pri sm" disabled={busy || !reason.trim()}
            onClick={() => run(() => api.rejectCompanyTemplate(rejecting, reason.trim()), "已退回").then(() => setRejecting(null))}>确认退回</button>
          <button className="u-btn sm" onClick={() => setRejecting(null)}>取消</button>
        </div>
      )}
      {cmp && <DiffView cmp={cmp} onClose={() => setCmp(null)} />}
      {mode === "maintain" && data.storage && (
        <div className="row mt12 g6 wrap">
          <input type="file" accept=".docx" aria-label="模板文件" onChange={(e) => setFile(e.target.files?.[0] || null)} />
          <input aria-label="修订说明" placeholder="修订说明：这一版改了什么" value={note} onChange={(e) => setNote(e.target.value)} />
          <button className="u-btn pri sm" disabled={busy || !file || !note.trim()}
            onClick={() => run(() => api.uploadCompanyTemplate(file, note.trim()), "已上传，锁定区检查通过，等业务负责人审批").then(() => setNote(""))}>提交修订（走审批）</button>
        </div>
      )}
      {msg && <div className="sub mt8" role="status">{msg}</div>}
      <div className="sub t2 mt12 lh19">
        程序锁定区：{(locks || []).join("、")}——上传时自动检查，缺了就拒收；导出时由平台填写，模板不能改写。<br />
        知识管理员上传并维护版本，可“试导出”看效果并与上一版对比 → 业务负责人批准后生效（批准前旧版继续用）。<br />
        客户指定模板在项目“设置 › 对外格式”上传（客户资料，随项目删除）。系统管理员只负责模板文件存储与备份。
      </div>
    </section>
  );
}

// 项目 设置 › 对外格式：客户指定模板。项目经理上传或删除；严格保护不收。
export function ClientTemplate({ code }) {
  const { user } = useAuth();
  const [isManager, setIsManager] = useState(false);
  const [st, setSt] = useState(null);
  const [file, setFile] = useState(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => api.clientTemplate(code).then(setSt).catch((e) => setMsg(errText(e)));
  useEffect(() => { load(); }, [code]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    api.members(code)
      .then((ms) => setIsManager(ms.some((m) => m.username === user?.username && m.project_role === "manager")))
      .catch(() => setIsManager(false));
  }, [code, user]);

  async function run(fn, ok) {
    setBusy(true);
    setMsg("");
    try { await fn(); setMsg(ok); await load(); } catch (e) { setMsg(errText(e)); } finally { setBusy(false); }
  }

  if (!st) return <Loading error={msg} what="对外格式" />;
  const t = st.template;
  // issue 2035（60-v10 settings-format）：客户模板表（用途｜模板｜状态）+ 用客户模板环；客户模板只接 Word 报告，表格与幻灯沿用公司模板
  const uses = [["报告", t ? `客户报告模板（${t.uploaded_by} 上传）` : "公司 Word 报告模板（生效版）", !!t], ["表格", "公司表格样式（生效版）", false], ["幻灯", "公司 PPT 母版（生效版）", false]];
  const nClient = uses.filter((u) => u[2]).length;
  const parts = [{ label: "用客户模板", value: nClient, color: "var(--ok)" }, { label: "用公司模板", value: uses.length - nClient, color: "var(--s3)" }];
  return (
    <section className="pnl pad" aria-label="客户模板">
      <div className="pnl hero wrap mb8" aria-label="用客户模板">
        <Ring parts={parts} size={130} center={`${nClient}/${uses.length}`} label={`用客户模板 ${nClient}/${uses.length}`} />
        <div className="f1"><div className="cap">客户模板随项目删除</div><Legend parts={parts} />
          <div className="sub mt6">导出件页脚由程序锁定：资质边界声明、密级、修订说明位，客户模板缺锁定区时拒收。</div></div>
      </div>
      <h3 className="h3">客户模板</h3>
      <div className="tbl-wrap">
        <table className="u-tbl" aria-label="客户模板表">
          <thead><tr><th>用途</th><th>模板</th><th>状态</th></tr></thead>
          <tbody>{uses.map(([u, n, own]) => <tr key={u}><td>{u}</td><td>{n}</td><td><span className={`u-chip ${own ? "c-g" : "c-n"}`}>{own ? "在用 · 客户" : "在用 · 公司"}</span></td></tr>)}</tbody>
        </table>
      </div>
      <div className="row g8 mt6">
        <button type="button" className="u-btn sm" disabled={!isManager}
          onClick={() => setMsg("按新版重套：公司模板升版后只重套未外发的文件，已外发的不动；新版生效由知识管理员在 规则与阈值 › 公司模板 批准")}>按新版重套</button>
        <span className="sub">客户模板不随公司模板升版变化；公司模板只出“有新版”提示，不被动替换。</span>
      </div>
      <div className="sub">
        {t ? <>导出使用客户指定模板（{t.uploaded_by} 上传）。</> : <>未上传客户模板，导出使用生效中的公司模板。</>}
        客户模板属于客户资料，随项目资料删除；须保留程序锁定区（资质边界页脚、密级标识、修订说明位）。
      </div>
      {st.strict && <div className="sub" role="status">严格保护项目资料不出客户现场，不接收客户模板。</div>}
      {isManager && st.storage && !st.strict && (
        <div className="row mt8 g6">
          <input type="file" accept=".docx" aria-label="客户模板文件" onChange={(e) => setFile(e.target.files?.[0] || null)} />
          <button className="u-btn pri sm" disabled={busy || !file} onClick={() => run(() => api.uploadClientTemplate(code, file), "已上传，新导出起用客户模板")}>上传客户模板</button>
          {t && <button className="u-btn sm" disabled={busy} onClick={() => run(() => api.deleteClientTemplate(code), "已删除，导出改用公司模板")}>删除</button>}
        </div>
      )}
      {msg && <div className="sub" role="status">{msg}</div>}
    </section>
  );
}
