import { useCallback, useEffect, useState } from "react";
import RelLink from "./RelLink.jsx";
import { api } from "../api.js";

// 六期 A167：项目主数据 · 按字段可改（54-v4 设置 › 团队与转交）。
// 可改：项目经理直接改，改后显示“已留痕”；立项后只读：没有编辑控件，链到变更登记册；签回与原件：只读，只能追加更正。
const CHIP = { edit: "c-g", change: "c-a", locked: "c-n" };

export default function FieldMatrix({ code }) {
  const [m, setM] = useState(null);
  const [draft, setDraft] = useState({});
  const [saved, setSaved] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api.fieldMatrix(code).then(setM).catch((e) => setError(e.message)), [code]);
  useEffect(() => { load(); }, [load]);

  async function save(f) {
    setBusy(true); setError(""); setSaved("");
    try {
      await api.patchProject(code, { [f.key]: draft[f.key] ?? f.current });
      setSaved(f.key);
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const changeLink = <RelLink to={`/project/${encodeURIComponent(code)}/requirements`}>去变更登记册</RelLink>;
  return (
    <section className="pnl pad" aria-label="项目主数据按字段可改">
      <div className="sb">
        <h2 className="h2">项目主数据 · 按字段可改</h2>
        <span className="sub">可改的直接改并留痕；立项后只读的只能经变更登记改</span>
      </div>
      {m && (
        <div className="tbl-wrap">
        <table className="tbl">
          <thead><tr><th>字段</th><th>当前</th><th>能怎么改</th></tr></thead>
          <tbody>
            {m.fields.map((f) => (
              <tr key={f.key}>
                <td>{f.label}</td>
                <td>
                  {f.can_edit ? (
                    <span className="row" style={{ gap: 4 }}>
                      <label className="field">
                        <span className="sr">{f.label}</span>
                        <input value={draft[f.key] ?? (f.current === "—" ? "" : f.current)} maxLength={128} disabled={busy}
                          onChange={(e) => setDraft((d) => ({ ...d, [f.key]: e.target.value }))} />
                      </label>
                      <button type="button" className="btn sm" disabled={busy} onClick={() => save(f)}>保存</button>
                      {saved === f.key && <span className="chip c-g">已留痕</span>}
                    </span>
                  ) : f.current}
                </td>
                <td>
                  <span className={`chip ${CHIP[f.mode] || "c-n"}`}>{f.mode_name}</span>
                  <span className="sub ml6">{f.rule}</span>
                  {f.mode === "change" && <span className="ml6">{changeLink}</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      )}
      {m && !m.manager && <div className="sub">项目主数据由本项目的项目经理维护。</div>}
      {error && <div className="err" role="alert">{error}</div>}
    </section>
  );
}
