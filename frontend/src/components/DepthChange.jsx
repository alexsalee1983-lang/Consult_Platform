// #1128：交付管理 › 变更 改咨询档位（标准 / 深度）。只有本项目项目经理能改，必须写理由，后端留审计；
// 档位决定工序树（深度交付加“验证”“月度例会”）与报价估算。规则见 backend/app/project/depth.py。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { blockedReason, can } from "../allowed.js";

export default function DepthChange({ code, onChange }) {
  const [v, setV] = useState(null);
  const [to, setTo] = useState("");
  const [reason, setReason] = useState("");
  const [msg, setMsg] = useState("");
  const load = () => api.projectDepth(code).then((r) => { setV(r); setTo(r.depth); }).catch((e) => setMsg(e.message));
  useEffect(() => { load(); }, [code]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!v) return msg ? <div className="err">{msg}</div> : null;
  const submit = async () => {
    setMsg("");
    try { await api.changeDepth(code, to, reason.trim()); setReason(""); await load(); onChange?.(); setMsg("已改档，已留痕"); }
    catch (e) { setMsg(e.message || "改档失败"); }
  };
  return (
    <section className="pnl pad col g8" aria-label="咨询档位">
      <h2 className="h2">咨询档位：{v.name}</h2>
      <div className="sub">{v.note}</div>
      {can(v, "change") ? (
        <div className="col g4">
          {v.options.map((o) => (
            <label key={o.key} className="row sub"><input type="radio" name="depth-change" checked={to === o.key} onChange={() => setTo(o.key)} />{o.name}：{o.note}</label>
          ))}
          <div className="row">
            <input className="inp" aria-label="改档理由" maxLength={200} value={reason} placeholder="改档理由（必填，勿写客户原文）"
              onChange={(e) => setReason(e.target.value)} />
            <button type="button" className="u-btn sm" disabled={to === v.depth || !reason.trim()} onClick={submit}>提交改档</button>
          </div>
        </div>
      ) : <div className="sub" role="note">{blockedReason(v, "change")}</div>}
      {msg && <div className="sub" role="status">{msg}</div>}
    </section>
  );
}
