// issue 1465（A193 遗留，#1237 G2 第 8 条）：交付件页“法定须保留的工作底稿”标注。
// 合同条款（docs/客户数据告知模板与合同条款.md 第 X.3 条第 4 款）：法律法规要求保留的工作底稿不受保留期删除限制，
// 但继续按保密义务保护。只有项目经理能标注 / 取消；标注必须写法规依据（不超过 200 字，后端过机密级检测）。
import { useState } from "react";
import { api } from "../api.js";

const MAX = 200;

export default function StatutoryHold({ code, dcode, d, isManager, onChanged }) {
  const [basis, setBasis] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const held = Boolean(d?.statutory_hold);
  if (!isManager) {
    if (!held) return null;
    return (
      <div className="pnl pad sub" role="note" aria-label="法定须保留">
        这份交付件已标注为法定须保留的工作底稿（依据：{d.statutory_basis}）。项目删除时保留，继续按保密义务保护。
      </div>
    );
  }
  const save = (hold) => {
    setBusy(true);
    setMsg("");
    api.statutoryHold(code, dcode, hold, hold ? basis.trim() : "").then((r) => {
      setBasis("");
      setMsg(hold ? "已标注：项目删除时保留这份工作底稿" : "已取消标注：项目删除时按保留期一并删除");
      onChanged?.(r);
    }, (e) => setMsg(e?.message || "没有保存")).finally(() => setBusy(false));
  };
  return (
    <section className="pnl pad" aria-label="法定须保留">
      <div className="row g6">
        <b>法定须保留的工作底稿</b>
        <span className={`u-chip ${held ? "c-a" : "c-n"}`}>{held ? "已标注" : "未标注"}</span>
      </div>
      <div className="sub">法律法规要求我方保留的工作底稿，项目删除时不删，继续按合同保密义务保护；其余资料按保留期删除。</div>
      {held ? (
        <div className="row g6 mt6">
          <span className="f1">依据：{d.statutory_basis}</span>
          <button type="button" className="u-btn sm" disabled={busy} onClick={() => save(false)}>取消标注</button>
        </div>
      ) : (
        <div className="row g6 mt6">
          <input className="in f1" aria-label="法规依据" maxLength={MAX} value={basis} onChange={(e) => setBasis(e.target.value)}
            placeholder="只写法律法规名称和条款，不写客户内容" />
          <button type="button" className="u-btn pri sm" disabled={busy || !basis.trim()} onClick={() => save(true)}>标注为法定须保留</button>
        </div>
      )}
      {msg && <div className="sub" role="status">{msg}</div>}
    </section>
  );
}
