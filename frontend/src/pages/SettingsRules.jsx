import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api.js";
import { hasRole, useAuth } from "../auth.jsx";
import { PageHeader, StatusChip } from "../components/kit.jsx";
import { useKbMeta } from "../components/kb.jsx";
import { REASON_MAX, canDecide } from "../runtimeConfig.js";

// 六期 C2（#917，平台整体设计总成 3.3、建议 1、2）：设置 · 规则与阈值。
// 规则集只有 r# 版本，单项只显示“自 r# 起”；改动须写理由，提交后生成负责人审批卡，批准前旧值继续生效；
// 回退走同一套审批。运行层敏感项（原“二次确认”）也在这里的审批卡上批。知识管理员可提议，咨询业务负责人提议与审批。

const GATE = { passed: "通过", regressed: "未通过", skipped: "不需要", error: "出错" };
const show = (v) => (v === null || v === undefined || v === "" ? "—" : String(v));

// 只收改过的项；非数值返回错误
export function changedValues(items, drafts) {
  const values = {};
  const errors = [];
  for (const it of items) {
    const t = String(drafts[it.key] ?? "").trim();
    if (!t) continue;
    const n = Number(t);
    if (!Number.isFinite(n)) errors.push(`“${it.label}”须为数值`);
    else if (n !== it.value) values[it.key] = n;
  }
  return { values, errors };
}

function Changes({ items }) {
  return items.map((i) => (
    <div key={i.key}>{i.label}：<span className="mono">{show(i.old_value)} → {i.value === null ? "恢复文件值" : show(i.value)}</span></div>
  ));
}

