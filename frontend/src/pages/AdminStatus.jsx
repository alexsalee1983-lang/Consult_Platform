import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { EmptyState, PageHeader, StatusChip } from "../components/kit.jsx";

// 六期 A142 平台管理 › 运行状况：各组件健康检查一览（取 /api/health）。告警任务视图另见 A153。
// #968（54-v4 P20）：再加网关排队（/api/admin/models 的 queue）与后台任务计数（/api/admin/jobs）。
// 超阈值的只出例外卡到系统管理员“我的任务”，这里供排查时看全貌；不记业务原文。
const CHECKS = { database: "数据库", kb_database: "知识区数据库", redis: "缓存", object_storage: "对象存储", worker: "后台任务",
  llm: "大模型", embedding: "向量服务", rerank: "重排服务" };
const JOB_STATUS = { queued: "排队", running: "运行中", done: "完成", failed: "失败" };
const secs = (s) => (s >= 60 ? `${Math.floor(s / 60)} 分钟` : `${Math.floor(s)} 秒`);

export function checkState(v) {
  const s = String(v);
  if (s === "ok") return ["正常", "ok"];
  if (s === "configured") return ["已接入", "ok"];
  if (s.startsWith("demo")) return ["演示模式", "muted"];
  if (s.startsWith("not enabled")) return ["未启用", "muted"];
  return ["异常", "danger"];
}

// 网关排队与后台任务：两个接口一起取，失败给原因和重试，不挡住上面的组件状况
function QueueAndJobs() {
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    setError("");
    setD(null);
    Promise.all([api.adminModels(), api.adminJobs()])
      .then(([models, jobs]) => setD({ queue: models.queue, jobs }))
      .catch((e) => setError(e.message || String(e)));
  }, []);
  useEffect(load, [load]);
  if (error) return (
    <div className="pnl pad err" role="alert">排队与后台任务加载失败：{error} <button type="button" className="btn sm" onClick={load}>重试</button></div>
  );
  if (!d) return <Loading what="排队与后台任务" />;
  const q = d.queue || { waiting: 0, oldest_seconds: 0, alert: 0, alert_seconds: 0 };
  const over = q.waiting > 0 && (q.waiting >= q.alert || q.oldest_seconds >= q.alert_seconds);
  const kinds = Object.entries(d.jobs?.summary || {});
  return (
    <>
      <section className="pnl pad" aria-label="网关排队">
        <h2 className="h2">网关排队</h2>
        <div className="row" style={{ gap: 8 }}>
          <b className="mono">{q.waiting} / {q.alert}</b>
          <StatusChip tone={over ? "danger" : "ok"}>{over ? "超阈值" : "正常"}</StatusChip>
          <span className="sub">{q.waiting ? `最久已等 ${secs(q.oldest_seconds)}（阈值 ${q.alert_seconds} 秒）` : "没有排队"}</span>
          <button type="button" className="btn sm" onClick={load}>刷新</button>
        </div>
      </section>
      <section className="pnl pad" aria-label="后台任务">
        <h2 className="h2">后台任务</h2>
        {kinds.length === 0 ? <EmptyState title="还没有后台任务">解析、向量化、删除等任务运行后在这里计数</EmptyState> : (
          <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>任务类型</th>{Object.values(JOB_STATUS).map((s) => <th key={s}>{s}</th>)}</tr></thead>
            <tbody>
              {kinds.map(([kind, s]) => (
                <tr key={kind}>
                  <td className="mono">{kind}</td>
                  {Object.keys(JOB_STATUS).map((k) => (
                    <td key={k} className="mono" style={k === "failed" && s[k] ? { color: "var(--crim)" } : undefined}>{s[k] || 0}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        )}
      </section>
    </>
  );
}

export default function AdminStatus() {
  const [h, setH] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { api.health().then(setH).catch(setError); }, []);
  if (!h) return <Loading error={error} />;
  return (
    <>
      <PageHeader cap="平台管理 · 系统管理员" title="运行状况" desc={h.status === "ok" ? "全部组件正常" : "有组件异常，请按运维手册排查"} />
      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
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
      <QueueAndJobs />
      </div>
    </>
  );
}
