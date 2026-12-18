import { useEffect, useState } from "react";
import { api, DELETION_STATUS } from "../api.js";
import { DeclareInputs } from "../pages/Deletions.jsx";
import { LoadFail, Loading } from "./common.jsx";

// issue 1334（54-v4 收尾 › 数据处置 f-dispose）：处置清单表 客户资料 / 数量 / 处置方式 / 状态，数据取 GET /disposal（六期 A120）。
// 删除类须项目经理确认清单（勾声明 + 输代号，红线不放松）；确认有效后才能生成《数据处置确认书》交客户签收。
const METHOD = { delete: "删除", archive: "按合同归档", retain: "保留", onsite: "现场删除" };

export function disposalStatus(r, inv) {
  if (r.method === "retain") return ["保留", "c-n"];
  if (r.method === "archive" && inv.archived) return ["已归档", "c-g"];
  if (r.method === "delete" && inv.deletion) {
    const st = DELETION_STATUS[inv.deletion.status];
    return [st?.label || inv.deletion.status, st?.cls || "c-n"];
  }
  const due = inv.retention?.deletion_due_on;
  return due ? [`${due.slice(5)} 到期`, "c-n"] : ["验收后起算", "c-a"];
}

export default function Disposal({ code, isManager }) {
  const [inv, setInv] = useState(null);
  const [loadErr, setLoadErr] = useState(false);
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [declared, setDeclared] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = () => api.disposal(code).then((x) => { setInv(x); setLoadErr(false); }).catch(() => setLoadErr(true));
  useEffect(() => { load(); }, [code]);   // eslint-disable-line react-hooks/exhaustive-deps

  async function confirm() {
    setBusy(true);
    setError("");
    try {
      await api.disposalConfirm(code, typed.trim());
      setOpen(false);
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  if (!inv) return loadErr ? <LoadFail what="处置清单" onRetry={load} /> : <Loading inline what="处置清单" />;
  const c = inv.confirmed;
  const chip = c?.valid ? ["清单已确认", "c-g"] : c ? ["清单有变，须重新确认", "c-a"] : ["清单待项目经理确认", "c-a"];
  return (
    <div className="col g6" aria-label="处置清单">
      <div className="tbl-wrap">
        <table className="tbl" aria-label="处置清单表">
          <thead><tr><th>客户资料</th><th>数量</th><th>处置方式</th><th>状态</th></tr></thead>
          <tbody>
            {inv.items.map((r) => {
              const [label, cls] = disposalStatus(r, inv);
              return (
                <tr key={r.key}>
                  <td>{r.name}</td>
                  <td>{r.count ?? "—"}</td>
                  <td title={r.method_name}>{METHOD[r.method] || r.method}</td>
                  <td><span className={`u-chip ${cls}`}>{label}</span></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {(inv.statutory || []).length > 0 && (
        <div className="col g4" aria-label="法定须保留底稿">
          <span className="cap">法定须保留的底稿（{inv.statutory.length} 份，按清单单列，不随删除）</span>
          <div className="tbl-wrap">
            <table className="tbl" aria-label="法定须保留底稿表">
              <thead><tr><th>交付件</th><th>法规依据</th><th>标注人</th><th>处置方式</th></tr></thead>
              <tbody>
                {inv.statutory.map((d) => (
                  <tr key={d.code}><td>{d.title}</td><td>{d.basis || "—"}</td><td>{d.by || "—"}</td><td><span className="u-chip c-a">{d.method}</span></td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {inv.who && (
        <ul className="lst sub" aria-label="谁能点">
          <li>{inv.who.confirm}</li>
          <li>{inv.who.final}</li>
        </ul>
      )}
      <div className="row g8">
        <span className={`u-chip ${chip[1]}`}>{chip[0]}</span>
        <span className="sub">删除需项目经理确认，完成后生成确认书交客户签收。</span>
        <span className="f1" />
        {isManager && !c?.valid && !open && <button className="u-btn sm" onClick={() => setOpen(true)}>确认处置清单</button>}
      </div>
      {open && (
        <div className="col g6">
          <DeclareInputs code={code} value={typed} setValue={setTyped} declared={declared} setDeclared={setDeclared}
            text="确认按删除约定删除上列客户资料" />
          {error && <div className="err" role="alert">{error}</div>}
          <div className="row">
            <button className="u-btn pri" disabled={busy || !declared || typed.trim() !== code} onClick={confirm}>确认</button>
            <button className="u-btn" disabled={busy} onClick={() => { setOpen(false); setError(""); }}>取消</button>
          </div>
        </div>
      )}
    </div>
  );
}