function ApprovalCards({ me, focus, onDone }) {
  const [cards, setCards] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const load = useCallback(() => api.approvals().then((r) => setCards(r.cards)).catch((e) => setMsg(e.message)), []);
  useEffect(() => { load(); }, [load]);
  async function decide(id, approve) {
    setBusy(true);
    setMsg("");
    try {
      await api.decideApproval(id, approve);
      setMsg(`审批卡 #${id} ${approve ? "已批准，新版本生效" : "已驳回，旧值继续生效"}`);
      await load();
      onDone();
    } catch (e) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  }
  if (!cards) return msg ? <div className="err" role="alert">{msg}</div> : null;
  return (
    <section className="pnl pad" aria-label="负责人审批">
      <h2 className="h2">负责人审批（{cards.length}）</h2>
      {msg && <div className="note-amber" role="status">{msg}</div>}
      {cards.length === 0 && <div className="sub">没有待审批的改动</div>}
      <ul className="lst">
        {cards.map((c) => {
          const ok = canDecide({ status: "pending", requested_by: c.requested_by }, me);
          return (
            <li key={c.id} className="sb" aria-current={String(c.id) === focus ? "true" : undefined}
              style={String(c.id) === focus ? { borderLeft: "3px solid var(--amber)" } : undefined}>
              <div className="row" style={{ gap: 6 }}>
                <b>{c.title} #{c.id}</b>
                <StatusChip tone={c.kind === "rules" ? "info" : "warn"}>{c.kind === "rules" ? "规则与阈值" : "运行层"}</StatusChip>
                {c.eval_gate && <StatusChip tone={c.eval_gate === "passed" ? "ok" : "warn"}>回归评测{GATE[c.eval_gate] || c.eval_gate}</StatusChip>}
              </div>
              <Changes items={c.items} />
              <div className="sub">理由：{c.reason}　发起人：{c.requested_by}</div>
              <div className="row" style={{ gap: 6 }}>
                <button type="button" className="btn sm" disabled={busy || !ok} title={ok ? "" : "发起人不能审批自己提的改动"}
                  onClick={() => decide(c.id, true)}>批准</button>
                <button type="button" className="btn sm" disabled={busy || !ok} title={ok ? "" : "发起人不能审批自己提的改动"}
                  onClick={() => decide(c.id, false)}>驳回</button>
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Products() {
  const meta = useKbMeta();
  const [products, setProducts] = useState(null);
  useEffect(() => { api.catalogProducts().then(setProducts).catch(() => setProducts([])); }, []);
  if (!products) return null;
  return (
    <section className="pnl pad" aria-label="服务产品">
      <h2 className="h2">服务产品与行业（只读）</h2>
      <table className="tbl">
        <thead><tr><th>编号</th><th>名称</th><th>版本</th><th>状态</th><th>模块</th><th>交付件</th></tr></thead>
        <tbody>
          {products.map((p) => (
            <tr key={p.code}>
              <td className="mono">{p.code}</td><td>{p.name}</td><td className="mono">{p.version}</td>
              <td><StatusChip tone={p.ready ? "ok" : "warn"}>{p.ready ? "可立项" : "筹备中"}</StatusChip></td>
              <td className="mono">{p.modules.length}</td><td className="mono">{p.deliverables.length}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {meta && <div className="row" style={{ gap: 6, flexWrap: "wrap", marginTop: 8 }}>
        {(meta.industries || []).map((i) => <span key={i} className="chip">{i}</span>)}</div>}
    </section>
  );
}

export default function SettingsRules() {
  const { user } = useAuth();
  const lead = hasRole(user, "project_lead");
  const allowed = lead || hasRole(user, "knowledge_admin");
  const [params] = useSearchParams();
  const [view, setView] = useState(null);
  const [drafts, setDrafts] = useState({});
  const [reason, setReason] = useState("");
  const [rollbackTo, setRollbackTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(() => api.settingsRules().then(setView).catch((e) => setError(e.message)), []);
  useEffect(() => { if (allowed) load(); }, [allowed, load]);

  if (!allowed) {
    return (
      <section className="pnl pad" aria-label="无权限">
        <h1 className="h1">只有知识管理员、咨询业务负责人能使用这个页面</h1>
      </section>
    );
  }
  const items = view?.items || [];
  const { values, errors } = changedValues(items, drafts);
  const n = Object.keys(values).length;
  const why = reason.trim();
  const blocker = errors[0] || (!n ? "没有改动" : !why ? "必须填写理由" : "");

  async function submit(fn, ok) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
      setNotice(`${ok}，已生成负责人审批卡，批准前旧值继续生效`);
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
  const applied = (view?.history || []).filter((h) => h.status === "applied");

  return (
    <>
      <PageHeader cap="设置 · 平台" title="规则与阈值"
        desc="知识健康与补齐排序的规则；改动须写理由，提交后生成负责人审批卡，批准后规则集升版本">
        {view && <StatusChip tone="info">规则集 {view.version}</StatusChip>}
      </PageHeader>
      {error && <div className="err" role="alert">{error}</div>}
      {notice && <div className="note-amber" role="status">{notice}</div>}
      {lead && <ApprovalCards me={user?.username || ""} focus={params.get("approval") || ""} onDone={load} />}
      {view && (
        <section className="pnl pad" aria-label="规则项">
          <h2 className="h2">规则项</h2>
          <table className="tbl">
            <thead><tr><th>名称</th><th>现值</th><th>文件值</th><th>版本</th><th>改为</th></tr></thead>
            <tbody>
              {items.map((it) => (
                <tr key={it.key}>
                  <td>{it.label}</td>
                  <td className="mono">{show(it.value)}</td>
                  <td className="mono">{show(it.default)}</td>
                  <td className="sub">{it.since ? `自 ${it.since} 起` : `文件 ${view.file_version}`}</td>
                  <td><input className="inp mono" style={{ width: 90 }} aria-label={it.label} value={drafts[it.key] ?? ""}
                    onChange={(e) => setDrafts({ ...drafts, [it.key]: e.target.value })} /></td>
                </tr>
              ))}
            </tbody>
          </table>
          <label className="sub" htmlFor="rules-reason">改动理由（必填，进审计只记长度和哈希）</label>
          <textarea id="rules-reason" className="inp" rows={2} maxLength={REASON_MAX} value={reason}
            onChange={(e) => setReason(e.target.value)} />
          <div className="row" style={{ gap: 6 }}>
            <button type="button" className="btn" disabled={busy || !!blocker} title={blocker}
              onClick={() => submit(() => api.proposeRules(why, values), `已提交 ${n} 项改动`)}>提交审批</button>
            {blocker && n > 0 && <span className="sub">{blocker}</span>}
          </div>
        </section>
      )}
      {view && view.pending.length > 0 && (
        <section className="pnl pad" aria-label="待审批的提议">
          <h2 className="h2">待审批的提议（{view.pending.length}）</h2>
          <ul className="lst">
            {view.pending.map((p) => (
              <li key={p.id} className="sb"><Changes items={p.items} />
                <span className="sub">#{p.id} · {p.requested_by} · 理由：{p.reason}</span></li>
            ))}
          </ul>
        </section>
      )}
      {view && (
        <section className="pnl pad" aria-label="版本历史">
          <h2 className="h2">版本历史</h2>
          {view.history.length === 0 && <div className="sub">还没有页面改动，规则取文件值（{view.file_version}）</div>}
          <ul className="lst">
            {view.history.map((h) => (
              <li key={h.id} className="sb">
                <div className="row" style={{ gap: 6 }}>
                  <StatusChip tone={h.status === "applied" ? "ok" : "muted"}>{h.status === "applied" ? h.ruleset : "已驳回"}</StatusChip>
                  {h.rollback_to !== null && <span className="sub">回退</span>}
                </div>
                <Changes items={h.items} />
                <span className="sub">{h.requested_by} 提 · {h.decided_by} 批 · 理由：{h.reason}</span>
              </li>
            ))}
          </ul>
          {applied.length > 0 && (
            <div className="row" style={{ gap: 6 }}>
              <select className="inp" aria-label="回退到" value={rollbackTo} onChange={(e) => setRollbackTo(e.target.value)}>
                <option value="">回退到……</option>
                {applied.map((h) => <option key={h.id} value={h.id}>{h.ruleset} 生效后</option>)}
                <option value="0">文件值（{view.file_version}）</option>
              </select>
              <button type="button" className="btn sm" disabled={busy || rollbackTo === "" || !why}
                title={!why ? "回退同样须在上方填写理由" : ""}
                onClick={() => submit(() => api.rollbackRules(why, Number(rollbackTo)), "已提交回退")}>提交回退审批</button>
            </div>
          )}
        </section>
      )}
      <Products />
    </>
  );
}
