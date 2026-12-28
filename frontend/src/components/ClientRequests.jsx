import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { serverNow } from "../localDate.js";
import { LoadFail } from "./common.jsx";

// #1237 G2：兑现告知模板对客户的承诺（交付管理 › 异常处理）。
// 客户书面要求 5 个工作日内落实；安全事件发现后 24 小时内通知客户；超期自动升级业务负责人。
// 项目经理登记、落实、改严格保护、导出访问记录摘要；成员只看。文号只写编号，不写客户名称和事件经过。
// 误交资料（#1237 第 7 条）：一般在资料页删除时勾“客户误交”自动登记；上传即被拦截、没进平台的在这里手工登记。
const KIND_ORDER = ["local_only", "to_strict", "access_log", "opt_out", "incident", "misfiled"];
const H24 = new Set(["incident", "misfiled"]);   // 24 小时内通知 / 告知客户
const pad = (n) => String(n).padStart(2, "0");
const bj = (iso) => {
  const t = new Date(new Date(iso).getTime() + 8 * 3600e3);
  return `${pad(t.getUTCMonth() + 1)}-${pad(t.getUTCDate())} ${pad(t.getUTCHours())}:${pad(t.getUTCMinutes())}`;
};
const nowLocal = () => {
  const t = new Date(serverNow());   // issue 2311：登记时间默认按服务器时钟（输入框是本机时区）
  return `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())}T${pad(t.getHours())}:${pad(t.getMinutes())}`;
};

export function stateChip(r) {
  if (r.status === "done") return ["c-g", "已落实"];
  if (r.overdue) return ["c-r", "已超期"];
  return ["c-a", H24.has(r.kind) ? `剩 ${Math.max(0, Math.floor(r.hours_left))} 小时` : "待落实"];
}

