// 六期 issue 1231（A5 第四批，54-v4 MD.export）：统一导出框——版本（客户版 / 内部版）+ 格式，
// 导出即自动登记（文件、版本、哈希、操作人、时间）；平台不发邮件，不另建“发送包”。原生 <dialog>，不加依赖。
import { useEffect, useRef, useState } from "react";

const EDITIONS = [
  ["client", "客户版", "页眉为客户密级标识，交客户用"],
  ["internal", "内部版", "页眉标“公司内部 · 不对外”，文件名带“内部版”，只在公司内部流转"],
];

export default function ExportDialog({ title, hasPpt = false, busy = false, onExport, onClose }) {
  const [edition, setEdition] = useState("client");
  const [format, setFormat] = useState("docx");
  const ref = useRef(null);
  useEffect(() => {
    const d = ref.current;
    if (d && typeof d.showModal === "function" && !d.open) d.showModal();
  }, []);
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
      <div className="sub" role="note">外发登记：导出即自动登记（文件、版本、哈希、操作人、时间）；平台不发邮件，由你自行交给客户。</div>
      <div className="row">
        <span className="f1" />
        <button type="button" className="btn" onClick={onClose}>取消</button>
        <button type="button" className="btnp" disabled={busy} onClick={() => onExport(format, edition)}>{busy ? "导出中…" : "导出"}</button>
      </div>
    </dialog>
  );
}
