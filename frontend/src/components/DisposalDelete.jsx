import { useEffect, useState } from "react";
import { api, DELETION_STATUS } from "../api.js";

// 六期 #965（54-v4 定稿）：收尾顺序 验收 → 复盘 → 归档 → 处置；项目经理在“处置”发起资料删除
// （前三步完成后才可点，输项目代号 + 勾声明），业务负责人在“资料删除”终确认。
export default function DisposalDelete({ code, isManager }) {
  const [inv, setInv] = useState(null);
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [declared, setDeclared] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = () => api.disposal(code).then(setInv).catch(() => setInv(null));
  useEffect(() => { load(); }, [code]);   // eslint-disable-line react-hooks/exhaustive-deps

  async function submit() {
    setBusy(true);
    setError("");
    try {
      await api.requestDisposalDelete(code, typed.trim(), declared);
      setOpen(false);
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  if (!inv?.steps) return null;
  const del = inv.deletion;
  const pending = del && (del.status === "pending" || del.status === "confirmed");
  const msg = del?.status === "done" ? "客户资料已删除"
    : pending ? `已发起，${del.status === "pending" ? "等业务负责人终确认" : "删除执行中"}`
      : inv.can_request_delete ? "可以发起资料删除"
        : "验收、复盘、归档完成后才能发起处置";
  return (
    <div className="sub" aria-label="收尾顺序" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>
        <b>收尾顺序</b>
        {inv.steps.map((s) => (
          <span key={s.key} className={`chip ${s.done ? "c-g" : "c-n"}`}>{s.name}{s.done ? " ✓" : ""}</span>))}
        <span className={`chip ${pending || del?.status === "done" ? "c-c" : "c-n"}`}>
          处置{del ? ` · ${(DELETION_STATUS[del.status] || {}).label || del.status}` : ""}</span>
      </div>
      <div className="row">
        <span>{msg}</span>
        {isManager
          ? <button className="btnp sm" disabled={!inv.can_request_delete || open}
            title={inv.can_request_delete ? "" : "验收、复盘、归档完成后才能发起"}
            onClick={() => { setOpen(true); setTyped(""); setDeclared(false); setError(""); }}>发起资料删除</button>
          : <span>由项目经理发起，业务负责人终确认</span>}
      </div>
      {open && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <div>保留期到期后删除本项目客户资料；发起后由业务负责人终确认。客户签回的验收单、删除确认书不在删除范围。</div>
          <label>输入项目代号 <span className="mono">{code}</span> 以确认
            <input className="inp" aria-label="项目代号" value={typed} placeholder={code}
              onChange={(e) => setTyped(e.target.value)} />
          </label>
          <label>
            <input type="checkbox" checked={declared} onChange={(e) => setDeclared(e.target.checked)} />
            {" "}本人确认验收、复盘、归档已完成，可以进入处置
          </label>
          {error && <div className="err" role="alert">{error}</div>}
          <div className="row">
            <button className="btnp" disabled={busy || !declared || typed.trim() !== code} onClick={submit}>发起</button>
            <button className="btn" disabled={busy} onClick={() => setOpen(false)}>取消</button>
          </div>
        </div>
      )}
    </div>
  );
}
