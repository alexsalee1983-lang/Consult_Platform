import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { PageHeader } from "../components/kit.jsx";

// 六期 A151：安全审计员只读核对删除记录（是否按期、是否双人：发起人≠确认人）。
// 只有编号、项目代号、类型、日期、发起人/确认人、是否逾期、备份清除期限；不含文号、计数和资料内容。
export default function AuditDeletions() {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => { api.auditDeletions().then(setRows).catch((e) => setError(e.message)); }, []);
  const who = (u) => (u === "platform" ? "平台" : u || "—");

  return (
    <div className="col g12">
      <PageHeader cap="安全审计 · 只读" title="删除记录" />
      <div className="sub">核对项目资料删除是否按期完成、发起人与确认人是否为不同的人。逾期指未完成且已过应完成日，或晚于应完成日完成。</div>
      {error && <div className="err" role="alert">{error}</div>}
      {!rows && !error && <Loading inline />}
      {rows && !rows.length && <section className="pnl pad sub">没有删除记录。</section>}
      {rows?.length > 0 && (
        <section className="pnl pad" aria-label="删除记录列表">
          <div className="tbl-wrap">
            <table className="tbl">
            <thead>
              <tr><th>编号</th><th>项目代号</th><th>类型</th><th>状态</th><th>发起日</th><th>应完成</th><th>实际完成</th>
                <th>发起人</th><th>确认人</th><th>备份清除期限</th></tr>
            </thead>
            <tbody>
              {rows.map((d) => (
                <tr key={d.id} aria-label={`删除记录 ${d.id}`}>
                  <td className="mono">#{d.id}</td>
                  <td className="mono">{d.project_code}</td>
                  <td>{d.kind_name}</td>
                  <td>{d.status_name}{d.overdue && <> <span className="u-chip c-r">逾期</span></>}</td>
                  <td>{d.requested_on || "—"}</td>
                  <td>{d.due_by}</td>
                  <td>{d.completed_on || "—"}</td>
                  <td>{who(d.requested_by)}</td>
                  <td>{who(d.confirmed_by)}{d.same_person && <> <span className="u-chip c-a">发起人=确认人</span></>}</td>
                  <td>{d.backups_purged_by || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table></div>
        </section>
      )}
    </div>
  );
}
