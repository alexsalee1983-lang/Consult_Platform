// 六期 A220（issue 1516）：项目管理 › 严格保护（总成 5.11，演示 v10 strict 页）。五步进度、摘要卡审签、不回流与保留期提示。
// 只读汇总：登记同意、上传与撤下摘要卡仍在访谈准备页（StrictCards）；平台只见占位符，真名只在现场加密对照表里，真名版不回平台。
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import { LoadFail, Loading, ProjectLoading } from "../components/common.jsx";
import { NO_BACKFLOW, retentionNote, STEP_STATE, strictSteps } from "../strictSteps.js";

// issue 2033（60-v10 strict 五步进度图）：五格横排，完成绿、当前琥珀、等前一步灰；只用 SVG 属性与主题令牌
const STEP_FILL = { done: "var(--ok)", mine: "var(--amber)", wait: "var(--s3)" };
function StepsChart({ steps }) {
  const W = 980, w = W / steps.length;
  return (
    <svg viewBox={`0 0 ${W} 70`} width="100%" role="img" aria-label={`五步进度：${steps.map((s) => `${s.name}${STEP_STATE[s.state].label}`).join("、")}`}>
      {steps.map((s, i) => (
        <g key={s.key} data-st={s.state}>
          <rect x={i * w + 4} y={8} width={w - 8} height={30} rx={4} fill={STEP_FILL[s.state]} opacity={s.state === "wait" ? 1 : 0.85} />
          <text x={i * w + w / 2} y={28} textAnchor="middle" fontSize="13" fill={s.state === "wait" ? "var(--tx2)" : "var(--obs)"}>{s.name}</text>
          <text x={i * w + w / 2} y={58} textAnchor="middle" fontSize="11" fill="var(--tx3)">{STEP_STATE[s.state].label}</text>
        </g>
      ))}
    </svg>
  );
}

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
  const root = `/project/${encodeURIComponent(p.code)}`;
  const prep = `${root}/n2-prep`;   // 登记同意、上传摘要卡在调研准备页（StrictCards）
  return (
    <>
      <PageHeader cap={`${p.code} · 项目管理`} title="严格保护" desc="五步流程（总成 5.11）">
        <span className="u-chip c-v">严格保护</span>
        <Link className="u-btn sm" to={`${prep}`} title="现场工具与空白模板在调研准备页下载">下载现场工具</Link>
      </PageHeader>
      <div className="sbn" role="note" aria-label="严格保护说明">
        <span className="u-chip c-v">严格保护</span>
        <span className="sub">报告照常在平台写；平台只见占位符（〔部门 1〕〔系统 1〕），真名只在现场加密对照表里，真名版不回平台。</span>
      </div>
      <section className="pnl pad mt12" aria-label="五步进度">
        <h2 className="h2">五步进度</h2>
        <StepsChart steps={steps} />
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
      <div className="ck2 mt12">
      <section className="pnl pad" aria-label="摘要卡审签">
        <div className="row g8"><h2 className="h2">摘要卡审签</h2><span className="sub">客户对接人逐份审签</span><span className="f1" /><Link className="u-btn sm" to={prep}>上传</Link></div>
        {live.length ? (
          <div className="tbl-wrap">
            <table className="u-tbl">
              <thead><tr><th>卡</th><th>评估项</th><th>来源（占位）</th><th>对接人审签</th><th>审签单</th><th>机密级检测</th><th>状态</th></tr></thead>
              <tbody>
                {live.map((c) => (
                  <tr key={c.code}><td>{c.code}</td><td>{c.item}</td><td>{(c.onsite_refs || []).join("、") || "—"}</td>
                    <td>{c.client_reviewed_on || "待审签"}</td><td>{c.client_sign_ref || "—"}</td>
                    <td>通过</td><td><span className="u-chip c-g">已上传</span></td></tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <EmptyState title="还没有上传摘要卡">在调研准备页登记客户书面同意后，整批上传经对接人审签的摘要卡；上传先过机密级检测，命中整份拦截。</EmptyState>}
      </section>
      <section className="pnl pad" aria-label="占位符写稿示意">
        <div className="row g8"><h2 className="h2">占位符写稿示意</h2><span className="sub">示意，非本项目正文</span></div>
        <h4 className="m0 mt8">3.2 安全运维值守</h4>
        <p className="sub">〔部门 4〕夜间值守为 5×8，〔系统 2〕的告警由值班人次日处理；对照要求存在差距，整改建议见 5.3。</p>
        <p className="sub">依据：摘要卡编号 · 审阅、质量门禁、签署照常。</p>
        <div className="row mt6"><Link className="u-btn sm" to={`${root}/n3-report?tab=wb`} title="平台只存占位符版，导出即占位符版；回现场用现场工具换回真名">导出占位符版</Link></div>
      </section>
      </div>
      <section className="pnl pad mt12" aria-label="不回流与保留期">
        <h2 className="h2">不回流 · 结项后</h2>
        <div className="tbl-wrap">
          <table className="u-tbl">
            <thead><tr><th>项</th><th>本项目</th></tr></thead>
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
