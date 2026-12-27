// 六期 A213（#1500；总成 v3.2 交付管理 › 交付件，调研与数据同步优化方案 6.3）：公司模板升版后项目侧角标。
// 项目只记“用的哪个版本号”：已生成未外发的交付件出“有新版 vN”角标，点开看差异，项目经理一键“按新版重套”
// （壳直接套，内容变化涉及的章标“需更新”，不改正文、不调模型）；已外发、已签的只提示走更正或变更。
// 没有可提示的项时整块不显示。颜色：需更新 = 琥珀小点（总成附录 B #1）。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import Drawer from "./Drawer.jsx";
import UpdateBadge from "./UpdateBadge.jsx";

function errText(e) {
  const d = e?.detail;
  return String((d && typeof d === "object" ? d.summary : d) || e?.message || "操作失败");
}

function DiffList({ diff }) {
  if (!diff.length) return <div className="sub">与所用版本相比没有可见差异。</div>;
  return (
    <ul aria-label="模板差异">
      {diff.map((x) => (
        <li key={x.part}>
          <b>{x.part}</b> <span className="sub">{x.layout ? "壳（版式），重套直接生效" : "内容，涉及的章标“需更新”"}</span>
          {x.diff.length > 0 && (
            <ul>{x.diff.map((ln, i) => <li key={i} className="sub">{ln.op === "+" ? "新增" : "删去"}：{ln.text}</li>)}</ul>
          )}
        </li>
      ))}
    </ul>
  );
}

export default function TemplateUpdates({ code }) {
  const [st, setSt] = useState(null);
  const [open, setOpen] = useState("");
  const [done, setDone] = useState([]);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api.templateUpdates(code).then(setSt).catch(() => setSt(null)), [code]);
  useEffect(() => { load(); }, [load]);

  async function rebase(dcode) {
    setBusy(true);
    setMsg("");
    try {
      const r = await api.rebaseTemplate(code, dcode);
      setDone(r.rebased || []);
      setSt(r);
      setOpen("");
    } catch (e) { setMsg(errText(e)); } finally { setBusy(false); }
  }

  const items = st?.items || [];
  const cur = items.find((x) => x.code === open);
  const kind = st?.client_template ? "客户模板" : "公司模板";
  // issue 2033（60-v10 交付管理 › 交付件 › 模板版本）：常驻一块表——交付件 | 所用模板 | 版本 | 操作；没有新版时一行说明
  return (
    <section className="pnl pad" aria-label="模板版本">
      <div className="sb"><h3 className="h2">模板版本</h3><span className="sub">项目只记所用版本号，不存副本；已外发、已签的不动</span></div>
      <div className="tbl-wrap">
        <table className="tbl" aria-label="模板版本表">
          <thead><tr><th>交付件</th><th>所用模板</th><th>版本</th><th /></tr></thead>
          <tbody>
            {items.map((x) => (
              <tr key={x.code} data-code={x.code}>
                <td>{x.title}</td><td className="sub">{kind}</td>
                <td><span className="row g6"><span className="mono">v{x.used}</span><UpdateBadge label={x.label} onClick={() => setOpen(x.code)} /></span></td>
                <td>{x.locked ? <span className="sub" role="note">{x.hint}</span>
                  : st.can_rebase ? <button type="button" className="u-btn sm" disabled={busy} onClick={() => setOpen(x.code)}>按新版重套</button>
                    : <span className="sub">项目经理可重套</span>}</td>
              </tr>
            ))}
            {!items.length && (
              <tr><td className="sub">本项目交付件</td><td className="sub">{st ? kind : "…"}</td>
                <td className="mono">{st?.latest ? `v${st.latest}` : "—"}</td>
                <td className="sub">{st ? (st.client_template ? "客户模板不受公司模板升版影响" : "所用模板都是生效版") : "正在读取…"}</td></tr>
            )}
          </tbody>
        </table>
      </div>
      <div className="sub mt6">公司模板升版不会自动替换；客户模板不受影响。</div>
      {done.map((x) => (
        <div key={`done-${x.code}`} className="row" role="status">
          <span className="u-chip c-a"><span className="dot a" aria-hidden="true" /> 需更新</span>
          <span className="sub">{x.code} 已按新版 v{x.to} 重套，{x.marked ? `${x.marked} 章标“需更新”，请改写后再提交` : "只换版式，没有章需要改写"}</span>
        </div>
      ))}
      {msg && <div className="sub" role="alert">{msg}</div>}
      {cur && (
        <Drawer title={`${cur.code} ${cur.label}`} onClose={() => setOpen("")}>
          <div className="sub">当前用 v{cur.used}，生效版 v{cur.latest}。</div>
          <DiffList diff={cur.diff} />
          {cur.locked ? <div className="sub" role="note">{cur.hint}</div>
            : st.can_rebase ? <button type="button" className="u-btn pri sm" disabled={busy} onClick={() => rebase(cur.code)}>按新版重套</button>
              : <div className="sub">只有本项目的项目经理能按新版重套。</div>}
        </Drawer>
      )}
    </section>
  );
}