export default function ClientRequests({ code, onChange }) {
  const [d, setD] = useState(null);
  const [failed, setFailed] = useState(false);
  const [form, setForm] = useState({ kind: "local_only", ref: "", received_at: nowLocal() });
  const [doneRef, setDoneRef] = useState({});
  const [tierRef, setTierRef] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api.clientRequests(code).then((x) => { setD(x); setFailed(false); }).catch(() => setFailed(true)), [code]);
  useEffect(() => { load(); }, [load]);

  async function run(fn, done) {
    setBusy(true); setError(""); setMsg("");
    try {
      const r = await fn();
      setMsg(done(r));
      await load();
      return true;
    } catch (e) {
      setError(e.message);
      return false;
    } finally {
      setBusy(false);
    }
  }
  async function add() {
    const body = { ...form, received_at: new Date(form.received_at).toISOString() };
    if (await run(() => api.addClientRequest(code, body), (r) => `已登记，期限 ${bj(r.due_at)}（北京时间）`))
      setForm((f) => ({ ...f, ref: "" }));
  }
  async function toStrict() {
    if (await run(() => api.toStrict(code, tierRef), (r) =>
      `已改为严格保护，即时生效${r.documents_on_server ? `；服务器上还有 ${r.documents_on_server} 份资料原件，请到资料页逐份标“仅现场使用”` : ""}`)) {
      setTierRef("");
      onChange?.();
    }
  }

  if (failed) return <LoadFail what="客户要求与安全事件" onRetry={load} />;
  if (!d) return null;
  const pm = d.manager;
  const open = d.requests.filter((r) => r.status === "open").length;
  return (
    <section className="pnl pad" id="client-requests" aria-label="客户要求与安全事件">
      <div className="sb">
        <h2 className="h2">客户要求与安全事件</h2>
        <span className="sub">客户书面要求 5 个工作日内落实；安全事件发现后 24 小时内通知客户；超期自动升级业务负责人。提前删除走收尾 › 处置</span>
      </div>
      <div className="row wrap">
        <span className={`u-chip ${d.tier === "strict" ? "c-v" : "c-n"}`}>{d.tier === "strict" ? "严格保护" : "标准保护"}</span>
        <span className="u-chip c-n">待落实 {open}</span>
        {d.tier === "strict" && d.documents_on_server > 0 && (
          <span className="u-chip c-r">服务器上还有 {d.documents_on_server} 份资料原件，须逐份标“仅现场使用”</span>
        )}
        {pm && <button type="button" className="u-btn sm" disabled={busy}
          onClick={() => run(() => api.accessSummaryCsv(code), () => "已导出访问记录摘要（只含日期、账号、操作和次数）")}>导出访问记录摘要</button>}
      </div>
      {pm && d.tier === "standard" && (
        <div className="row wrap mt8">
          <label className="field">
            <span className="sr">改严格保护的客户通知文号</span>
            <input value={tierRef} maxLength={64} disabled={busy} placeholder="客户通知文号（改严格保护）" onChange={(e) => setTierRef(e.target.value)} />
          </label>
          <button type="button" className="u-btn sm" disabled={busy || !tierRef.trim()} onClick={toStrict}>改为严格保护</button>
          <span className="sub">即时生效，不能改回；同时关闭经验回流，届时双方签署《数据处理计划》</span>
        </div>
      )}
      {pm && (
        <div className="row wrap mt8">
          <label className="field">
            <span className="sr">类别</span>
            <select value={form.kind} disabled={busy} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
              {KIND_ORDER.filter((k) => d.kinds[k]).map((k) => <option key={k} value={k}>{d.kinds[k]}</option>)}
            </select>
          </label>
          <label className="field">
            <span className="sr">文号或事件编号</span>
            <input value={form.ref} maxLength={64} disabled={busy} placeholder="客户通知文号 / 事件编号"
              onChange={(e) => setForm({ ...form, ref: e.target.value })} />
          </label>
          <label className="field">
            <span className="sr">{H24.has(form.kind) ? "发现时间" : "收到时间"}</span>
            <input type="datetime-local" value={form.received_at} disabled={busy}
              onChange={(e) => setForm({ ...form, received_at: e.target.value })} />
          </label>
          <button type="button" className="u-btn sm" disabled={busy || !form.ref.trim() || !form.received_at} onClick={add}>登记</button>
        </div>
      )}
      {d.requests.length === 0 && <div className="sub mt8">还没有客户要求或安全事件。</div>}
      {d.requests.length > 0 && (
        <div className="mt8"><div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>类别</th><th>文号</th><th>收到 / 发现</th><th>期限</th><th>状态</th><th>落实</th></tr></thead>
            <tbody>
              {d.requests.map((r) => {
                const [tone, label] = stateChip(r);
                return (
                  <tr key={r.id}>
                    <td>{r.kind_name}</td>
                    <td>{r.ref}</td>
                    <td>{bj(r.received_at)}</td>
                    <td>{bj(r.due_at)}</td>
                    <td><span className={`u-chip ${tone}`}>{label}</span></td>
                    <td>
                      {r.status === "done" ? `${r.done_by} · ${r.done_ref}` : pm ? (
                        <span className="row">
                          <label className="field">
                            <span className="sr">落实凭证</span>
                            <input value={doneRef[r.id] || ""} maxLength={64} disabled={busy}
                              placeholder={H24.has(r.kind) ? "通知方式与凭证编号" : "落实凭证编号"}
                              onChange={(e) => setDoneRef({ ...doneRef, [r.id]: e.target.value })} />
                          </label>
                          <button type="button" className="u-btn sm" disabled={busy || !(doneRef[r.id] || "").trim()}
                            onClick={() => run(() => api.doneClientRequest(code, r.id, doneRef[r.id]), () => "已登记落实")}>
                            {r.kind === "incident" ? "已通知客户" : r.kind === "misfiled" ? "已告知客户" : "已落实"}
                          </button>
                        </span>
                      ) : "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div></div>
      )}
      {msg && <div className="sub mt8" role="status">{msg}</div>}
      {error && <div className="err mt8" role="alert">{error}</div>}
    </section>
  );
}
