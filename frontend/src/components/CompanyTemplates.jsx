// 六期 A168（#985）：规则与阈值 › 公司模板。知识管理员上传新版本（写修订说明），可试导出样张、与生效版对比；
// 业务负责人审批后生效（批准前旧版继续用，不需要专家认可）；项目经理只读。
// 程序锁定区（资质边界页脚、密级标识、修订说明位）缺一项即拒收。系统管理员只管存储与备份，不在这里。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { notifyTodos } from "../cockpit/view.js";
import { useAuth } from "../auth.jsx";
import { Loading } from "./common.jsx";
import { EmptyState, StatusChip } from "./kit.jsx";

const TONE = { active: "ok", pending: "warn", rejected: "danger", superseded: "muted" };

function errText(e) {
  const d = e?.detail;
  if (d && typeof d === "object") return [d.summary, d.hint].filter(Boolean).join("。");
  return String(d || e?.message || "操作失败");
}

export default function CompanyTemplates() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [file, setFile] = useState(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [cmp, setCmp] = useState(null);
  const [rejecting, setRejecting] = useState(null);
  const [reason, setReason] = useState("");

  const load = () => api.companyTemplates().then((d) => { setData(d); setError(""); })
    .catch((e) => setError(e?.status === 403 ? "没有权限查看公司模板" : errText(e)));
  useEffect(() => { load(); }, []);

  async function run(fn, ok) {
    setBusy(true);
    setMsg("");
    try {
      await fn();
      notifyTodos();   // #1092：批准 / 退回模板审批卡后，深链进来的 TaskBack 回我的任务
      setMsg(ok);
      await load();
    } catch (e) {
      setMsg(errText(e));
    } finally {
      setBusy(false);
    }
  }

  if (!data) return <Loading error={error} what="公司模板" />;
  const { mode, versions, locks } = data;
  return (
    <section className="pnl pad" aria-label="公司模板">
      <div className="row mb8">
        <b className="sm">公司模板（Word 报告母版）</b>
        <span className="sp" />
        {mode === "readonly" && <StatusChip>只读</StatusChip>}
      </div>
      {!data.storage && <div className="sub" role="status">对象存储未启用，暂不能上传模板，导出使用内置模板。</div>}
      {versions.length === 0
        ? <EmptyState title="还没有公司模板">导出使用内置模板。</EmptyState>
        : (
          <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>版本</th><th>状态</th><th>修订说明</th><th>上传</th><th /></tr></thead>
            <tbody>
              {versions.map((v) => (
                <tr key={v.id}>
                  <td>{v.label}</td>
                  <td><StatusChip tone={TONE[v.status] || "muted"}>{v.status_name}</StatusChip></td>
                  <td>{v.note}{v.reject_reason ? `（退回理由：${v.reject_reason}）` : ""}</td>
                  <td className="t3">{v.uploaded_by}</td>
                  <td className="row g6">
                    {mode !== "readonly" && <button className="u-btn sm" onClick={() => api.companyTemplateTrial(v.id).catch((e) => setMsg(errText(e)))}>试导出</button>}
                    <button className="u-btn sm" onClick={() => api.companyTemplateCompare(v.id).then(setCmp).catch((e) => setMsg(errText(e)))}>对比</button>
                    {mode === "approve" && v.status === "pending" && (
                      <>
                        <button className="u-btn pri sm" disabled={busy} onClick={() => run(() => api.approveCompanyTemplate(v.id), `${v.label} 已批准，新导出起用这一版`)}>批准</button>
                        <button className="u-btn sm" disabled={busy} onClick={() => { setRejecting(v.id); setReason(""); }}>退回</button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        )}
      {rejecting && (
        <div className="row mt8 g6">
          <input aria-label="退回理由" placeholder="退回理由（必填）" value={reason} onChange={(e) => setReason(e.target.value)} />
          <button className="u-btn pri sm" disabled={busy || !reason.trim()}
            onClick={() => run(() => api.rejectCompanyTemplate(rejecting, reason.trim()), "已退回").then(() => setRejecting(null))}>确认退回</button>
          <button className="u-btn sm" onClick={() => setRejecting(null)}>取消</button>
        </div>
      )}
      {cmp && (
        <div className="pnl flat mt8" aria-label="版本对比">
          <div className="row"><b className="sm">对比 · {cmp.version} 与 {cmp.base}</b><span className="sp" /><button className="u-btn sm" onClick={() => setCmp(null)}>关闭</button></div>
          <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>部位</th><th /></tr></thead>
            <tbody>
              {cmp.rows.map((r) => (
                <tr key={r.part}><td>{r.part}</td>
                  <td><StatusChip tone={r.locked ? "muted" : r.changed ? "warn" : "muted"}>{r.locked ? "锁定" : r.changed ? "改动" : "一致"}</StatusChip></td></tr>
              ))}
            </tbody>
          </table>
          </div>
        </div>
      )}
      {mode === "maintain" && data.storage && (
        <div className="row mt12 g6 wrap">
          <input type="file" accept=".docx" aria-label="模板文件" onChange={(e) => setFile(e.target.files?.[0] || null)} />
          <input aria-label="修订说明" placeholder="修订说明：这一版改了什么" value={note} onChange={(e) => setNote(e.target.value)} />
          <button className="u-btn pri sm" disabled={busy || !file || !note.trim()}
            onClick={() => run(() => api.uploadCompanyTemplate(file, note.trim()), "已上传，锁定区检查通过，等业务负责人审批").then(() => setNote(""))}>上传新版本</button>
        </div>
      )}
      {msg && <div className="sub mt8" role="status">{msg}</div>}
      <div className="sub t2" style={{ marginTop: 12, lineHeight: 1.9 }}>
        程序锁定区：{(locks || []).join("、")}——上传时自动检查，缺了就拒收；导出时由平台填写，模板不能改写。<br />
        知识管理员上传并维护版本，可“试导出”看效果并与上一版对比 → 业务负责人批准后生效（批准前旧版继续用）。<br />
        客户指定模板在项目“设置 › 对外格式”上传（客户资料，随项目删除）。系统管理员只负责模板文件存储与备份。
      </div>
    </section>
  );
}

// 项目 设置 › 对外格式：客户指定模板。项目经理上传或删除；严格保护不收。
export function ClientTemplate({ code }) {
  const { user } = useAuth();
  const [isManager, setIsManager] = useState(false);
  const [st, setSt] = useState(null);
  const [file, setFile] = useState(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => api.clientTemplate(code).then(setSt).catch((e) => setMsg(errText(e)));
  useEffect(() => { load(); }, [code]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    api.members(code)
      .then((ms) => setIsManager(ms.some((m) => m.username === user?.username && m.project_role === "manager")))
      .catch(() => setIsManager(false));
  }, [code, user]);

  async function run(fn, ok) {
    setBusy(true);
    setMsg("");
    try { await fn(); setMsg(ok); await load(); } catch (e) { setMsg(errText(e)); } finally { setBusy(false); }
  }

  if (!st) return <Loading error={msg} what="对外格式" />;
  const t = st.template;
  return (
    <section className="pnl pad" aria-label="对外格式">
      <h3>对外格式</h3>
      <div className="sub">
        {t ? <>导出使用客户指定模板（{t.uploaded_by} 上传）。</> : <>未上传客户模板，导出使用生效中的公司模板。</>}
        客户模板属于客户资料，随项目资料删除；须保留程序锁定区（资质边界页脚、密级标识、修订说明位）。
      </div>
      {st.strict && <div className="sub" role="status">严格保护项目资料不出客户现场，不接收客户模板。</div>}
      {isManager && st.storage && !st.strict && (
        <div className="row mt8 g6">
          <input type="file" accept=".docx" aria-label="客户模板文件" onChange={(e) => setFile(e.target.files?.[0] || null)} />
          <button className="u-btn pri sm" disabled={busy || !file} onClick={() => run(() => api.uploadClientTemplate(code, file), "已上传，新导出起用客户模板")}>上传客户模板</button>
          {t && <button className="u-btn sm" disabled={busy} onClick={() => run(() => api.deleteClientTemplate(code), "已删除，导出改用公司模板")}>删除</button>}
        </div>
      )}
      {msg && <div className="sub" role="status">{msg}</div>}
    </section>
  );
}
