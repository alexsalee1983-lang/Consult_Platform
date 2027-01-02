import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { fmtTime } from "../localDate.js";
import { Loading } from "../components/common.jsx";
import { EmptyState, PageHeader, StatusChip } from "../components/kit.jsx";
import { MultiLine } from "../components/V10Charts.jsx";
import { Legend, Spark } from "../components/charts.jsx";
import { CHECKS, reasonOf, statusText } from "../healthNames.js";
import StorageBackup from "./AdminStorage.jsx";   // #1236：模板文件与备份并入本页

// 六期 A142 平台管理 › 运行状况：各组件健康检查一览（取 /api/health）。告警任务视图另见 A153。
// #968（54-v4 P20）：再加网关排队（/api/admin/models 的 queue）与后台任务计数（/api/admin/jobs）。
// 超阈值的只出例外卡到系统管理员“我的任务”，这里供排查时看全貌；不记业务原文。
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

// 六期 G12（BS29）：Prometheus 正在触发的告警（后端经内部网络读，只有告警名、级别、说明和路由模板）。没开 monitoring 时说明原因，不挡住下面
const SEVERITY = { critical: ["严重", "danger"], warning: ["警告", "warn"] };
// 不引 components/kb.jsx 的 fmtDate：那个模块较重，引进来会拖慢首屏（selftest54 页签断言会超时）
const fmtDate = (at) => fmtTime(at, { short: true, empty: "—" });   // A185：统一北京时间
const ALERT_LABEL_NAMES = { route: "接口", service: "上游", kind: "类型", source: "来源" };

// #2431：告警只取一次，计数行（正在触发的告警）与下面的告警表共用
function useAlerts() {
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    setError("");
    setD(null);
    api.adminAlerts().then(setD).catch((e) => setError(e.message || String(e)));
  }, []);
  useEffect(load, [load]);
  return { d, error, load };
}

