// 六期 工序 v2 5.7 / 6.13（issue 1503）：会后关口页——统一三关口（启动会后 ①、中期汇报会后 ②、结项汇报会后 ③）
// 与合同另有阶段验收时映射出的可选关口（方案评审会后）。清单 + 放行用 GateChecklist；关口 ③ 只留“验收单签回”一项，
// 下面附合同映射清单（验收条款、付款节点逐条对照，满足 / 未满足），项目经理可手改映射，改动留修订。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { fmtTime } from "../localDate.js";
import GateChecklist from "./GateChecklist.jsx";
import { RelLink, StatusChip } from "./kit.jsx";

export default function MeetingGate({ code, gid }) {
  const [v, setV] = useState(null);
  const [msg, setMsg] = useState("");
  const load = useCallback(() => api.gates(code).then(setV).catch(() => setV(null)), [code]);
  useEffect(() => { load(); }, [load]);
  const g = (v?.gates || []).find((x) => x.id === gid);
  if (!g) return null;                     // 可选关口只在合同映射里有阶段验收时出现
  const setMap = (entry, gate) => {
    setMsg("");
    api.setGateMap(code, entry, gate || null, v.map_revision).then(setV)
      .catch((e) => { setMsg(e.detail?.message || e.message || "没改成"); load(); });
  };
  return (
    <div className="mt8" data-gate={g.id} aria-label="会后关口">
      <h3 className="h3">会后关口</h3>{/* issue 2034（60-v10 会后关口）：区块标题与“通过关口 ①”按钮 */}
      <GateChecklist code={code} title={`${g.name} · ${g.title}（${g.after}）`} checks={g.checks} released={g.released}
        canRelease={(g.allowed_actions || []).includes("release")} blockedReason={g.blocked_reason} okText={`通过${g.name}`}
        onRelease={() => api.releaseGate(code, g.id).then(setV)} />
      {g.id === "1" && !g.released && (
        <div className="sub mb8">范围与计划确认单、授权与告知书签回在启动材料页登记 · <RelLink to={`/project/${encodeURIComponent(code)}/n1-mat`}>去处理</RelLink></div>
      )}
      {g.id === "3" && v.accepted_on && <div className="sub mb8">验收日 {v.accepted_on}，收尾倒计时由此起算（保留期到 {v.deletion_due_on || "—"}）</div>}
      {g.id === "3" && <ContractMap v={v} canEdit={(v.allowed_actions || []).includes("edit_map")} onSet={setMap} />}
      {msg && <div className="sub" role="alert">{msg}</div>}
    </div>
  );
}

// 合同映射清单：合同要点基线（验收标准、付款节点）逐条 → 关口，满足 = 所挂关口清单已满足或已放行
export function ContractMap({ v, canEdit, onSet }) {
  const rows = v?.map || [];
  const name = (id) => (v.choices || []).find((c) => c.id === id)?.name || "未映射";
  return (
    <section className="pnl pad mb8" aria-label="合同映射清单">
      <div className="sb"><span className="cap">合同映射清单</span>
        <span className="sub">修订 {v.map_revision}{v.map_revisions?.[0] ? ` · ${v.map_revisions[0].actor} 于 ${fmtTime(v.map_revisions[0].created_at)} 改` : ""}</span></div>
      {!rows.length ? <div className="sub">合同要点里没有验收条款和付款节点</div> : (
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>类别</th><th>条款</th><th>挂在</th><th>对照</th></tr></thead>
            <tbody>
              {rows.map((x) => (
                <tr key={x.id} data-entry={x.id}>
                  <td>{x.kind_name}</td>
                  <td>{x.text}</td>
                  <td>{canEdit ? (
                    <select aria-label="挂在哪个关口" value={x.gate} onChange={(e) => onSet(x.id, e.target.value)}>
                      {!x.gate && <option value="">未映射</option>}
                      {(v.choices || []).map((c) => <option key={c.id} value={c.id}>{`${c.name}（${c.after}）`}</option>)}
                    </select>
                  ) : name(x.gate)}{x.manual && <span className="sub"> · 手改</span>}</td>
                  <td><StatusChip tone={x.met ? "ok" : "danger"}>{x.met ? "满足" : "未满足"}</StatusChip></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="sub mt8">映射按合同验收条款和付款节点自动给初值；项目经理可手改，改动留修订。</div>
    </section>
  );
}
