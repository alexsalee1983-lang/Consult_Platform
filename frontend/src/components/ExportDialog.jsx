// 六期 issue 1231（A5 第四批，54-v4 MD.export）：统一导出框——版本（客户版 / 内部版）+ 格式，
// 导出即自动登记（文件、版本、哈希、操作人、时间）；平台不发邮件，不另建“发送包”。原生 <dialog>，不加依赖。
// 六期 #1277（54-v4 EXPCHK）：传 precheck(edition) 时显示“导出前自动检查”与“对外格式”——
// 红（不能导出）禁用导出；黄（可导出）须勾选“已确认提示项”，写进修订说明并由项目经理确认。
import { useEffect, useRef, useState } from "react";

const EDITIONS = [
  ["client", "客户版", "页眉为客户密级标识，交客户用"],
  ["internal", "内部版", "页眉标“公司内部 · 不对外”，文件名带“内部版”，只在公司内部流转"],
];

const LEVELS = { ok: ["通过", "u-chip c-g"], warn: ["提示", "u-chip c-a"], block: ["不能导出", "u-chip c-r"], na: ["不适用", "u-chip"] };

function Checks({ check, failed }) {
  if (failed) return <div className="err" role="status">导出前检查没取到，暂不能导出；关闭后重试</div>;
  if (!check) return <div className="sub" role="status">正在做导出前检查…</div>;
  return (
    <>
      <span className="sub">导出前自动检查（红 = 不能导出；黄 = 可导出，写进修订说明并由项目经理确认）</span>
      <div className="tbl-wrap">
      <table className="tbl" aria-label="导出前自动检查">
        <tbody>
          {check.items.map((i) => (
            <tr key={i.key}>
              <td>{i.name}</td><td className="detail">{i.detail}</td>
              <td><span className={(LEVELS[i.level] || LEVELS.na)[1]}>{(LEVELS[i.level] || LEVELS.na)[0]}</span></td>
            </tr>
          ))}
        </tbody>
      </table></div>
      <span className="sub">对外格式（统一）</span>
      <div className="tbl-wrap">
      <table className="tbl" aria-label="对外格式">
        <tbody>
          {check.format.map((f) => <tr key={f.key}><td>{f.name}</td><td className="detail">{f.detail}</td></tr>)}
        </tbody>
      </table></div>
    </>
  );
}

export default function ExportDialog({ title, hasPpt = false, busy = false, precheck, onExport, onClose }) {
  const [edition, setEdition] = useState("client");
  const [format, setFormat] = useState("docx");
  const [check, setCheck] = useState(null);
  const [failed, setFailed] = useState(false);
  const [ack, setAck] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!precheck) return undefined;
    let live = true;
    setCheck(null); setFailed(false); setAck(false);
    precheck(edition).then((r) => { if (live) setCheck(r); }, () => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [precheck, edition]);
  useEffect(() => {
    const d = ref.current;
    if (d && typeof d.showModal === "function" && !d.open) d.showModal();
  }, []);
  const ready = !precheck || (check !== null && !check.blocked && (check.warnings === 0 || ack));
  const formats = [["docx", "Word"], ...(hasPpt ? [["pptx", "PPT"]] : [])];
  return (
    <dialog ref={ref} open className="confirm-dlg pnl pad" aria-label={`导出：${title}`}
      onCancel={(e) => { e.preventDefault(); onClose(); }}>
      <h2 className="h2">导出</h2>
      <div className="col" role="group" aria-label="版本">
        <span className="sub">版本</span>
        {EDITIONS.map(([k, name, tip]) => (
          <label key={k} className="row">
            <input type="radio" name="export-edition" checked={edition === k} onChange={() => setEdition(k)} />
            <b>{name}</b><span className="sub">{tip}</span>
          </label>
        ))}
      </div>
      <div className="col" role="group" aria-label="格式">
        <span className="sub">格式</span>
        <div className="row">
          {formats.map(([k, name]) => (
            <label key={k} className="row">
              <input type="radio" name="export-format" checked={format === k} onChange={() => setFormat(k)} />{name}
            </label>
          ))}
        </div>
      </div>
      {precheck && <Checks check={check} failed={failed} />}
      {check && !check.blocked && check.warnings > 0 && (
        <label className="row">
          <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
          已确认 {check.warnings} 项提示（写进修订说明，由项目经理确认）
        </label>
      )}
      <div className="sub" role="note">外发登记：导出即自动登记（文件、版本、哈希、操作人、时间）；平台不发邮件，由你自行交给客户。</div>
      <div className="row">
        <span className="f1" />
        <button type="button" className="u-btn" onClick={onClose}>取消</button>
        <button type="button" className="u-btn pri" disabled={busy || !ready} onClick={() => onExport(format, edition)}>{busy ? "导出中…" : "导出"}</button>
      </div>
    </dialog>
  );
}
