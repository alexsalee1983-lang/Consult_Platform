// 六期 A210（#1497）：统一导入的变更集——逐处列旧值、新值、来源编号、对位状态，顾问逐处接受或拒绝。
import { StatusChip } from "./kit.jsx";

export const STATUS_NAME = { matched: "已对位", conflict: "平台里也改过", readonly: "只读（走变更）" };
const STATUS_TONE = { matched: "ok", conflict: "warn", readonly: "muted" };

export default function ImportDiff({ items, pick, onPick, disabled, bulk = true }) {   // bulk=false：全部接受 / 拒绝由外层给（issue 2034 导入刷新页）
  const all = (v) => onPick(Object.fromEntries(items.map((i) => [i.id, v])));
  return (
    <div className="mt8" aria-label="导入变更集">
      <div className="row g8 wrap">
        <span className="cap">共 {items.length} 处 · 接受 {items.filter((i) => pick[i.id] === "accept").length} · 拒绝 {items.filter((i) => pick[i.id] === "reject").length}</span>
        <span className="f1" />
        {bulk && <button type="button" className="u-btn sm" disabled={disabled} onClick={() => all("accept")}>全部接受</button>}
        {bulk && <button type="button" className="u-btn sm" disabled={disabled} onClick={() => all("reject")}>全部拒绝</button>}
      </div>
      <ul className="lst mt6">
        {items.map((i) => (
          <li key={i.id} aria-label={`变更 ${i.where}`}>
            <div className="row g8 wrap">
              <b>{i.where}</b>
              {i.category && <span className="u-chip">{i.category}</span>}
              <StatusChip tone={STATUS_TONE[i.status] || "muted"}>{STATUS_NAME[i.status] || i.status}</StatusChip>
              <span className="mono sub">{i.source}</span>
              <span className="f1" />
              <button type="button" className={`u-btn sm${pick[i.id] === "accept" ? " on" : ""}`} disabled={disabled}
                aria-pressed={pick[i.id] === "accept"} onClick={() => onPick({ ...pick, [i.id]: "accept" })}>接受</button>
              <button type="button" className={`u-btn sm${pick[i.id] === "reject" ? " on" : ""}`} disabled={disabled}
                aria-pressed={pick[i.id] === "reject"} onClick={() => onPick({ ...pick, [i.id]: "reject" })}>拒绝</button>
            </div>
            <div className="sub">{i.old ? <s>{i.old}</s> : "（原来没有）"} → {i.new || "（删去）"}</div>
            {i.status === "conflict" && !i.hint && <div className="sub">导出后平台里已改过这一章，写回会被拦下，请先在平台里核对。</div>}
            {i.hint && <div className="sub">{i.hint}</div>}
          </li>
        ))}
      </ul>
    </div>
  );
}
