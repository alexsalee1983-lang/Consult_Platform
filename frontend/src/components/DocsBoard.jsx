// issue 1229（54-v4 P.docs）：交付管理 › 交付件——交付件总表（类型 / 四态 / 内部版 / 客户版 / 下一步，另列对外文件）与资料台账。
// 跨节点汇总，只查不干活：编辑在各工序页的统一工作台里，导出自动登记；资料导入在 现场访谈 › 回收 › 资料 的导入栏里做。
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { delivTo } from "../cockpit/navTree.js";
import { can } from "../allowed.js";
import { api } from "../api.js";
import { askConfirm } from "./ConfirmDialog.jsx";
import { delivName } from "../delivNames.js";
import { docKind, docRow, outFiles } from "../delivery.js";
import { LoadFail, Loading, useFails } from "./common.jsx";
import RelLink from "./RelLink.jsx";

const base = (code) => `/project/${encodeURIComponent(code)}`;
// issue 1373（54-v4 P.docs）：交付件、对外文件两表同一组列
const COLS = ["交付件", "视图", "状态", "当前版本", "客户手里", "下一步"];

// issue 1880（总成附录 C、AC-docs-07）：已签且需更新的行，签署人（后端 allowed_actions 带 resign）见“补签”，点开签署弹框
async function resign(p, d, done, fail) {
  const r = await askConfirm({ title: `补签 ${delivName(d.code, d.title)}？`, okText: "确认补签", reason: "补签说明（上游变更为何不影响本件结论）",
    risk: "原签署版本不动；补签记入签署记录并清除“需更新”。签署不可代理。" });
  if (r) api.signoffAction(p.code, d.code, "resign", r).then(done, (e) => fail(e.message || "补签失败"));
}

