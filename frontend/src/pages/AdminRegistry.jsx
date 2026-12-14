import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { EmptyState, StatusChip } from "../components/kit.jsx";
import { fmtTime } from "../localDate.js";

// #1205（#1196 拆单）：平台管理 › 运行配置页接上两块只读后端（系统管理员）——
// ① 五期 F7 回归评测门（/api/admin/config-registry/eval-gate）：门开没开、上一基线、最近 10 次结论（只有指标、题号与理由）；
// ② Agent × 工具授权矩阵（/api/admin/agent-grants）：只读，改授权走迁移和代码审阅。
const VERDICT = { passed: ["通过", "ok"], regressed: ["退化", "danger"], skipped: ["跳过", "muted"], error: ["出错", "warn"] };
const TRIGGER = { change: "知识或提示词变更", runtime: "运行配置改动" };
const pct = (v) => (v == null ? "—" : `${Math.round(v * 1000) / 10}%`);
const when = (s) => fmtTime(s);
const SIDE = { delivery: "交付侧", knowledge: "知识侧" };

function useLoad(fn) {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { Promise.resolve().then(fn).then(setD, setError); }, [fn]);
  return [d, error];
}

function Metrics({ m }) {
  if (!m) return "—";
  return `Agent 通过率 ${pct(m.agent_pass_rate)} · 红线未过 ${m.redline_failed ?? 0} 题 · 依据准确率 ${pct(m.kb_accuracy)}`;
}

export function EvalGate() {
  const [d, error] = useLoad(api.evalGate);
  if (error) return <Loading error={error} />;
  if (!d) return <Loading what="回归评测门" />;
  return (
    <section className="pnl pad" aria-label="回归评测门">
      <h2 className="h2">回归评测门 <StatusChip tone={d.enabled ? "ok" : "muted"}>{d.enabled ? "已开启" : "未开启"}</StatusChip></h2>
      <div className="sub">知识、提示词或运行配置变更后自动跑回归评测，任一指标比基线差即判退化并出质量事件；只显示指标、题号与理由。</div>
      <div className="sub">当前基线：{d.baseline ? <>{when(d.baseline.at)} · <Metrics m={d.baseline.metrics} /></> : "还没有基线（首次通过的评测即成为基线）"}</div>
      {!d.recent?.length ? <EmptyState title="还没有评测记录">变更触发评测后在这里看结论。</EmptyState> : (
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>时间</th><th>触发</th><th>结论</th><th>指标</th><th>理由</th></tr></thead>
            <tbody>
              {d.recent.map((r, i) => {
                const [label, tone] = VERDICT[r.verdict] || [r.verdict || "—", "muted"];
                return (
                  <tr key={`${r.at}-${i}`}>
                    <td className="sub">{when(r.at)}</td>
                    <td>{TRIGGER[r.trigger] || r.trigger}{r.version != null ? `（版本 ${r.version}）` : ""}</td>
                    <td><StatusChip tone={tone}>{label}</StatusChip></td>
                    <td className="sub"><Metrics m={r.metrics} /></td>
                    <td>{(r.reasons || []).join("；") || r.note || "—"}</td>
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

export function AgentGrants() {
  const [rows, error] = useLoad(api.agentGrants);
  if (error) return <Loading error={error} />;
  if (!rows) return <Loading what="授权矩阵" />;
  return (
    <section className="pnl pad" aria-label="Agent 工具授权">
      <h2 className="h2">Agent × 工具授权（只读）</h2>
      <div className="sub">改授权走数据库迁移和代码审阅，这里只供核对；提示词与授权表不一致时在“提示”列标出。</div>
      {!rows.length ? <EmptyState title="还没有登记 Agent">Agent 授权由数据库迁移写入，升级到最新版本后在这里核对。</EmptyState> : (
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>Agent</th><th>侧</th><th>状态</th><th>授权工具</th><th>提示词版本</th><th>提示</th></tr></thead>
            <tbody>
              {rows.map((a) => (
                <tr key={a.agent}>
                  <td title={a.agent}>{a.name || a.agent}</td>
                  <td>{SIDE[a.side] || a.side}</td>
                  <td>{!a.enabled ? <StatusChip tone="muted">停用</StatusChip>
                    : a.ready ? <StatusChip tone="ok">就绪</StatusChip>
                      : <StatusChip tone="warn" title={a.reason}>未就绪</StatusChip>}</td>
                  <td className="mono">{(a.tools || []).join("、") || "—"}</td>
                  <td className="mono">{a.prompt_version || "—"}</td>
                  <td className="sub">{[!a.ready && a.enabled ? a.reason : "", ...(a.md_notes || [])].filter(Boolean).join("；") || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
