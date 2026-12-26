import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { askConfirm } from "../components/ConfirmDialog.jsx";
import { STATUS, STATUS_CLS, REASON_MAX, buildChanges, validateChange, rollbackTargets, versionTitle,
  valueText } from "../runtimeConfig.js";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import { AgentGrants, EvalGate } from "./AdminRegistry.jsx";
import { fmtTime } from "../localDate.js";

// 运行层配置编辑（系统管理员；#969 AD20 主显中文名，键名放悬停）：改值须填理由；切模型、开自动发布等敏感项进待审批，生成负责人审批卡（六期 C2，设置 · 规则与阈值），业务负责人批准后生效，旧值在批准前保持。
function ValueInput({ item, draft, onChange }) {
  const text = draft ?? (typeof item.value === "boolean" ? String(item.value) : String(item.value ?? ""));
  if (typeof item.value === "boolean") {
    return (
      <select className="inp" value={text} onChange={(e) => onChange(e.target.value)} aria-label={item.label || item.key}>
        <option value="true">是</option>
        <option value="false">否</option>
      </select>
    );
  }
  return <input className="inp mono" value={text} onChange={(e) => onChange(e.target.value)} aria-label={item.label || item.key} />;
}

function Items({ items }) {
  if (!items.length) return <span className="sub">无变化</span>;
  return items.map((i) => (
    <div key={i.key} className="mono">{i.key}：{valueText(i.old_value)} → {valueText(i.value)}</div>
  ));
}