export function DocsTable({ p, out, msg, onExportStage, onChanged }) {
  const [acks, setAcks] = useState({});
  const [err, setErr] = useState("");
  const [files, setFiles] = useState(null);
  const { bad, load } = useFails();
  const live = p.deliverables.filter((d) => !d.dropped);
  const codes = live.map((d) => d.code).join(",");
  const loadAcks = useCallback(() => {
    for (const c of codes ? codes.split(",") : []) api.clientAcks(p.code, c).then((a) => setAcks((o) => ({ ...o, [c]: a })), () => {});
  }, [p.code, codes]);
  useEffect(loadAcks, [loadAcks]);
  const loadFiles = useCallback(() => { load("files", () => api.clientFiles(p.code), setFiles); }, [p.code, load]);
  useEffect(loadFiles, [loadFiles]);
  // issue 1530：定制里开了“调研周报”才进总表（默认关），内容取每日进度摘要汇总，程序出
  const [weekly, setWeekly] = useState(null);
  useEffect(() => { api.researchWeekly(p.code).then((w) => setWeekly(w?.on ? w : null), () => setWeekly(null)); }, [p.code]);
  const comps = {};
  for (const st of out?.stages || []) for (const d of st.deliverables || []) comps[d.code] = d.components || [];
  const stages = (out?.stages || []).map((s) => s.stage).filter(Boolean);
  return (
    <section className="pnl pad">
      <div className="sub">跨节点汇总，全项目一份；状态四种：起草中、内部评审、客户确认中、定稿。编辑都在各工序页的统一工作台里，导出自动登记。</div>
      {msg && <div className="sub" role="status">{msg}</div>}
      {err && <div className="err" role="alert">{err}</div>}
      <div className="cap mt8">交付件</div>
      <div className="tbl-wrap">
        <table className="tbl" aria-label="交付件总表">
          <thead><tr>{COLS.map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>
            {live.map((d) => {
              const r = docRow(d, acks[d.code]);
              return (
                <tr key={d.code}>
                  <td><Link to={delivTo(p.code, d.code)}>{delivName(d.code, d.title)}</Link></td>
                  <td className="sub">{docKind(comps[d.code])}</td>
                  <td><span className={`u-chip ${r.cls}`}>{r.state}</span></td>
                  <td className="mono">{r.internal}</td>
                  <td className="sub">{r.client}</td>
                  <td className="sub">{r.next}
                    {d.status === "signed" && d.stale && can(d, "resign") && (
                      <button type="button" className="u-btn sm ml8" onClick={() => { setErr(""); resign(p, d, () => onChanged?.(), setErr); }}>补签</button>)}
                  </td>
                </tr>
              );
            })}
            {weekly && (
              <tr>
                <td><RelLink to={`${base(p.code)}/n2-run`}>调研周报</RelLink></td>
                <td className="sub">程序汇总</td>
                <td><span className="u-chip c-n">本周 {weekly.sessions} 场</span></td>
                <td className="mono">{weekly.week_start}～{weekly.week_end}</td>
                <td className="sub">—</td>
                <td className="sub">合同要求交周报：本周进展由每日进度摘要汇总</td>
              </tr>)}
          </tbody>
        </table>
      </div>
      {weekly && <div className="sub mt8" aria-label="调研周报本周进展">{weekly.text}</div>}
      {stages.length > 0 && (
        <div className="row wrap mt8" aria-label="阶段包">
          {stages.map((s) => <button key={s} type="button" className="u-btn" onClick={() => onExportStage(s)}>导出阶段包 · {s}</button>)}
          <span className="sub">未签署的带“草稿”页眉</span>
        </div>
      )}
      <div className="cap mt8">对外文件（同一工作台：在线编辑留痕 / 导入离线修改 / 导入客户批注 / 导出自动登记）</div>
      {bad.files ? <LoadFail what="对外文件" onRetry={loadFiles} /> : !files ? <Loading what="对外文件" /> : (
        <div className="tbl-wrap">
          <table className="tbl" aria-label="对外文件">
            <thead><tr>{COLS.map((c) => <th key={c}>{c}</th>)}</tr></thead>
            <tbody>
              {outFiles(files).map((f) => (
                <tr key={f.kind}>
                  <td>{f.name}</td><td className="sub">{f.type}</td>
                  <td><span className={`u-chip ${f.exported ? "c-g" : "c-n"}`}>{f.exported ? "已导出" : "未导出"}</span></td>
                  <td className="mono">{f.version}</td>
                  <td className="sub">{f.client}</td>
                  <td className="sub">{f.exported ? "—" : "需要时在所属工作台导出（自动登记）"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const MAT_CLS = { stored: "c-g", offline: "c-c", substitute: "c-n", missing: "c-a", blocked: "c-r" };

export function MaterialLedger({ code }) {
  const [v, setV] = useState(null);
  const { bad, load } = useFails();
  const reload = useCallback(() => { load("m", () => api.materials(code), setV); }, [code, load]);
  useEffect(reload, [reload]);
  const b = base(code);
  return (
    <>
      <section className="pnl pad" aria-label="资料台账">
        <div className="sub">全项目资料清单，只查不干活；导入在 现场访谈 › 回收 › 资料 的导入栏里做。</div>
        {bad.m ? <LoadFail what="资料台账" onRetry={reload} /> : !v ? <Loading what="资料台账" /> : (
          <div className="tbl-wrap">
            <table className="tbl" aria-label="资料台账">
              <thead><tr><th>清单项</th><th>提供人</th><th>状态</th><th>文件</th></tr></thead>
              <tbody>
                {v.items.map((x) => (
                  <tr key={x.code}>
                    <td>{x.code} {x.name}</td>
                    <td className="sub">{x.provider || "—"}</td>
                    <td>
                      <span className={`u-chip ${MAT_CLS[x.status] || "c-n"}`}>{x.status_name}</span>
                      {x.overdue && <span className="u-chip c-r">逾期 · 约定 {x.due_on}</span>}
                    </td>
                    <td className="sub">{x.evidence_code || x.note || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <div className="row mt8" aria-label="相关">
        <RelLink to={`${b}/n2-run?tab=collect`}>现场调研 › 回收（本阶段）</RelLink>
        <RelLink to={`${b}/p0-facts?view=contract`}>合同要点卡</RelLink>
        <RelLink to={`${b}/n1-meet`}>授权书（关口①）</RelLink>
        <RelLink to={`${b}/settings?tab=team`}>客户通讯录（维护）</RelLink>
        <RelLink to={`${b}/settings?tab=custom`}>四层定制</RelLink>
      </div>
    </>
  );
}
