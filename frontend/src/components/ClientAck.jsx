// 五期 A69：D4、D5 客户确认记录（轻量关口证据，不加签字流程）。签署后登记；下游签署前须有晚于最近签署的记录。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { LoadFail } from "./common.jsx";
import { delivName } from "../delivNames.js";   // 六期 #920：界面只写中文名
import { localDay as today } from "../localDate.js";   // 六期 A151：本地日期，与保留期同口径

export function ClientAck({ code, dcode, tick, onChanged }) {
  const [st, setSt] = useState(null);
  const [form, setForm] = useState({ source: "email", role: "", confirmed_on: today(), scope: "全文", card: "" });
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const [error, setError] = useState("");
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));

  useEffect(() => {
    setLoadFailed(false);
    api.clientAcks(code, dcode).then(setSt).catch(() => setLoadFailed(true));
  }, [code, dcode, tick, retry]);

  // 六期 A157（LD21）：取不到不能整块消失——D4/D5 下游签署依赖它，失败要让人看见并能重试
  if (loadFailed) return <LoadFail what="客户确认记录" onRetry={() => setRetry((n) => n + 1)} />;
  if (!st || !st.applies) return null;

  async function submit() {
    setBusy(true);
    setError("");
    try {
      const body = st.strict ? { role: form.role, confirmed_on: form.confirmed_on, scope: form.scope, card: form.card }
        : { source: form.source, role: form.role, confirmed_on: form.confirmed_on, scope: form.scope };
      await api.addClientAck(code, dcode, body, st.strict ? null : file);
      setFile(null);
      setSt(await api.clientAcks(code, dcode));
      await onChanged?.();
    } catch (e) {
      setError(e.detail?.summary || e.message);
    } finally {
      setBusy(false);
    }
  }

  // 六期 #965 CS22：写稿时（未签署、尚无记录）只给一行预告，让顾问知道签署后还有客户确认这道关口
  if (!st.signed && !st.confirmed && st.acks.length === 0) {
    return <div className="sub" role="note" aria-label="客户确认预告">签署后需客户确认：{delivName(dcode)}签署后登记客户确认{st.strict ? "（去标识摘要卡编号）" : "邮件或会议纪要"}，下游交付件才能签署。</div>;
  }
  const ready = form.role && form.confirmed_on && (st.strict ? form.card.trim() : file);
  return (
    <section className="pnl pad" aria-label="客户确认记录">
      <span className="cap">客户确认记录</span>
      <div className="sub">
        {st.confirmed ? "客户已确认本版，下游可以签署。" : "登记客户确认后，下游交付件才能签署。"}
        <details>
          <summary>详情</summary>
          {st.confirmed ? "" : `${delivName(dcode)}签署后登记客户确认；重签后需重新登记。`}
          {st.strict ? "严格保护资料不出现场：只填客户审阅过的去标识摘要卡编号（S-xx）。" : "上传客户确认邮件或会议纪要（过机密级检测后存入项目区）。"}
        </details>
      </div>
      {st.acks.length > 0 && (
        <ul className="sub" aria-label="已登记的客户确认">
          {st.acks.map((x) => (
            <li key={x.id}>{x.confirmed_on} · {x.role_name} · {x.source_name}{x.card ? ` ${x.card}` : ""} · 范围：{x.scope}</li>
          ))}
        </ul>
      )}
      {st.signed && (
        <>
          <div className="row">
            {!st.strict && (
              <select className="sm" aria-label="确认来源" value={form.source} onChange={(e) => set("source", e.target.value)}>
                <option value="email">{st.sources.email}</option>
                <option value="minutes">{st.sources.minutes}</option>
              </select>
            )}
            <select className="sm" aria-label="确认人角色" value={form.role} onChange={(e) => set("role", e.target.value)}>
              <option value="">确认人角色（不写姓名）</option>
              {Object.entries(st.roles).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
            <input className="inp sm" type="date" aria-label="确认日期" max={today()} value={form.confirmed_on} onChange={(e) => set("confirmed_on", e.target.value)} />
          </div>
          <input className="inp" maxLength={200} aria-label="确认范围" placeholder="确认范围，如“全文”“第 2、3 章”" value={form.scope} onChange={(e) => set("scope", e.target.value)} />
          {st.strict ? (
            <input className="inp" maxLength={16} aria-label="摘要卡编号" placeholder="S-01" value={form.card} onChange={(e) => set("card", e.target.value)} />
          ) : (
            <input type="file" accept=".pdf,.docx,.eml,.txt,.jpg,.jpeg,.png" aria-label="客户确认文件" disabled={busy}
              onChange={(e) => setFile(e.target.files?.[0] || null)} />
          )}
          <div className="row">
            <button className="u-btn pri" disabled={busy || !ready} onClick={submit}>登记客户确认</button>
          </div>
        </>
      )}
      {error && <div className="err" role="alert">{error}</div>}
    </section>
  );
}
