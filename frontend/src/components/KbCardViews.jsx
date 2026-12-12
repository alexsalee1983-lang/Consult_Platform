// 六期 #1234 K2（总成 2.3 任务卡 → 卡内处理）：超期汇总、来源确认、批次合并三类卡在单卡处理页里办完，
// 不再落到旧审批队列八页签。只显示编号、标题、计数与派给谁，不含检索原文和交付件正文。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { Loading } from "./common.jsx";
import { EmptyState } from "./kit.jsx";
import { Group } from "./SourceConfirm.jsx";
import { ReviewActions, SampleActions } from "../pages/KbReview.jsx";

// 加载、出错、空三态；load 变了就重取
function useLoad(load) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const run = useCallback(() => { setError(null); return load().then(setData, setError); }, [load]);
  useEffect(() => { run(); }, [run]);
  return { data, error, run };
}

function Fail({ error, onRetry }) {
  return <><Loading error={error} /><button type="button" className="btn sm" onClick={onRetry}>重试</button></>;
}

// 超期汇总（咨询业务负责人督办）：卡上带明细，按已等天数排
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

function BatchRow({ row, kind, onDone }) {
  const [v, setV] = useState(null);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState(null);
  function toggle() {
    setOpen(!open);
    if (!open && !v) api.kbVersion(row.id).then(setV, setError);
  }
  const Actions = REVIEW.has(kind) ? ReviewActions : SampleActions;
  return (
    <li className="col g6">
      <div className="sb">
        <span><span className="mono sub">{row.doc_id}</span> {row.title}</span>
        <button type="button" className="btn sm" aria-expanded={open} onClick={toggle}>{open ? "收起" : "逐条审"}</button>
      </div>
      {open && (error ? <Loading error={error} /> : !v ? <Loading /> : (
        <div className="col g6">
          {v.source_detail && <div className="sub">来源：{v.source_detail}</div>}
          <Actions v={v} onDone={() => onDone(row.id)} />
        </div>
      ))}
    </li>
  );
}

// 批次合并卡（同一入库批次聚成一张）：在卡里逐条审，全部办完回我的任务
export function BatchView({ kind, batch, onAllDone }) {
  const load = useCallback(() => (BATCH_LOAD[kind] ? BATCH_LOAD[kind](batch) : Promise.resolve([])), [kind, batch]);
  const { data, error, run } = useLoad(load);
  const [done, setDone] = useState(() => new Set());
  if (!BATCH_LOAD[kind]) return <EmptyState title="没有这类批次卡">请从我的任务的卡片进入。</EmptyState>;
  if (error) return <Fail error={error} onRetry={run} />;
  if (data === null) return <Loading />;
  const rest = data.filter((r) => !done.has(r.id));
  const finish = (id) => {
    const left = rest.filter((r) => r.id !== id);
    setDone((s) => new Set(s).add(id));
    if (!left.length) onAllDone();
  };
  if (!rest.length) return <EmptyState title="这一批已处理或已不在待办里">回我的任务看其他待办。</EmptyState>;
  return (
    <section className="pnl pad g8" aria-label={`批次 ${batch}`}>
      <div className="sb"><h2 className="h2">批次 <span className="mono">{batch}</span></h2><span className="sub">还剩 {rest.length} 条</span></div>
      <ul className="lst">{rest.map((r) => <BatchRow key={r.id} row={r} kind={kind} onDone={finish} />)}</ul>
    </section>
  );
}
