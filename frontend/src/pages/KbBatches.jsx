import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { onChange } from "../push.js";
import { Loading } from "../components/common.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import { fmtTime } from "../localDate.js";

// 入库批次（三期 B18①；#978 改为只看结果与重跑）：资料仓同步后由定时任务自动导入（scripts/kb_acquire_sync.sh），
// 这里列出切条、导入、起草、评测、依据核对等批次的结果；失败的页面批次可重跑，手动发起降为兜底。
// 路由上由 RequirePage page="kbBatches" 守卫（只限知识管理员）。列表有排队中、运行中的批次时每 15 秒刷新一次。
const STATUS = {
  queued: ["排队中", "c-n"],
  running: ["运行中", "c-c"],
  done: ["完成", "c-g"],
  failed: ["失败", "c-r"],
};
const COUNT_LABEL = {
  total: "合计", created: "新建", revised: "修订", unchanged: "无变化", skipped: "跳过", error: "失败",
  docs: "份数", entries: "条数", rejected: "退回", accepted: "起草", pending: "待核引用", calls: "模型调用",
  published: "自动发布", manual: "转人工", sampled: "抽检", status: "时效变更", new: "库内没有", review: "待复核",
};
const STARTED = "已开始处理，完成后在列表里看结果";

function pct(x) {
  return typeof x === "number" ? `${Math.round(x * 100)}%` : "—";
}

function Counts({ b }) {
  const c = b.counts || {};
  if (b.kind === "eval" && c.total !== undefined) {
    const acc = c.compare ? `用知识库 ${pct(c.accuracy_with_kb)} · 不用 ${pct(c.accuracy_no_kb)}` : `准确率 ${pct(c.accuracy)}`;
    const verdict = c.demo ? <span className="u-chip c-n">演示模式不判</span>
      : <span className={`u-chip ${c.passed ? "c-g" : "c-r"}`}>{c.passed ? "达标" : "未达标"}</span>;
    return <span className="row g6"><span className="mono">{c.total} 题 · {acc}</span>{verdict}</span>;
  }
  const parts = Object.entries(c).filter(([k, v]) => COUNT_LABEL[k] && typeof v === "number" && (v || k === "total"))
    .map(([k, v]) => `${COUNT_LABEL[k]} ${v}`);
  const flags = [c.submit && "已提交审核", c.apply && "已登记", c.suspended && "自动发布暂停"].filter(Boolean);
  if (!parts.length && !flags.length) return <span className="sub">—</span>;
  return <span className="mono">{[...parts, ...flags].join(" · ")}</span>;
}

function when(t) {
  return fmtTime(t, { sec: true, empty: "—" });
}

