import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { onChange } from "../push.js";
import { Loading } from "../components/common.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import { fmtTime } from "../localDate.js";
import KbTable, { useKbList } from "../components/KbTable.jsx";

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

// 六期 #2176（总成 6.5 初筛，走查 B3）：入库批次页签前的“初筛”小表，只列有例外（候选、待核对、页面含指令性文字）的回传批次；
// “丢弃”只计数；候选按批进例外清单（点“看候选”把下方例外清单筛到该批）。无例外时整块不出现。数据只有计数与文件哈希。
function ScreenTable({ data, error, onBatch }) {
  if (error) return <div className="err" role="alert">初筛结果加载失败：{error}</div>;
  if (!data?.items?.length) return null;
  const n = (v, cls) => (v > 0 ? <span className={`u-chip ${cls}`}>{v}</span> : <span className="sub">0</span>);
  return (
    <section className="pnl pad" aria-label="初筛">
      <div className="sb"><h2 className="h2">初筛</h2>
        <span className="sub">只列例外 · 近 30 天丢弃 {data.dropped} 条（只计数）</span></div>
      <div className="tbl-wrap">
        <table className="tbl">
          <thead><tr><th>回传批次</th><th>条数</th><th>候选</th><th>待核对</th><th>含指令性文字</th><th>丢弃</th><th>初筛</th><th /></tr></thead>
          <tbody>
            {data.items.map((r) => (
              <tr key={r.batch}>
                <td className="mono">{r.batch}</td>
                <td className="mono">{r.items}</td>
                <td>{n(r.candidate, "c-a")}</td>
                <td>{n(r.pending, "c-a")}</td>
                <td>{n(r.instruction, "c-r")}</td>
                <td className="mono sub">{r.dropped}</td>
                <td className="mono sub">{when(r.at)}</td>
                <td>{r.candidate > 0 && <button className="u-btn sm" type="button" onClick={() => onBatch(r.batch)}>看候选</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

// 六期 #2036（v10 data-kc-exc）：例外清单——入库流水线自动处理不了的事，默认按 Agent 建议；
// 例外（核验失败等）、下发包异常、投毒三类 + 未处理 / 全部筛选；批量 确认（按 Agent 建议放行）/ 退回（撤回）走 #2040 批量接口，
// 只处理版本例外；归档 / 转派不适用于例外，置灰并说明。
// 后端字段约定（/api/kb/ingest/exceptions 的 items 逐条）：id 编号、done 是否已处理、agent_advice Agent 建议；缺则显示“待后端补字段”。
// #2040：后端每项带 group（exc / pack / poison；整批拒收归下发包异常），没有时按 kind 推断
const excKind = (r) => r.group || (/pack/.test(r.kind || "") ? "pack" : /poison/.test(r.kind || "") ? "poison" : "exc");
const EXC_FILTERS = [
  ["exc", "例外", (r) => excKind(r) === "exc"], ["pack", "下发包异常", (r) => excKind(r) === "pack"], ["poison", "投毒", (r) => excKind(r) === "poison"],
  ["open", "未处理", (r) => !r.done], ["all", "全部", () => true],
];

// #2163（总成 6.0 第 6 条）：改用知识中心公用列表组件——筛选、搜索、页码写进地址（eq / ef / ep），刷新或分享不丢
const EXC_ACTIONS = ["确认", "退回", "归档", "转派"];

function ExceptionList({ items, error, batch, onBatch, onReload }) {
  const rowsAll = (items || []).map((r, i) => ({ ...r, _id: r.id ?? `E-${i + 1}` }));
  const rows = batch ? rowsAll.filter((r) => r.batch === batch) : rowsAll;
  const list = useKbList({ rows, prefix: "e", filters: EXC_FILTERS, defaultFilter: "open",
    text: (r) => `${r._id} ${r.batch || ""} ${r.doc_id || ""} ${r.reason || ""} ${r.label || ""}` });
  const bulk = (run, label, action, picked) => run(`批量${label}`, picked.length, async () => {
    const r = await api.kbIngestBatch({ action, ids: picked });
    const skip = r.skipped?.length ? `，跳过 ${r.skipped.length} 条（${r.skipped.map((x) => `${x.id}：${x.reason}`).join("；")}）` : "";
    return `已${label} ${r.done.length} 条${skip}`;
  });
  return (
    <section className="pnl pad" aria-label="例外清单">
      <div className="sb"><h2 className="h2">例外清单</h2><span className="sub">知识入库唯一人工入口 · 默认按 Agent 建议</span></div>
      {error && <div className="err" role="alert">{error}</div>}
      <KbTable list={list} label="例外清单表" rowKey={(r) => r._id} pickable={() => true} pickAllLabel="全选当前筛选结果"
        pickLabel={(r) => `选择例外 ${r._id}`} actions={EXC_ACTIONS} onDone={onReload}
        search={{ label: "搜索例外", placeholder: "搜索批次、条目" }}
        tools={batch && <><span className="u-chip c-a">只看批次 {batch}</span><button type="button" className="u-btn sm ghost" onClick={() => onBatch("")}>清除</button></>}
        batch={({ rows: sel, run, busy }) => {
          // 只有未处理的版本例外能批量放行 / 撤回（6.10“处理例外”：放行 / 撤回）；批次例外逐条处理；归档、转派不适用于例外，置灰说明
          const picked = sel.filter((r) => r && r.version_id && !r.done).map((r) => r._id);
          return <>
            <button type="button" className="u-btn sm" disabled={busy || !picked.length} title="按 Agent 建议放行；只处理版本例外"
              onClick={() => bulk(run, "确认", "confirm", picked)}>确认</button>
            <button type="button" className="u-btn sm" disabled={busy || !picked.length} title="撤回；只处理版本例外"
              onClick={() => bulk(run, "退回", "return", picked)}>退回</button>
            <button type="button" className="u-btn sm" disabled title="例外不归档：放行或撤回后自然出清单">归档</button>
            <button type="button" className="u-btn sm" disabled title="例外只由知识管理员处理，不转派">转派</button>
          </>;
        }}
        head={<><th>编号</th><th>批次</th><th>条</th><th>原因</th><th>Agent 建议</th><th /></>}
        empty={items ? <EmptyState title="没有符合条件的例外">例外已处理完，或换个筛选再看。</EmptyState> : <Loading what="例外清单" />}
        row={(r, pick) => (
          <tr key={r._id}>
            {pick}
            <td className="mono">{r._id}</td>
            <td className="mono">{r.batch || "—"}</td>
            <td className="mono">{r.doc_id ? `${r.doc_id}${r.version ? ` v${r.version}` : ""}` : "—"}</td>
            <td><span className="u-chip c-n">{r.label}</span>{r.reason && <div className="sub">{r.reason}</div>}</td>
            <td>{r.done ? <span className="u-chip c-g">已处理</span> : r.agent_advice || <span className="sub">待后端补字段</span>}</td>
            <td>
              <Link className="u-btn sm pri" to={r.version_id ? `/kb/card/version?${r.tab ? `tab=${r.tab}&` : ""}version=${r.version_id}` : "/my-tasks"}>处理</Link>
              {excKind(r) === "pack" && <>{" "}<Link className="u-btn sm" to={`/kb/sources?pack=${encodeURIComponent(r.batch || "")}`}>看包</Link></>}
              {excKind(r) === "poison" && <>{" "}<Link className="u-btn sm" to="/kb/poison">评估</Link></>}
            </td>
          </tr>
        )} />
    </section>
  );
}

export default function KbBatches() {
  const [list, setList] = useState(null);
  const [sources, setSources] = useState({ dirs: [], questions: [] });
  const [sourcesError, setSourcesError] = useState("");
  const [error, setError] = useState(null);
  const [exc, setExc] = useState(null);
  const [excErr, setExcErr] = useState("");
  const [excBatch, setExcBatch] = useState("");
  const [screen, setScreen] = useState(null);
  const [screenErr, setScreenErr] = useState("");

  const load = useCallback(() => api.kbBatches().then(setList).catch(setError), []);

  const [rerunMsg, setRerunMsg] = useState(null);

  const loadExc = useCallback(() => api.kbIngestExceptions().then((d) => setExc(d?.items || []))
    .catch((e) => setExcErr(`例外清单加载失败：${e.message}`)), []);

  useEffect(() => {
    load();
    loadExc();
    api.kbBatchScreen().then(setScreen).catch((e) => setScreenErr(e.message));
    api.kbBatchSources().then(setSources).catch((e) => setSourcesError(e.message));   // A158：失败不当成“没有可选目录”
  }, [load, loadExc]);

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
  const nExc = (b) => (b.path ? (exc || []).filter((r) => !r.done && r.batch === b.path).length : 0);

  return (
    <>
      <PageHeader cap="知识中心 · 知识管理员" title="知识运营" desc="资料仓同步后自动导入，这里看结果；失败的可以重跑。">
        <button className="u-btn sm" type="button" onClick={load}>刷新</button>
      </PageHeader>
      {sourcesError && <div className="err" role="alert">可选资料目录与评测题集加载失败：{sourcesError}</div>}
      <ScreenTable data={screen} error={screenErr} onBatch={setExcBatch} />
      <ExceptionList items={exc} error={excErr} batch={excBatch} onBatch={setExcBatch} onReload={loadExc} />
      <div className="grid-main">
        <section className="pnl pad" aria-label="批次列表">
          <div className="sb"><h2 className="h2">入库批次</h2><span className="sub">{active ? "有批次在跑，每 15 秒自动刷新" : `共 ${list.length} 个`}</span></div>
          {rerunMsg && <div className={rerunMsg.ok ? "sub" : "err"} role="status">{rerunMsg.text}</div>}
          <div className="tbl-wrap">
            <table className="tbl">
              <thead><tr><th>种类</th><th>状态</th><th>批次</th><th>条数</th><th>回归评测</th><th>Agent 抽检</th><th>例外</th><th>计数</th><th>发起人</th><th>发起</th><th>完成</th><th /></tr></thead>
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
                      <td className="mono">{b.counts?.entries ?? b.counts?.total ?? "—"}</td>
                      <td>{b.regression_label || <span className="sub">{b.kind === "eval" ? "—" : "待后端补字段"}</span>}</td>
                      <td className="mono">{b.counts?.sampled ?? <span className="sub">—</span>}</td>
                      <td>{nExc(b) > 0 ? <span className="u-chip c-a">例外 {nExc(b)}</span> : <span className="sub">0</span>}</td>
                      <td><Counts b={b} /></td>
                      <td>{b.created_by}</td>
                      <td className="mono sub">{when(b.created_at)}</td>
                      <td className="mono sub">{when(b.finished_at)}</td>
                      <td>{nExc(b) > 0 && <><button className="u-btn sm" type="button" onClick={() => setExcBatch(b.path)}>处理例外</button>{" "}</>}
                        {b.status === "failed" && b.source === "page" && b.path && b.kind === "import"
                        && <button className="u-btn sm" type="button" onClick={() => rerun(b)}>重跑</button>}
                        <Rollback b={b} onDone={load} setMsg={setRerunMsg} /></td>
                    </tr>
                  );
                })}
                {list.length === 0 && <tr><td colSpan={12}><EmptyState title="还没有批次记录">资料仓同步后会自动导入；急用时在下方手动发起一个批次。</EmptyState></td></tr>}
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
