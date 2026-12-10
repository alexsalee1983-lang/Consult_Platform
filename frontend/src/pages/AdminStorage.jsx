import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { fmtDate, fmtSize } from "../components/kb.jsx";
import { EmptyState, PageHeader, StatusChip } from "../components/kit.jsx";

// #1152 D39（54-v4 第 4 条）：平台管理 › 模板文件与备份。系统管理员只负责模板文件的存储与备份，界面上不经手模板
// （上传、试导出、审批在“规则与阈值 › 公司模板”）。备份超时另出例外卡到“我的任务”。只有版本、大小、摘要和时间。
export default function AdminStorage() {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { api.adminStorage().then(setD).catch(setError); }, []);
  if (!d) return <Loading error={error} what="模板文件与备份" />;
  const b = d.backup;
  const t = d.templates;
  return (
    <>
      <PageHeader cap="平台管理 · 系统管理员" title="模板文件与备份"
        desc="公司模板文件的存储与备份；模板的上传和审批在“规则与阈值 › 公司模板”，这里不经手模板" />
      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <section className="pnl pad" aria-label="备份">
          <h2 className="h2">备份</h2>
          <div className="row" style={{ gap: 8 }}>
            <StatusChip tone={b.overdue ? "danger" : "ok"}>{b.overdue ? "超时" : "正常"}</StatusChip>
            <span>{b.last_success ? `最近成功 ${fmtDate(b.last_success)}` : "还没有成功备份过"}</span>
            <span className="sub">每日备份，保留 {b.keep_days} 天；超过 {b.stale_hours} 小时没有成功备份即出例外卡</span>
          </div>
          {b.overdue && <p className="sub">按运维手册查备份定时任务与日志，手动补跑一次；补跑成功后例外卡自动消失。</p>}
        </section>
        <section className="pnl pad" aria-label="模板文件">
          <h2 className="h2">公司模板文件</h2>
          {!t.storage ? <EmptyState title="对象存储未启用">启用对象存储后，公司模板文件存放在知识区并随平台备份</EmptyState>
            : t.files.length === 0 ? <EmptyState title="还没有模板文件">知识管理员在“规则与阈值 › 公司模板”上传后在这里出现</EmptyState> : (
              <div className="tbl-wrap">
                <table className="tbl">
                  <thead><tr><th>版本</th><th>状态</th><th>大小</th><th>摘要</th><th>上传时间</th><th>存储</th></tr></thead>
                  <tbody>
                    {t.files.map((f) => (
                      <tr key={f.id}>
                        <td className="mono">{f.label}</td>
                        <td>{f.status_name}</td>
                        <td className="mono">{fmtSize(f.size)}</td>
                        <td className="mono">{f.sha}</td>
                        <td>{fmtDate(f.uploaded_at)}</td>
                        <td><StatusChip tone={f.stored ? "ok" : "danger"}>{f.stored ? "在存储里" : "存储里缺文件"}</StatusChip></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
        </section>
      </div>
    </>
  );
}
