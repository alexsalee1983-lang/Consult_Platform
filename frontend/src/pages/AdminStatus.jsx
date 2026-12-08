import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { PageHeader, StatusChip } from "../components/kit.jsx";

// 六期 A142 平台管理 › 运行状况：各组件健康检查一览（取 /api/health）。告警任务视图另见 A153。
const CHECKS = { database: "数据库", redis: "缓存", object_storage: "对象存储", worker: "后台任务", llm: "大模型", embedding: "向量服务" };

export function checkState(v) {
  const s = String(v);
  if (s === "ok") return ["正常", "ok"];
  if (s === "configured") return ["已接入", "ok"];
  if (s.startsWith("demo")) return ["演示模式", "muted"];
  if (s.startsWith("not enabled")) return ["未启用", "muted"];
  return ["异常", "danger"];
}

export default function AdminStatus() {
  const [h, setH] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { api.health().then(setH).catch(setError); }, []);
  if (!h) return <Loading error={error} />;
  return (
    <>
      <PageHeader cap="平台管理 · 系统管理员" title="运行状况" desc={h.status === "ok" ? "全部组件正常" : "有组件异常，请按运维手册排查"} />
      <div className="tbl-wrap">
      <table className="tbl" aria-label="组件状况">
        <thead><tr><th>组件</th><th>状态</th></tr></thead>
        <tbody>
          {Object.entries(h.checks || {}).map(([k, v]) => {
            const [label, tone] = checkState(v);
            return <tr key={k}><td>{CHECKS[k] || k}</td><td><StatusChip tone={tone}>{label}</StatusChip></td></tr>;
          })}
        </tbody>
      </table>
      </div>
    </>
  );
}