function FiringAlerts({ d, error, load }) {
  if (error) return <div className="pnl pad err" role="alert">告警加载失败：{error} <button type="button" className="u-btn sm" onClick={load}>重试</button></div>;
  if (!d) return <Loading what="正在触发的告警" />;
  const alerts = d.alerts || [];
  return (
    <section className="pnl pad" aria-label="正在触发的告警">
      <div className="row">
        <h2 className="h2">正在触发的告警</h2>
        {d.available && <StatusChip tone={alerts.length ? "danger" : "ok"}>{alerts.length ? `${alerts.length} 条` : "没有"}</StatusChip>}
        <button type="button" className="u-btn sm ml-a" onClick={load}>刷新</button>
      </div>
      {!d.available ? (
        <p className="sub">{d.configured ? `监控连不上（${d.error || "未知原因"}），按 docs/监控.md 检查 prometheus 容器` : "未接入监控：部署机 .env 设 COMPOSE_PROFILES=monitoring 后重启"}</p>
      ) : alerts.length === 0 ? <p className="sub">没有正在触发的告警</p> : (
        <div className="tbl-wrap">
        <table className="tbl">
          <thead><tr><th>告警</th><th>级别</th><th>说明</th><th>对象</th><th>开始时间</th></tr></thead>
          <tbody>
            {alerts.map((a, i) => {
              const [sev, tone] = SEVERITY[a.severity] || [a.severity || "—", "muted"];
              return (
                <tr key={`${a.name}:${i}`}>
                  <td>{a.name}</td>
                  <td><StatusChip tone={tone}>{sev}</StatusChip></td>
                  <td>{a.summary || "—"}</td>
                  <td className="mono">{Object.entries(a.labels || {}).map(([k, v]) => `${ALERT_LABEL_NAMES[k] || k} ${v}`).join("；") || "—"}</td>
                  <td className="mono">{fmtDate(a.active_at)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        </div>
      )}
    </section>
  );
}

// 网关排队与后台任务：两个接口一起取，失败给原因和重试，不挡住上面的组件状况
// #1152 D39：“自检”排一个 system.selfcheck 任务；失败任务逐条“重试”（原命令行可做，界面补上）
function QueueAndJobs() {
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const load = useCallback(() => {
    setError("");
    setD(null);
    Promise.all([api.adminModels(), api.adminJobs()])
      .then(([models, jobs]) => setD({ queue: models.queue, jobs }))
      .catch((e) => setError(e.message || String(e)));
  }, []);
  useEffect(load, [load]);
  const run = (p, ok) => p.then((r) => { setMsg(ok(r)); load(); }).catch((e) => setMsg(`操作失败：${e.message || e}`));
  const selfcheck = () => run(api.adminSelfcheck(), (r) => `已排自检任务 #${r.job_id}，完成后在下面的后台任务计数里看结果`);
  const retry = (id) => run(api.adminRetryJob(id), () => `已重新排队 #${id}`);
  if (error) return (
    <div className="pnl pad err" role="alert">排队与后台任务加载失败：{error} <button type="button" className="u-btn sm" onClick={load}>重试</button></div>
  );
  if (!d) return <Loading what="排队与后台任务" />;
  const q = d.queue || { waiting: 0, oldest_seconds: 0, alert: 0, alert_seconds: 0 };
  const over = q.waiting > 0 && (q.waiting >= q.alert || q.oldest_seconds >= q.alert_seconds);
  const kinds = Object.entries(d.jobs?.summary || {});
  const failed = (d.jobs?.recent || []).filter((j) => j.status === "failed");
  return (
    <>
      <section className="pnl pad" aria-label="网关排队">
        <h2 className="h2">网关排队</h2>
        <div className="row">
          <b className="mono">{q.waiting} / {q.alert}</b>
          <StatusChip tone={over ? "danger" : "ok"}>{over ? "超阈值" : "正常"}</StatusChip>
          <span className="sub">{q.waiting ? `最久已等 ${secs(q.oldest_seconds)}（阈值 ${q.alert_seconds} 秒）` : "没有排队"}</span>
          <button type="button" className="u-btn sm" onClick={load}>刷新</button>
        </div>
      </section>
      <section className="pnl pad" aria-label="后台任务">
        <div className="row">
          <h2 className="h2">后台任务</h2>
          <button type="button" className="u-btn sm ml-a" onClick={selfcheck}>自检</button>
        </div>
        {msg && <p className="sub" role="status">{msg}</p>}
        {kinds.length === 0 ? <EmptyState title="还没有后台任务">解析、向量化、删除等任务运行后在这里计数</EmptyState> : (
          <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>任务类型</th>{Object.values(JOB_STATUS).map((s) => <th key={s}>{s}</th>)}</tr></thead>
            <tbody>
              {kinds.map(([kind, s]) => (
                <tr key={kind}>
                  <td className="mono">{kind}</td>
                  {Object.keys(JOB_STATUS).map((k) => (
                    <td key={k} className={`mono${k === "failed" && s[k] ? " tx-r" : ""}`}>{s[k] || 0}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        )}
      </section>
      {failed.length > 0 && (
        <section className="pnl pad" aria-label="失败任务">
          <h2 className="h2">失败任务（最近 50 个任务里）</h2>
          <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>任务</th><th>类型</th><th>尝试</th><th>最近错误</th><th /></tr></thead>
            <tbody>
              {failed.map((j) => (
                <tr key={j.id}>
                  <td className="mono">#{j.id}</td>
                  <td className="mono">{j.kind}</td>
                  <td className="mono">{j.attempts} / {j.max_attempts}</td>
                  <td>{j.last_error || "—"}</td>
                  <td><button type="button" className="u-btn sm" onClick={() => retry(j.id)}>重试</button></td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        </section>
      )}
    </>
  );
}

// 六期 A192（#1435，54-v4 平台管理 › 运行状况）：四个计数 + 近 7 天小趋势（取 /api/admin/status-trend，图表复用 charts.jsx Spark）。
// 网关排队只有当前值（排队不落库），超阈值标琥珀；其余三项按北京时间逐日计数。
// #2431（60-v10 padmin）：四项改为 今日请求 / 后台任务（今天，含失败）/ 网关调用（今天，含机密级拒绝与排队）/ 正在触发的告警；
// 有失败、排队超阈值、有告警的标琥珀。告警计数取页面已取的 alerts（未取到时显示“—”）。
export function StatusTiles({ alerts }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    setError("");
    setD(null);
    api.adminStatusTrend().then(setD).catch((e) => setError(e.message || String(e)));
  }, []);
  useEffect(load, [load]);
  if (error) return <div className="pnl pad err" role="alert">运行计数加载失败：{error} <button type="button" className="u-btn sm" onClick={load}>重试</button></div>;
  if (!d) return <Loading what="运行计数" />;
  const last = (xs) => xs[xs.length - 1] ?? 0;
  const q = d.queue || { waiting: 0, alert: 0 };
  const failed = last(d.job_failed);
  const queueHot = q.alert > 0 && q.waiting >= q.alert;
  const firing = alerts?.available ? (alerts.alerts || []).length : null;
  const alertNote = !alerts ? "" : alerts.available ? "" : alerts.configured ? "监控连不上" : "未接入监控";
  // [标题, 数值, 近 7 天序列, 标琥珀, 补充说明]
  const tiles = [
    ["今日请求", d.requests_today ?? "—", null, false, "本进程接口请求"],
    ["后台任务（今天）", last(d.job_finished || []), d.job_finished, failed > 0, `失败 ${failed}`],
    ["网关调用（今天）", last(d.llm_calls), d.llm_calls, queueHot,
      `拒绝 ${last(d.guard_blocks)}（机密级） · 排队 ${q.waiting} / ${q.alert}`],
    ["正在触发的告警", firing ?? "—", null, firing > 0, alertNote],
  ];
  // #2037（60-v10 padmin 运行状况）：接口 p95 近 24 小时逐时，超阈值标红；后端 api_p95 / p95_alert_ms 未到时只画底线（后端字段 #2043）
  const p95 = (d.api_p95 || []).map((x) => ({ label: x.hour, value: x.ms }));
  const hot = p95.filter((x) => d.p95_alert_ms && x.value > d.p95_alert_ms);
  // #2449（v10 padmin）：两条折线——全部接口 p95 + 我的任务 p95（后端 api_p95_tasks，只算 /api/my-tasks）
  const tasks = (d.api_p95_tasks || []).map((x) => x.ms);
  const p95Series = [{ label: "全部接口 p95", values: p95.map((x) => x.value), color: "var(--cyan)" },
    ...(d.api_p95_tasks ? [{ label: "我的任务 p95", values: tasks, color: "var(--ok)" }] : [])];
  return (
    <>
    <div className="kpis" aria-label="运行计数">
      {tiles.map(([label, v, series, warn, note]) => (
        <div key={label} className={warn ? "pnl pad bd-a" : "pnl pad"}>
          <div className="sub">{label}</div>
          <div className="row g8">
            <b className="kpi-v">{v}</b>
            {series && <div className="ml-a w-spark"><Spark values={series} w={110} h={28} area={false} label={`${label}近 7 天（${d.days[0]}～${last(d.days)}）`} /></div>}
          </div>
          {note && <div className="sub">{note}</div>}
        </div>
      ))}
    </div>
    <section className="pnl pad" aria-label="接口 p95">
      <div className="row g6 wrap mb8"><h3 className="h2">接口 p95 · 近 24 小时</h3><span className="sub">超阈值告警</span></div>
      <MultiLine label="接口 p95 近 24 小时" x={p95.map((x) => x.label)} series={p95Series} line={d.p95_alert_ms} unit=" 毫秒" />
      <Legend parts={[...p95Series.map((s) => ({ label: s.label, color: s.color, value: `${last(s.values) ?? 0} 毫秒` })),
        ...(d.p95_alert_ms ? [{ label: "阈值", color: "var(--amber)", value: `${d.p95_alert_ms} 毫秒` }] : [])]} />
      <div className="sub mt6"><b>结论：</b>{!d.api_p95 ? "待后端补接口 p95 字段" : hot.length ? `${hot.map((x) => x.label).join("、")} 超阈值，告警已进你的任务` : "近 24 小时都在阈值以下"}。</div>
    </section>
    </>
  );
}

export default function AdminStatus() {
  const [h, setH] = useState(null);
  const [error, setError] = useState(null);
  const alerts = useAlerts();
  useEffect(() => { api.health().then(setH).catch(setError); }, []);
  if (!h) return <Loading error={error} />;
  return (
    <>
      <PageHeader cap="系统 · 系统管理员" title="平台管理" desc={`运行状况 · ${h.status === "ok" ? "全部组件正常" : "有组件异常，请按运维手册排查"}`} />
      <div className="col g12">
      <StatusTiles alerts={alerts.d} />
      {/* issue 2621（v10.2 padmin run）：演示只有 4 个关键数 + p95；组件状况、告警、排队与任务、存储与备份是实际运维功能，折叠保留；
          有组件异常或告警在触发时默认展开 */}
      <details className="pnl pad" aria-label="运行明细" open={h.status !== "ok" || (alerts.d?.alerts || []).length > 0}>
      <summary className="h2">运行明细：组件状况 · 告警 · 排队与任务 · 存储与备份</summary>
      <div className="col g12 mt12">
      <div className="tbl-wrap">
      <table className="tbl" aria-label="组件状况">
        <thead><tr><th>组件</th><th>状态</th></tr></thead>
        <tbody>
          {Object.entries(h.checks || {}).map(([k, v]) => {
            const [label, tone] = checkState(v);
            return <tr key={k}><td>{CHECKS[k] || k}</td><td><StatusChip tone={tone}>{tone === "danger" ? statusText(v, reasonOf(h, k)) : label}</StatusChip></td></tr>;
          })}
        </tbody>
      </table>
      </div>
      <FiringAlerts {...alerts} />
      <QueueAndJobs />
      <StorageBackup />
      </div>
      </details>
      </div>
    </>
  );
}