export default function RuntimeConfig() {
  const [items, setItems] = useState(null);
  const [versions, setVersions] = useState([]);
  const [sha, setSha] = useState("");
  const [drafts, setDrafts] = useState({});
  const [reason, setReason] = useState("");
  const [rollbackTo, setRollbackTo] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError("");
    try {
      const [reg, hist] = await Promise.all([api.configRegistry(), api.runtimeVersions()]);
      setItems(reg.layers.find((l) => l.key === "runtime")?.items || []);
      setSha(reg.sha);
      setVersions(hist.versions || []);
    } catch (e) {
      setError(e.message);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const { values, errors } = buildChanges(items || [], drafts);
  const changeErr = validateChange(reason, values);
  const pending = versions.filter((v) => v.status === "pending");
  const targets = rollbackTargets(versions);

  async function act(fn, ok) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const r = await fn();
      setNotice(r?.needs_confirm && r.status === "pending" ? `${ok}，含敏感项，已生成负责人审批卡，批准前旧值继续生效` : ok);
      setDrafts({});
      setReason("");
      setRollbackTo("");
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const sensitiveChanged = (items || []).some((i) => i.confirm && i.key in values);

  return (
    <>
      <PageHeader cap="系统 · 系统管理员" title="平台管理" desc="运行配置 · 改动须填理由">
        <button type="button" className="u-btn" disabled={busy} onClick={load}>刷新</button>
      </PageHeader>
      <div className="sub">
        只能改运行层配置；锁定层（数据保护开关、密钥、模型地址）仍只在部署机 .env 里改。每次改动、回滚都要填理由并记审计（只记长度和哈希）。
        标“须确认”的项（切模型、开自动发布等）提交后生成负责人审批卡，业务负责人批准后才生效，批准前旧值继续生效。
      </div>
      {sha && <div className="sub">当前生效配置哈希：<span className="mono">{sha}</span></div>}
      {error && <div className="err" role="alert">{error}</div>}
      {notice && <div className="note-amber" role="status">{notice}</div>}
      {!items && !error && <Loading />}

      {pending.length > 0 && (
        <section className="pnl pad" aria-label="待负责人审批">
          <h2 className="h2">待负责人审批（{pending.length}）</h2>
          <div className="sub">敏感项改动已生成负责人审批卡，进业务负责人的“我的任务”；批准前旧值继续生效。</div>
          <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>版本</th><th>改动</th><th>理由</th><th>发起人</th></tr></thead>
            <tbody>
              {pending.map((v) => (
                <tr key={v.id}>
                  <td>{versionTitle(v)}</td>
                  <td><Items items={v.items} /></td>
                  <td>{v.reason}</td>
                  <td>{v.requested_by}</td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        </section>
      )}

      {items && (
        <section className="pnl pad" aria-label="运行层配置">
          <h2 className="h2">运行层配置</h2>
          <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>配置项</th><th>说明</th><th>当前值</th><th>来源</th><th>新值</th></tr></thead>
            <tbody>
              {items.map((it) => (
                <tr key={it.key}>
                  <td title={it.key}>{it.label || it.key} {it.confirm && <span className="u-chip c-a">须确认</span>}</td>
                  <td className="sub">{it.desc}{it.range ? `（${it.range}）` : ""}</td>
                  <td className="mono">{valueText(it.value)}</td>
                  <td>{it.source}</td>
                  <td>
                    <ValueInput item={it} draft={drafts[it.key]}
                      onChange={(t) => setDrafts((d) => ({ ...d, [it.key]: t }))} />
                    {errors[it.key] && <span className="sub err">{errors[it.key]}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
          <label className="field">
            <span>改动或回滚理由（必填，不超过 {REASON_MAX} 字）</span>
            <textarea className="inp" rows={2} maxLength={REASON_MAX} value={reason}
              onChange={(e) => setReason(e.target.value)} />
          </label>
          <div className="row">
            <button type="button" className="u-btn pri" disabled={busy || !!changeErr || Object.keys(errors).length > 0}
              title={changeErr || ""} onClick={() => act(() => api.runtimeChange(reason.trim(), values), "改动已提交")}>
              提交改动{Object.keys(values).length ? `（${Object.keys(values).length} 项）` : ""}
            </button>
            {sensitiveChanged && <span className="u-chip c-a">含须确认项</span>}
            {changeErr && reason && <span className="sub">{changeErr}</span>}
          </div>
        </section>
      )}

      <section className="pnl pad" aria-label="版本历史">
        <div className="sb">
          <h2 className="h2">版本历史</h2>
          <div className="row g6">
            <select className="inp" value={rollbackTo} onChange={(e) => setRollbackTo(e.target.value)} aria-label="回滚到">
              <option value="">回滚到……</option>
              {targets.map((t) => <option key={t} value={t}>{t === 0 ? "全部恢复 .env" : `版本 ${t} 之后的状态`}</option>)}
            </select>
            <button type="button" className="u-btn" disabled={busy || rollbackTo === "" || !reason.trim()}
              title={reason.trim() ? "" : "先在上方填写理由"}
              onClick={async () => {
                const to = Number(rollbackTo);
                const what = to === 0 ? "全部恢复 .env" : `回滚到版本 ${to}`;
                if (await askConfirm({ title: `${what}？`, okText: to === 0 ? "全部恢复" : "回滚" })) act(() => api.runtimeRollback(reason.trim(), to), "回滚已提交");
              }}>回滚</button>
          </div>
        </div>
        {versions.length === 0 ? <EmptyState title="还没有改动，全部取 .env">在上方改值、写理由并提交审批。</EmptyState> : (
          <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>版本</th><th>状态</th><th>改动</th><th>理由</th><th>发起 / 决定</th><th>时间</th></tr></thead>
            <tbody>
              {versions.map((v) => (
                <tr key={v.id}>
                  <td>{versionTitle(v)}</td>
                  <td><span className={`u-chip ${STATUS_CLS[v.status] || "c-n"}`}>{STATUS[v.status] || v.status}</span></td>
                  <td><Items items={v.items} /></td>
                  <td>{v.reason}</td>
                  <td>{v.requested_by}{v.decided_by && v.decided_by !== v.requested_by ? ` / ${v.decided_by}` : ""}</td>
                  <td className="sub">{fmtTime(v.decided_at || v.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        )}
      </section>
      {/* #1205：回归评测门（五期 F7）与 Agent × 工具授权矩阵，只读 */}
      <EvalGate />
      <AgentGrants />
    </>
  );
}
