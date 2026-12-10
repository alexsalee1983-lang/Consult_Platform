// 六期 D37（#1142，负责人选 A）：咨询业务负责人的审计只读入口——只看哈希链状态与失败条目摘要，不含记录原文；
// 哈希链校验失败任务卡点开即到这里。完整审计日志仍只给安全审计员。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { PageHeader, StatusChip } from "../components/kit.jsx";
import { Loading } from "../components/common.jsx";

function fmt(at) {
  return new Date(at).toLocaleString("zh-CN", { hour12: false });
}

export default function AuditChain() {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => { api.auditChainStatus().then(setStatus, (e) => setError(e.message || "加载失败")); }, []);
  const auto = status?.auto;
  const alert = status?.alert;
  return (
    <div className="col g12">
      <PageHeader cap="系统 · 业务负责人只读" title="审计哈希链状态" desc="只读：校验状态与失败条目摘要，不含记录内容；详细复核由安全审计员在审计日志页进行。" />
      {error && <div className="err" role="alert">{error}</div>}
      {!status && !error && <Loading />}
      {status && (
        <section className="pnl pad col g8" aria-label="哈希链状态">
          <div className="sb"><h2 className="h2">当前状态</h2>
            <StatusChip tone={alert ? "danger" : "ok"}>{alert ? "发现问题" : "完整"}</StatusChip></div>
          {alert && (
            <div className="blocked" role="alert">
              <b className="err">校验失败：{alert.error_id ? `第 ${alert.error_id} 条记录起对不上` : "链头或创世记录对不上"}（{fmt(alert.at)}）</b>
              <div className="sub">审计记录可能被改动、删除或插入。请指定调查人并决定是否通报；下一次校验通过（例如从备份恢复后）即自动解除。</div>
            </div>
          )}
          <div className="sub" aria-label="最近自动校验">
            最近自动校验（每小时）：{auto
              ? <>{fmt(auto.at)}　<StatusChip tone={auto.ok ? "ok" : "danger"}>{auto.ok ? "完整" : "发现问题"}</StatusChip>
                {auto.checked != null && `\u3000链上 ${auto.checked} 条`}</>
              : "近 7 天没有记录（请确认后台任务在运行）"}
          </div>
        </section>
      )}
    </div>
  );
}
