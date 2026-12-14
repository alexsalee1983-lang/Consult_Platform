import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { Loading } from "../components/common.jsx";
import { EmptyState, PageHeader, StatusChip } from "../components/kit.jsx";
import { useDoneBack } from "../components/FromBack.jsx";

// #857 知识补齐③：槽位认可、12 统一域复核。我的任务里的“槽位认可”“统一域复核”卡点进来。
// 专家逐条采纳、修改（need、required、检索词）或驳回；平台只记结论，配置由开发线 2 按导出改 yaml 升版本。
const SLOT_OPTS = [["", "待定"], ["accept", "采纳"], ["modify", "修改"], ["reject", "驳回"]];
const DOMAIN_OPTS = [["accept", "采纳"], ["rename", "改名"], ["reject", "驳回"]];

function SlotCard({ card, canAct, onDone }) {
  const [rows, setRows] = useState({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const set = (id, patch) => setRows((r) => ({ ...r, [id]: { ...r[id], ...patch } }));
  const picked = Object.entries(rows).filter(([, v]) => v.decision);

  async function submit() {
    setBusy(true);
    setErr("");
    try {
      const items = picked.map(([id, v]) => {
        const it = { id, decision: v.decision };
        if (v.note) it.note = v.note;
        if (v.decision === "modify") {
          if (v.need !== undefined && v.need !== "") it.need = Number(v.need);
          if (v.required !== undefined) it.required = v.required;
          if (v.query) it.query = v.query;
        }
        return it;
      });
      await api.kbSignSlots(card.ref_id, items);
      setRows({});
      onDone();
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="pnl pad g8" aria-label={`${card.product} ${card.deliverable} 槽位认可`}>
      <div className="sb"><h2 className="h2">{card.product} {card.deliverable} · {card.slots.length} 个待认可</h2>
        <span className="sub">派给 {card.assignee || "—"}</span></div>
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>章节</th><th>槽位</th><th>类型</th><th>检索词</th><th>需要</th><th>必需</th><th>结论</th></tr></thead>
        <tbody>
          {card.slots.map((s) => {
            const r = rows[s.id] || {};
            return (
              <tr key={s.id}>
                <td className="mono">{s.chapter}</td>
                <td className="mono">{s.id}<div className="sub">{s.layer} · {s.checkpoint}</div></td>
                <td>{s.type}</td>
                <td>{r.decision === "modify"
                  ? <input aria-label={`${s.id} 检索词`} defaultValue={s.query} onChange={(e) => set(s.id, { query: e.target.value })} />
                  : s.query}</td>
                <td>{r.decision === "modify"
                  ? <input aria-label={`${s.id} 需要条数`} type="number" min="1" max="20" defaultValue={s.need} className="w-56"
                      onChange={(e) => set(s.id, { need: e.target.value })} />
                  : s.need}</td>
                <td>{r.decision === "modify"
                  ? <input aria-label={`${s.id} 必需`} type="checkbox" defaultChecked={s.required} onChange={(e) => set(s.id, { required: e.target.checked })} />
                  : s.required ? "是" : "否"}</td>
                <td>
                  <select aria-label={`${s.id} 结论`} value={r.decision || ""} disabled={!canAct} onChange={(e) => set(s.id, { decision: e.target.value })}>
                    {SLOT_OPTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                  </select>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      </div>
      {err && <div className="err" role="alert">{err}</div>}
      {canAct && (
        <div className="sb"><span className="sub">已下结论 {picked.length} 条，可分几次提交</span>
          <button className="u-btn pri" disabled={busy || !picked.length} onClick={submit}>提交结论</button></div>
      )}
    </section>
  );
}

function DomainReview({ domains, onDone }) {
  const [rows, setRows] = useState(() => Object.fromEntries(domains.items.map((d) => [d.key, { decision: "accept" }])));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const set = (k, patch) => setRows((r) => ({ ...r, [k]: { ...r[k], ...patch } }));
  const needNote = Object.values(rows).some((v) => v.decision === "reject" && !v.note?.trim());   // B76：驳回须写理由

  async function submit() {
    setBusy(true);
    setErr("");
    try {
      await api.kbReviewDomains(Object.entries(rows).map(([key, v]) => ({ key, decision: v.decision, ...(v.decision === "rename" ? { name: v.name || "" } : {}),
        ...(v.decision !== "accept" && v.note?.trim() ? { note: v.note.trim() } : {}) })));
      onDone();
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="pnl pad g8" aria-label="12 统一域复核">
      <div className="sb"><h2 className="h2">12 统一域复核</h2>
        <span className="sub">待复核：{domains.reviewers.join("、") || "—"}</span></div>
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>代号</th><th>名称</th><th>结论</th><th>理由</th></tr></thead>
        <tbody>
          {domains.items.map((d) => (
            <tr key={d.key}>
              <td className="mono">{d.key}</td>
              <td>{rows[d.key]?.decision === "rename"
                ? <input aria-label={`${d.key} 新名称`} defaultValue={d.name} onChange={(e) => set(d.key, { name: e.target.value })} />
                : d.name}</td>
              <td>
                <select aria-label={`${d.key} 结论`} value={rows[d.key]?.decision} disabled={!domains.mine} onChange={(e) => set(d.key, { decision: e.target.value })}>
                  {DOMAIN_OPTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
              </td>
              <td>{rows[d.key]?.decision !== "accept" && domains.mine
                ? <input aria-label={`${d.key} 理由`} maxLength={500} placeholder={rows[d.key]?.decision === "reject" ? "驳回须写理由" : "选填"}
                    onChange={(e) => set(d.key, { note: e.target.value })} />
                : <span className="sub">—</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      {err && <div className="err" role="alert">{err}</div>}
      {domains.mine && <div className="sb"><span className="sub">每个域都要给结论，一次提交；驳回须写理由，全部复核人提交后本体自动升版本</span>
        <button className="u-btn pri" disabled={busy || needNote} onClick={submit}>提交复核</button></div>}
    </section>
  );
}

export default function KbSignoff() {
  const { user } = useAuth();
  const [params] = useSearchParams();
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const canAct = (user?.roles || []).includes("knowledge_expert");
  const only = params.get("card");
  const load = useCallback(() => api.kbSignoff().then(setD).catch(setError), []);
  useEffect(() => { load(); }, [load]);
  // 六期 A156（走查 EX3）：从任务卡单卡进来的，这张卡办完（槽位全部有结论 / 统一域已提交）回我的任务并提示已收
  const done = useDoneBack();   // 六期 A186：办完 replace 回来源，后退不回已办页
  const back = () => done({ notice: "已收 1 张" });
  const slotDone = () => api.kbSignoff().then((nd) => {
    if (only && !nd.cards.some((c) => String(c.ref_id) === only)) back();
    else setD(nd);
  }).catch(setError);
  const domainDone = () => (params.get("domains") ? back() : load());

  if (!d) return <Loading error={error} />;
  const cards = only ? d.cards.filter((c) => String(c.ref_id) === only) : d.cards;
  return (
    <div className="col g12">
      <PageHeader cap="知识中心 · 知识专家、知识管理员" title="槽位认可与统一域复核"
        desc="Agent 起草的槽位规格 v0 与 12 统一域草案，逐条采纳、修改或驳回；认可后才计入知识健康口径。">
        <StatusChip tone={cards.length ? "warn" : "muted"}>{d.cards.length} 张认可卡</StatusChip>
      </PageHeader>
      {d.domains.pending && <DomainReview key={d.domains.reviewers.join()} domains={d.domains} onDone={domainDone} />}
      {cards.length
        ? cards.map((c) => <SlotCard key={`${c.ref_id}-${c.slots.length}`} card={c} canAct={canAct} onDone={slotDone} />)
        : <EmptyState title="没有待认可的槽位">{only ? "这张卡已认可完。" : "全部槽位已认可。"}</EmptyState>}
    </div>
  );
}
