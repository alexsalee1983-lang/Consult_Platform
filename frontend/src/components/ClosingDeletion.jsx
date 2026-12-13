import { useEffect, useState } from "react";
import { api, DELETION_STATUS } from "../api.js";
import { DeclareInputs } from "../pages/Deletions.jsx";
import { LoadFail, Loading } from "./common.jsx";

// #1230：“演示：已就绪”开关（54-v4 cl54v4）——只在本页本地走一遍 验收 → 复盘 → 归档 → 处置，不调接口、不发起真实删除
const STEPS = ["验收", "复盘", "归档", "处置"];
export function demoView(d) {
  const chips = STEPS.map((name, i) => ({ name, done: i < 3 ? d > i + 1 : d === 5, state: (i < 3 ? d === i + 1 : d === 4) ? "cur" : "" }));
  const msg = d < 4 ? `演示：正在${STEPS[d - 1]}；完成后进入下一步` : d === 4 ? "演示：可以发起资料删除" : "演示：已发起（演示不做真实删除）";
  return { chips, msg };
}

// 六期 A166 收尾“处置”节点（54-v4）：验收 → 复盘 → 归档 完成后，项目经理发起资料删除（输代号 + 勾声明），
// 咨询业务负责人在“资料删除”页终确认后生成删除确认书（DC-编号）待客户签收。只有发起和终确认由人做。
export default function ClosingDeletion({ code, isManager }) {
  const [st, setSt] = useState(null);
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [declared, setDeclared] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [loadErr, setLoadErr] = useState(false);
  const [demo, setDemo] = useState(0);   // 0 关；1～4 当前步；5 演示已发起

  const load = () => api.closingDeletion(code).then((x) => { setSt(x); setLoadErr(false); })
    .catch(() => setLoadErr(true));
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

  if (!st) return loadErr ? <LoadFail what="收尾顺序与资料删除" onRetry={load} /> : <Loading inline what="收尾顺序" />;
  const req = st.request;
  const pending = req && (req.status === "pending" || req.status === "confirmed");
  const msg = req?.certificate_no ? `已删除 · 删除确认书 ${req.certificate_no} 待客户签收`
    : req?.status === "pending" ? "已发起，等咨询业务负责人终确认"
      : st.ready ? "可以发起资料删除" : st.blocked_reason;
  // 六期 A169：节点状态由后端统一推导（与工序树同源）；处置节点按保留期倒计时
  const real = st.nodes || [...st.steps, { name: "处置", done: !!req?.certificate_no }];
  const dv = demo ? demoView(demo) : null;
  const chips = dv ? dv.chips : real;
  const dispose = st.nodes?.[st.nodes.length - 1];
  const countdown = dispose?.due_on && !dispose.done
    ? (dispose.days_left > 0 ? `保留期还剩 ${dispose.days_left} 天（${dispose.due_on} 到期）` : `保留期已到期（${dispose.due_on}）`) : "";
  return (
    <div className="pnl pad" aria-label="收尾顺序">
      <div className="row g6 wrap">
        <b>收尾顺序</b>
        {chips.map((s, i) => (
          <span key={s.name} className="row g6">
            {i > 0 && <span className="sub">→</span>}
            <span className={`u-chip ${s.done ? "c-g" : s.state === "cur" ? "c-a" : "c-n"}`}>{s.name}{s.done ? " ✓" : ""}</span>
          </span>
        ))}
        {req && !req.certificate_no && <span className={`u-chip ${DELETION_STATUS[req.status]?.cls || "c-n"}`}>{DELETION_STATUS[req.status]?.label}</span>}
        {countdown && <span className="sub" aria-label="保留期倒计时">{countdown}</span>}
        <span className="f1" />
        <label className="sub"><input type="checkbox" checked={!!demo} onChange={(e) => setDemo(e.target.checked ? 1 : 0)} /> 演示：已就绪</label>
      </div>
      <div className="row mt8 g8">
        <span className="sub">{dv ? dv.msg : msg}</span>
        <span className="f1" />
        {dv ? (
          <>
            {demo < 4 && <button className="u-btn" onClick={() => setDemo(demo + 1)}>完成{STEPS[demo - 1]}</button>}
            <button className="u-btn pri" disabled={demo !== 4} title={demo === 4 ? "演示不做真实删除" : "验收、复盘、归档完成后才能发起"}
              onClick={() => setDemo(5)}>发起资料删除</button>
          </>
        ) : isManager && !pending && !req?.certificate_no
          ? <button className="u-btn pri" disabled={!st.ready} title={st.ready ? undefined : "验收、复盘、归档完成后才能发起"}
            onClick={() => setOpen(true)}>发起资料删除</button>
          : <span className="sub">项目经理发起，咨询业务负责人终确认</span>}
      </div>
      <ol className="lst sub mt8" aria-label="处置分工">
        {st.chain.map((c) => <li key={c.step}><b>{c.step}</b> · {c.by}：{c.what}</li>)}
      </ol>
      {open && (
        <div className="col g6 mt8">
          <div className="sub">保留期到期后删除本项目客户资料；发起后由咨询业务负责人终确认。客户签回的验收单、删除确认书不在删除范围。</div>
          <DeclareInputs code={code} value={typed} setValue={setTyped} declared={declared} setDeclared={setDeclared}
            text="本人确认验收、复盘、归档已完成，可以进入处置" />
          {error && <div className="err" role="alert">{error}</div>}
          <div className="row">
            <button className="u-btn pri" disabled={busy || !declared || typed.trim() !== code} onClick={start}>发起</button>
            <button className="u-btn" disabled={busy} onClick={() => { setOpen(false); setError(""); }}>取消</button>
          </div>
        </div>
      )}
    </div>
  );
}
