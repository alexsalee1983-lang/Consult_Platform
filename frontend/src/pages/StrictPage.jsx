// 六期 A220（issue 1516）：项目管理 › 严格保护（总成 5.11，演示 v10 strict 页）。五步进度、摘要卡审签、不回流与保留期提示。
// 只读汇总：登记同意、上传与撤下摘要卡仍在访谈准备页（StrictCards）；平台只见占位符，真名只在现场加密对照表里，真名版不回平台。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import { LoadFail, Loading, ProjectLoading } from "../components/common.jsx";
import { NO_BACKFLOW, retentionNote, STEP_STATE, strictSteps } from "../strictSteps.js";

export function StrictPage({ code }) {
  const [d, setD] = useState(null);
  const [fail, setFail] = useState(null);
  const load = useCallback(() => {
    setFail(null);
    Promise.all([api.project(code), api.consents(code), api.summaryCards(code)])
      .then(([p, consents, cards]) => setD({ p, consents, cards }))
      .catch((e) => setFail(e || true));
  }, [code]);
  useEffect(() => { load(); }, [load]);
  if (fail?.status === 404) return <ProjectLoading code={code} error={fail} />;   // issue 1952：非成员与其他项目页同一个 404 出口
  if (fail) return <LoadFail what="严格保护" onRetry={load} />;
  if (!d) return <Loading />;
  const { p, consents, cards } = d;
  if (p.tier !== "strict") {
    return (
      <>
        <PageHeader cap={`${p.code} · 项目管理`} title="严格保护" />
        <EmptyState title="本项目是标准保护">严格保护项目才有五步流程。</EmptyState>
      </>
    );
  }
  const steps = strictSteps(p, consents, cards);
  const cur = steps.find((s) => s.state === "mine");
  const live = (cards || []).filter((c) => !c.withdrawn);
  return (
    <>
      <PageHeader cap={`${p.code} · 项目管理`} title="严格保护" desc="五步流程（总成 5.11）">
        <span className="u-chip c-v">严格保护</span>
      </PageHeader>
      <div className="sbn" role="note" aria-label="严格保护说明">
        <span className="u-chip c-v">严格保护</span>
        <span className="sub">报告照常在平台写；平台只见占位符（〔部门 1〕〔系统 1〕），真名只在现场加密对照表里，真名版不回平台。</span>
      </div>
      <section className="pnl pad mt12" aria-label="五步进度">
        <h2 className="h2">五步进度</h2>
        <div className="col" role="list">
          {steps.map((s) => (
            <div key={s.key} role="listitem" data-state={s.state} className="row">
              <span className={`u-chip ${STEP_STATE[s.state].cls}`}>{STEP_STATE[s.state].label}</span>
              <b>{s.name}</b>
              <span className="sub">{s.note}</span>
            </div>
          ))}
        </div>
        {cur && <div className="sub mt8"><b>下一步：</b>{cur.name}。未经客户对接人审签的摘要卡不能上传，也不进入写稿。</div>}
      </section>
      <section className="pnl pad mt12" aria-label="摘要卡审签">
        <h2 className="h2">摘要卡审签</h2>
        {live.length ? (
          <div className="tbl-wrap">
            <table className="u-tbl">
              <thead><tr><th>卡</th><th>评估项</th><th>对接人审签</th><th>审签单</th></tr></thead>
              <tbody>
                {live.map((c) => (
                  <tr key={c.code}><td>{c.code}</td><td>{c.item}</td><td>{c.client_reviewed_on || "待审签"}</td><td>{c.client_sign_ref || "—"}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <EmptyState title="还没有上传摘要卡">在访谈准备页登记客户书面同意后，整批上传经对接人审签的摘要卡。</EmptyState>}
      </section>
      <section className="pnl pad mt12" aria-label="不回流与保留期">
        <h2 className="h2">不回流 · 结项后</h2>
        <div className="tbl-wrap">
          <table className="u-tbl">
            <tbody>
              {NO_BACKFLOW.map(([k, v]) => <tr key={k}><td>{k}</td><td>{v}</td></tr>)}
              <tr><td>资料保留</td><td>{retentionNote(p)}</td></tr>
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
