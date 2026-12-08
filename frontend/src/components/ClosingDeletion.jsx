import { useEffect, useState } from "react";
import { api, DELETION_STATUS } from "../api.js";
import { DeclareInputs } from "../pages/Deletions.jsx";

// 六期 A166 收尾“处置”节点（54-v4）：验收 → 复盘 → 归档 完成后，项目经理发起资料删除（输代号 + 勾声明），
// 咨询业务负责人在“资料删除”页终确认后生成删除确认书（DC-编号）待客户签收。只有发起和终确认由人做。
export default function ClosingDeletion({ code, isManager }) {
  const [st, setSt] = useState(null);
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [declared, setDeclared] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = () => api.closingDeletion(code).then(setSt).catch(() => setSt(null));
  useEffect(() => { load(); }, [code]);   // eslint-disable-line react-hooks/exhaustive-deps

  async function start() {
    setBusy(true);
    setError("");
    try {
      await api.startClosingDeletion(code, typed.trim(), declared);
      setOpen(false);
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  if (!st) return null;
  const req = st.request;
  const pending = req && (req.status === "pending" || req.status === "confirmed");
  const msg = req?.certificate_no ? `已删除 · 删除确认书 ${req.certificate_no} 待客户签收`
    : req?.status === "pending" ? "已发起，等咨询业务负责人终确认"
      : st.ready ? "可以发起资料删除" : st.blocked_reason;
  // 六期 A169：节点状态由后端统一推导（与工序树同源）；处置节点按保留期倒计时
  const chips = st.nodes || [...st.steps, { name: "处置", done: !!req?.certificate_no }];
  const dispose = st.nodes?.[st.nodes.length - 1];
  const countdown = dispose?.due_on && !dispose.done
    ? (dispose.days_left > 0 ? `保留期还剩 ${dispose.days_left} 天（${dispose.due_on} 到期）` : `保留期已到期（${dispose.due_on}）`) : "";
  return (
    <div className="pnl pad" aria-label="收尾顺序">
      <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
        <b>收尾顺序</b>
        {chips.map((s, i) => (
          <span key={s.name} className="row" style={{ gap: 6 }}>
            {i > 0 && <span className="sub">→</span>}
            <span className={`chip ${s.done ? "c-g" : s.state === "cur" ? "c-a" : "c-n"}`}>{s.name}{s.done ? " ✓" : ""}</span>
          </span>
        ))}
        {req && !req.certificate_no && <span className={`chip ${DELETION_STATUS[req.status]?.cls || "c-n"}`}>{DELETION_STATUS[req.status]?.label}</span>}
        {countdown && <span className="sub" aria-label="保留期倒计时">{countdown}</span>}
      </div>
      <div className="row" style={{ marginTop: 8, gap: 8 }}>
        <span className="sub">{msg}</span>
        <span style={{ flex: 1 }} />
        {isManager && !pending && !req?.certificate_no
          ? <button className="btnp" disabled={!st.ready} title={st.ready ? undefined : "验收、复盘、归档完成后才能发起"}
            onClick={() => setOpen(true)}>发起资料删除</button>
          : <span className="sub">项目经理发起，咨询业务负责人终确认</span>}
      </div>
      <ol className="lst sub" aria-label="处置分工" style={{ marginTop: 8 }}>
        {st.chain.map((c) => <li key={c.step}><b>{c.step}</b> · {c.by}：{c.what}</li>)}
      </ol>
      {open && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 8 }}>
          <div className="sub">保留期到期后删除本项目客户资料；发起后由咨询业务负责人终确认。客户签回的验收单、删除确认书不在删除范围。</div>
          <DeclareInputs code={code} value={typed} setValue={setTyped} declared={declared} setDeclared={setDeclared}
            text="本人确认验收、复盘、归档已完成，可以进入处置" />
          {error && <div className="err" role="alert">{error}</div>}
          <div className="row">
            <button className="btnp" disabled={busy || !declared || typed.trim() !== code} onClick={start}>发起</button>
            <button className="btn" disabled={busy} onClick={() => { setOpen(false); setError(""); }}>取消</button>
          </div>
        </div>
      )}
    </div>
  );
}