function StartForm({ sources, onStarted }) {
  const [kind, setKind] = useState("import");
  const [path, setPath] = useState("");
  const [submit, setSubmit] = useState(true);
  const [compare, setCompare] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);
  const options = kind === "import" ? sources.dirs : sources.questions;

  useEffect(() => { setPath(""); }, [kind]);

  async function start(e) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      await api.kbBatchStart({ kind, path, submit, compare });
      setMsg({ ok: true, text: STARTED });
      onStarted();
    } catch (err) {
      setMsg({ ok: false, text: err.message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="pnl pad">
    <summary className="sub">手动发起（兜底：资料仓同步没有自动导入时用）</summary>
    <form aria-label="发起批次" onSubmit={start} className="col g10 mt10">
      <label className="field">种类
        <select value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="import">导入条目文件</option>
          <option value="eval">依据查询评测</option>
        </select>
      </label>
      <label className="field">{kind === "import" ? "资料目录" : "题目文件"}
        <select value={path} onChange={(e) => setPath(e.target.value)} required>
          <option value="">请选择</option>
          {options.map((p) => <option key={p} value={p}>{p}</option>)}
        </select>
      </label>
      {options.length === 0 && <div className="sub">{/* 操作提示，非空态 */}资料目录里没有可选的{kind === "import" ? "目录" : " .yaml 题目文件"}；先在部署机把私有资料仓拉到 KB_DOWNLOADS_DIR。</div>}
      {kind === "import"
        ? <label className="row sub g6"><input type="checkbox" checked={submit} onChange={(e) => setSubmit(e.target.checked)} />导入后一并提交审核</label>
        : <label className="row sub g6"><input type="checkbox" checked={compare} onChange={(e) => setCompare(e.target.checked)} />有无知识库对比评测（经网关调模型）</label>}
      <div className="row g8">
        <button className="u-btn pri" type="submit" disabled={busy || !path}>{busy ? "提交中…" : "开始处理"}</button>
        {msg && <span className={`sub ${msg.ok ? "lt-ok" : "lt-r"}`}>{msg.text}</span>}
      </div>
      <div className="sub">只收公开资料；导入的条目仍经审核流程发布。评测结果只记题数、准确率和是否达标，不记题目和答案。</div>
    </form>
    </details>
  );
}

// 六期 #1689（演示 v10 KC.rollback）：页面导入的批次可整批撤回（本批新建条目归档、重算可写率），不用审批，可撤销
function Rollback({ b, onDone, setMsg }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  async function go(fn, text) {
    setBusy(true);
    setMsg(null);
    try {
      await fn();
      setMsg({ ok: true, text });
      setOpen(false);
      onDone();
    } catch (err) {
      setMsg({ ok: false, text: err.message });
    } finally {
      setBusy(false);
    }
  }
  if (b.rolled_back) {
    return <><span className="u-chip c-n">已回滚</span>{" "}
      <button className="u-btn sm" type="button" disabled={busy}
        onClick={() => go(() => api.kbBatchRollbackUndo(b.job_id), `已撤销回滚：批次 ${b.job_id} 恢复发布`)}>撤销回滚</button></>;
  }
  if (!b.rollback) return null;
  if (!open) return <button className="u-btn sm" type="button" onClick={() => setOpen(true)}>回滚</button>;
  return (
    <span className="row g6 wrap" aria-label={`回滚批次 ${b.job_id}`}>
      <span className="sub">整批撤回并重算可写率；不用审批，可撤销。</span>
      <input className="inp sm" aria-label="回滚理由" maxLength={200} placeholder="例：评测发现依据层引用错位" value={reason}
        onChange={(e) => setReason(e.target.value)} />
      <button className="u-btn sm danger" type="button" disabled={busy || !reason.trim()}
        onClick={() => go(() => api.kbBatchRollback(b.job_id, reason.trim()), `已回滚批次 ${b.job_id}：可写率已重算；行内可撤销`)}>回滚</button>
      <button className="u-btn sm ghost" type="button" onClick={() => setOpen(false)}>取消</button>
    </span>
  );
}

export default function KbBatches() {
  const [list, setList] = useState(null);
  const [sources, setSources] = useState({ dirs: [], questions: [] });
  const [sourcesError, setSourcesError] = useState("");
  const [error, setError] = useState(null);

  const load = useCallback(() => api.kbBatches().then(setList).catch(setError), []);

  const [rerunMsg, setRerunMsg] = useState(null);

  useEffect(() => {
    load();
    api.kbBatchSources().then(setSources).catch((e) => setSourcesError(e.message));   // A158：失败不当成“没有可选目录”
  }, [load]);

  async function rerun(b) {
    setRerunMsg(null);
    try {
      await api.kbBatchStart({ kind: b.kind, path: b.path, submit: true, compare: false });
      setRerunMsg({ ok: true, text: STARTED });
      load();
    } catch (err) {
      setRerunMsg({ ok: false, text: err.message });
    }
  }

  const active = (list || []).some((b) => b.status === "queued" || b.status === "running");
  useEffect(() => {
    if (!active) return undefined;
    return onChange(null, load);   // 六期 A198：有变化推送才刷新，替代定时轮询
  }, [active, load]);

  if (!list) return <Loading error={error} />;

  return (
    <>
      <PageHeader cap="知识中心 · 知识管理员" title="入库批次" desc="资料仓同步后自动导入，这里看结果；失败的可以重跑。">
        <button className="u-btn sm" type="button" onClick={load}>刷新</button>
      </PageHeader>
      {sourcesError && <div className="err" role="alert">可选资料目录与评测题集加载失败：{sourcesError}</div>}
      <div className="grid-main">
        <section className="pnl pad" aria-label="批次列表">
          <div className="sb"><h2 className="h2">最近批次</h2><span className="sub">{active ? "有批次在跑，每 15 秒自动刷新" : `共 ${list.length} 个`}</span></div>
          {rerunMsg && <div className={rerunMsg.ok ? "sub" : "err"} role="status">{rerunMsg.text}</div>}
          <div className="tbl-wrap">
            <table className="tbl">
              <thead><tr><th>种类</th><th>状态</th><th>资料</th><th>计数</th><th>发起人</th><th>发起</th><th>完成</th><th /></tr></thead>
              <tbody>
                {list.map((b, i) => {
                  const [label, cls] = STATUS[b.status] || [b.status, "c-n"];
                  return (
                    <tr key={b.job_id ? `job-${b.job_id}` : `cli-${i}`}>
                      <td>{b.name}{b.source === "cli" && <span className="u-chip c-n ml6">命令行</span>}
</td>
                      <td><span className={`u-chip ${cls}`}>{label}</span>
                        {b.error && <div className="sub err">{b.error}</div>}</td>
                      <td className="mono sub">{b.path || "—"}</td>
                      <td><Counts b={b} /></td>
                      <td>{b.created_by}</td>
                      <td className="mono sub">{when(b.created_at)}</td>
                      <td className="mono sub">{when(b.finished_at)}</td>
                      <td>{b.status === "failed" && b.source === "page" && b.path && b.kind === "import"
                        && <button className="u-btn sm" type="button" onClick={() => rerun(b)}>重跑</button>}
                        <Rollback b={b} onDone={load} setMsg={setRerunMsg} /></td>
                    </tr>
                  );
                })}
                {list.length === 0 && <tr><td colSpan={8}><EmptyState title="还没有批次记录">资料仓同步后会自动导入；急用时在下方手动发起一个批次。</EmptyState></td></tr>}
              </tbody>
            </table>
          </div>
          <div className="sub">资料仓同步自动导入的、命令行跑的切条、导入、起草、评测、依据核对、自动核验发布跑完后都列在这里。</div>
        </section>
        <StartForm sources={sources} onStarted={load} />
      </div>
    </>
  );
}
