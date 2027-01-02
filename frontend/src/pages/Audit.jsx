// 审计日志（安全审计员只读）。六期 A152（#967）：类别、结果、操作中文名从 /api/audit/meta 取；起止日期（默认近 7 天）；
// 按当前筛选导出 CSV；最近自动校验与备份链头下拉；校验失败红条（同时给业务负责人推任务卡）；加载态与空态。
import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api.js";
import { ListBar } from "../components/ListTools.jsx";
import RelLink from "../components/RelLink.jsx";
import { EmptyState, PageHeader, StatusChip } from "../components/kit.jsx";
import { Loading } from "../components/common.jsx";
import { Legend, StackBars } from "../components/charts.jsx";
import { fmtTime } from "../localDate.js";

const PAGE = 50;
const DAY = 86400000;

function fmt(at) {
  return fmtTime(at, { sec: true });
}

function ymd(d) {
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

// 日期框（本地日期）→ 接口时间：起取当天 0 点，止取次日 0 点
export function range(from, to) {
  return {
    since: from ? new Date(`${from}T00:00:00`).toISOString() : "",
    until: to ? new Date(new Date(`${to}T00:00:00`).getTime() + DAY).toISOString() : "",
  };
}

// 详情（JSON 元数据）按键名翻译成“中文：值”，解析不了就原样
export function detailText(detail, keys) {
  try {
    const d = JSON.parse(detail || "{}");
    return Object.entries(d).map(([k, v]) => `${keys[k] || k}：${typeof v === "object" ? JSON.stringify(v) : v}`).join("；");
  } catch {
    return detail;
  }
}

function ChainAlert({ alert }) {
  if (!alert) return null;
  return (
    <div className="blocked" role="alert">
      <b className="err">哈希链校验失败：{alert.error_id ? `第 ${alert.error_id} 条记录起对不上` : "链头或创世记录对不上"}（{fmt(alert.at)}）</b>
      <div className="sub">审计记录可能被改动、删除或插入；业务负责人已收到任务卡。审计员只读，不能修改记录。下一次校验通过后红条自动解除。</div>
    </div>
  );
}

// issue 2621（v10.2 auditlog r2）：页头下一行“哈希链校验通过 | 最近校验 … · 共 N 条”；issue 2628：取后端 /api/audit/status 的 total 与 last（最近一次校验，自动或人工）
export function ChainLine({ status }) {
  const auto = status?.auto;
  const ok = auto ? auto.ok && !status?.alert : null;
  const total = status?.total;
  const last = status?.last || auto;
  return (
    <div className="row wrap sub" aria-label="校验状态">
      <StatusChip tone={ok == null ? undefined : ok ? "ok" : "danger"}>{ok == null ? "近 7 天没有自动校验" : ok ? "哈希链校验通过" : "哈希链校验发现问题"}</StatusChip>
      <span>最近校验 {last ? fmt(last.at) : "—"} · 共 {total != null ? `${Number(total).toLocaleString("zh-CN")} 条` : "—"}</span>
      <span className="t3">校验失败时本页顶部出红条，并给业务负责人推任务卡</span>
    </div>
  );
}

function VerifyPanel({ status, onDone }) {
  const [heads, setHeads] = useState([]);
  const [expect, setExpect] = useState("");
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => { api.auditHeads().then(setHeads, () => setHeads([])); }, []);

  async function run() {
    setBusy(true);
    setError("");
    try {
      setResult(await api.verifyAudit(expect.trim()));
      onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const auto = status?.auto;
  const fromBackup = heads.some((h) => h.head_hash === expect);
  return (
    <details className="pnl pad" aria-label="哈希链校验">{/* issue 2621：v10.2 只有页头一行状态；手动校验与备份链头比对是实际功能，折叠保留 */}
      <summary className="sb"><h2 className="h2">手动校验 · 与备份链头比对</h2>
        {result && <StatusChip tone={result.ok ? "ok" : "danger"}>{result.ok ? "完整" : "发现问题"}</StatusChip>}</summary>
      <div className="sub" aria-label="最近自动校验">
        最近自动校验（每小时）：{auto
          ? <>{fmt(auto.at)}　<StatusChip tone={auto.ok ? "ok" : "danger"}>{auto.ok ? "完整" : "发现问题"}</StatusChip>
            {auto.checked != null && `\u3000链上 ${auto.checked} 条`}</>
          : "近 7 天没有记录（请确认后台任务在运行）"}
      </div>
      <div className="row wrap">
        <label className="field w-l">
          <span>与备份记下的链头比对（可选）</span>
          <select value={fromBackup ? expect : ""} onChange={(e) => setExpect(e.target.value)}>
            <option value="">不比对，只校验链本身</option>
            {heads.map((h) => <option key={h.head_hash} value={h.head_hash}>备份 {h.stamp} · 链头 #{h.head_id ?? "—"}</option>)}
          </select>
        </label>
        <button className="u-btn pri as-e" type="button" onClick={run} disabled={busy || (expect && !/^[0-9a-f]{64}$/.test(expect))}>{busy ? "校验中……" : "校验"}</button>
      </div>
      <details>
        <summary className="sub">高级：手填链头哈希</summary>
        <label className="field">
          <span>链头哈希（64 位十六进制）</span>
          <input className="mono ls0" value={expect} placeholder="64 位十六进制"
            onChange={(e) => setExpect(e.target.value.trim().toLowerCase())} />
        </label>
      </details>
      {error && <div className="err" role="alert">{error}</div>}
      {result && (
        <div role="status" className="col g4">
          {!result.ok && <div className="err">{result.error}{result.error_id ? `（记录 #${result.error_id}）` : ""}</div>}
          <div className="sub">链上记录 {result.checked} 条 · 链启用前的旧记录 {result.legacy} 条</div>
          {result.head_hash && (
            <div className="sub">本次链头：#{result.head_id}　<span className="mono tx2 brk">{result.head_hash}</span></div>
          )}
        </div>
      )}
    </details>
  );
}

// 六期 #2009（60-v10 auditlog）：近 7 天事件 · 按类别（堆叠柱 + 一句结论），只有计数，不含原文
const TREND_COLOR = { auth: "var(--tx3)", llm: "var(--cyan)", guard: "var(--crim)", rules: "var(--amber)" };
export function TrendPanel() {
  const [d, setD] = useState(null);
  useEffect(() => { api.auditTrend().then(setD, () => setD(null)); }, []);
  if (!d) return null;
  const series = d.series.map((s) => ({ ...s, color: TREND_COLOR[s.key] || "var(--tx3)" }));
  const sum = (k) => (d.series.find((s) => s.key === k)?.values || []).reduce((a, b) => a + b, 0);
  const g = sum("guard");
  return (
    <section className="pnl pad" aria-label="近 7 天事件">
      <div className="sb"><h2 className="h2">近 7 天事件</h2><span className="sub">按类别</span></div>
      <StackBars days={d.days} series={series} label={`近 7 天事件按类别（${d.days[0]}～${d.days[d.days.length - 1]}）`} />
      <div className="row wrap ai-s">
        <Legend parts={series.map((s) => ({ label: s.label, value: s.values.reduce((a, b) => a + b, 0), color: s.color }))} />
        <div className="sub"><b>结论：</b>{g ? `机密级命中 ${g} 次，均已拦截，原文未保存。` : "近 7 天没有机密级命中。"}</div>
      </div>
    </section>
  );
}

// 六期 A200：生效的筛选写在地址里（可存成视图）；起止日期不写时默认近 7 天
// 六期 #2437（60-v10 auditlog）：表头快速筛选分段，与“操作类别”下拉同源（都写地址里的 action 前缀）
export const AUDIT_SEGMENTS = [
  { label: "全部", action: "" }, { label: "机密级命中", action: "guard." },
  { label: "规则变更", action: "config." }, { label: "删除", action: "project.deletion." },
];
export const AUDIT_KEYS = ["from", "to", "actor", "action", "result", "project_code"];

// 详情里只有元数据：长度、摘要哈希、命中类别；没有就回“—”，摘要哈希没有时用本条链哈希
export function detailMeta(detail, rowHash) {
  let d;
  try { d = JSON.parse(detail || "{}") || {}; } catch { d = {}; }
  const len = d.length ?? d.len;
  const h = d.sha256 || d.hash || rowHash || "";
  const raw = d.categories ?? d.kinds ?? [];
  const cats = (Array.isArray(raw) ? raw : [raw]).filter((x) => x !== "" && x != null).map(String);
  return { length: len ?? "—", digest: h.length > 8 ? `${h.slice(0, 4)}…${h.slice(-4)}` : (h || "—"), cats };
}

export default function Audit() {
  const [sp, setSp] = useSearchParams();
  const qs = AUDIT_KEYS.map((k) => sp.get(k) || "").join("");
  const filters = useMemo(() => {
    const today = new Date();
    const v = Object.fromEntries(AUDIT_KEYS.map((k) => [k, sp.get(k) || ""]));
    return { ...v, from: v.from || ymd(new Date(today.getTime() - 6 * DAY)), to: v.to || ymd(today) };
  }, [qs]);   // eslint-disable-line react-hooks/exhaustive-deps
  const setFilters = (f) => {
    const next = new URLSearchParams(sp);
    for (const k of AUDIT_KEYS) { if (f[k]) next.set(k, f[k]); else next.delete(k); }
    setSp(next, { replace: true });
  };
  // draft 是输入框里的值；filters 是生效的查询条件（文本框回车生效，下拉框、日期选择即生效）
  const [draft, setDraft] = useState(filters);
  useEffect(() => { setDraft(filters); }, [filters]);
  const [meta, setMeta] = useState(null);
  const [status, setStatus] = useState(null);
  const [rows, setRows] = useState(null);
  const [more, setMore] = useState(false);
  const [total, setTotal] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState(false);

  const params = useCallback(() => {
    const { from, to, ...rest } = filters;
    return { ...rest, ...range(from, to) };
  }, [filters]);

  const loadStatus = useCallback(() => { api.auditStatus().then(setStatus, () => setStatus(null)); }, []);
  useEffect(() => {
    api.auditMeta().then(setMeta, (e) => setError(e.message));
    loadStatus();
  }, [loadStatus]);

  const load = useCallback(async (beforeId) => {
    setLoading(true);
    setError("");
    try {
      const page = await api.audit({ ...params(), limit: PAGE, before_id: beforeId });
      setRows((r) => (beforeId ? [...(r || []), ...page] : page));
      setMore(page.length === PAGE);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [params]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { api.auditCount(params()).then((d) => setTotal(d.total), () => setTotal(null)); }, [params]);

  async function exportCsv() {
    setExporting(true);
    setError("");
    try {
      await api.auditExport(params());
    } catch (e) {
      setError(e.message);
    } finally {
      setExporting(false);
    }
  }

  const set = (k) => (e) => setDraft((f) => ({ ...f, [k]: e.target.value }));
  const pick = (k) => (e) => {
    const next = { ...draft, [k]: e.target.value };
    setDraft(next);
    setFilters(next);
  };

  if (!meta && !error) return <><PageHeader cap="系统 · 审计员只读" title="审计日志" /><Loading /></>;
  const names = meta?.names || {};
  const keys = meta?.detail_keys || {};
  const results = Object.fromEntries((meta?.results || []).map((r) => [r.value, r]));

  return (
    <>
      <PageHeader cap="系统 · 安全审计员" title="审计日志" desc="只记长度、摘要哈希、命中类别，不记客户原文">
        <span className="xs t3">只读</span>
        <button className="u-btn sm" type="button" disabled={exporting} onClick={exportCsv}
          title="按当前筛选导出，只含长度、摘要哈希、命中类别；导出本身记审计">{exporting ? "导出中……" : "导出"}</button>
        <RelLink to="/audit/deletion-records">删除记录</RelLink>
      </PageHeader>
      <ChainLine status={status} />
      <ChainAlert alert={status?.alert} />
      <TrendPanel />
      <section className="pnl pad" aria-label="审计记录">
        <div className="sb"><h2 className="h2">事件{total != null && <span className="sub">　共 {total} 条</span>}</h2></div>
        <ListBar page="audit" keys={AUDIT_KEYS} />
        <div className="row wrap" role="group" aria-label="快速筛选">
          {AUDIT_SEGMENTS.map((g) => (
            <button key={g.label} type="button" className={`u-btn${filters.action === g.action ? " pri" : ""}`}
              aria-pressed={filters.action === g.action}
              onClick={() => { const next = { ...draft, action: g.action }; setDraft(next); setFilters(next); }}>{g.label}</button>
          ))}
        </div>
        <details aria-label="更多筛选"><summary className="sub">更多筛选：日期、操作人、类别、结果、项目代号</summary>
        <form className="row wrap ai-e" onSubmit={(e) => { e.preventDefault(); setFilters({ ...draft }); }}>
          <label className="field"><span>起</span><input type="date" value={draft.from} max={draft.to || undefined} onChange={pick("from")} /></label>
          <label className="field"><span>止</span><input type="date" value={draft.to} min={draft.from || undefined} onChange={pick("to")} /></label>
          <label className="field"><span>操作人</span><input value={draft.actor} onChange={set("actor")} /></label>
          <label className="field"><span>操作类别</span>
            <select value={draft.action} onChange={pick("action")}>
              <option value="">全部操作</option>
              {(meta?.prefixes || []).map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
            </select>
          </label>
          <label className="field"><span>结果</span>
            <select value={draft.result} onChange={pick("result")}>
              <option value="">全部结果</option>
              {(meta?.results || []).map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
            </select>
          </label>
          <label className="field"><span>项目代号</span><input value={draft.project_code} onChange={set("project_code")} /></label>
          <button className="u-btn" type="submit">查询</button>
        </form>
        </details>
        {error && <div className="err" role="alert">{error}</div>}
        {rows === null ? <Loading /> : rows.length === 0 && !loading ? (
          <EmptyState title="没有符合条件的记录">换个时间范围或筛选条件再试</EmptyState>
        ) : (
          <div className="tbl-wrap">
            <table className="tbl">
              <thead>
                <tr><th>时间</th><th>操作人</th><th>事件</th><th>对象</th><th>长度</th><th>摘要哈希</th><th>命中类别</th></tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const res = results[r.result];
                  const m = detailMeta(r.detail, r.hash);
                  return (
                    <tr key={r.id} title={`#${r.id} 详情（不含原文）：${detailText(r.detail, keys)}`}>
                      <td className="nw">{fmt(r.at)}</td>
                      <td>{r.actor}</td>
                      <td><span title={r.action}>{names[r.action] || r.action}</span>
                        {r.result !== "allowed" && <>{" "}<StatusChip tone={res?.tone} title={r.result}>
                          {r.result === "denied" ? <b>{res?.label}</b> : (res?.label || r.result)}</StatusChip></>}</td>
                      <td className="mono">{r.project_code || "—"}</td>
                      <td className="mono">{m.length}</td>
                      <td className="mono" title={r.hash ? "" : "哈希链启用前的旧记录"}>{m.digest}</td>
                      <td>{m.cats.length ? m.cats.map((x) => <StatusChip key={x} tone="danger">{x}</StatusChip>) : "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        <div className="row">
          {more && <button type="button" className="u-btn" disabled={loading} onClick={() => load(rows[rows.length - 1]?.id)}>加载更早的记录</button>}
          {loading && rows !== null && <Loading inline />}
        </div>
      </section>
      <VerifyPanel status={status} onDone={loadStatus} />
    </>
  );
}
