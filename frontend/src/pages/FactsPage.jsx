// 六期 #1180：中期汇报 › 事实 = 事实清单工作台（总成 5.3，示意 54-v4 `#n3-facts`），替换四期分析页。
// 差距判定的唯一输入：问卷、访谈、观察、资料 → 事实。左栏按控制域分大纲，中间事实表默认只列要你看的（待你确认、冲突、缺证），
// 确认动作复用事实确认件（D3Facts，survey/facts 接口）；右栏是选中事实的依据（来源、同题其他回答）。
// 待你确认清零后提交“确认并开始判定”进 报告 › 判定例外（程序自动初判）；缺证不挡提交，报告写缺证说明。
// 专家判断台搬到 报告 › 判定例外，方案取舍搬到 方案与制度 › 目标方案。只复用已有接口，不加迁移。
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { ProjectLoading } from "../components/common.jsx";
import D3Facts from "../components/D3Facts.jsx";
import { EmptyState, RelLink } from "../components/kit.jsx";
import { head, useProject } from "./ProjectPages.jsx";

const base = (code) => `/project/${encodeURIComponent(code)}`;
const SOURCE = { evidence: "现场证据", document: "资料", oral: "访谈口述", self: "客户自评", extract: "资料抽取（待核对）" };
const CHANNEL = { prefill: "资料预填", self: "自评", onsite: "现场", discussion: "座谈", self_assess: "自评" };
const STATUS = { auto: ["自动确认", "c-g"], confirmed: ["已确认", "c-g"], pending: ["待你确认", "c-a"], evidence: ["缺证", "c-r"], prefill: ["资料预填待核对", "c-n"] };
const NO_DOMAIN = "未分域";

// 置信分级：现场证据、资料为高，访谈口述为中，其余为低
export const level = (f) => (f.credibility >= 3 ? "高" : f.credibility === 2 ? "中" : "低");
const needsYou = (f) => f.fact_status === "pending" || f.fact_status === "evidence" || f.conflict;
const domainOf = (f) => f.domain || NO_DOMAIN;

export function FactsPage({ code }) {
  const { p, error, load } = useProject(code);
  const [facts, setFacts] = useState(null);
  const [err, setErr] = useState("");
  const [dom, setDom] = useState("");        // "" = 全部域
  const [all, setAll] = useState(false);     // false = 只看要你看的
  const [sel, setSel] = useState(null);
  const loadFacts = useCallback(() => {
    api.surveyFacts(code).then((r) => { setFacts(r); setErr(""); }).catch((e) => { setFacts([]); setErr(e.message); });
  }, [code]);
  useEffect(() => { loadFacts(); }, [loadFacts]);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const b = base(p.code);
  const list = (facts || []).filter((f) => f.kind === "closed" && f.fact_status !== "superseded");
  const domains = [...new Set(list.map(domainOf))];
  const pending = list.filter((f) => f.fact_status === "pending").length;
  const missing = list.filter((f) => f.fact_status === "evidence").length;
  const conflict = list.filter((f) => f.conflict).length;
  const count = (lv) => list.filter((f) => level(f) === lv && f.fact_status !== "pending").length;
  const rows = list.filter((f) => (!dom || domainOf(f) === dom) && (all || needsYou(f)));
  const cur = list.find((f) => f.id === sel) || rows[0];
  const same = cur ? list.filter((f) => f.qid === cur.qid && f.id !== cur.id) : [];
  return (
    <>
      {head(p, "事实清单")}
      <div className="pnl pad sb mb8" aria-label="事实状态">
        <span className="sub">高置信 {count("高")} · 中置信 {count("中")} · 低置信 {count("低")}（程序与 Agent 已审）</span>
        <span className="row">
          <span className={`chip ${pending ? "c-a" : "c-g"}`}>待你确认 {pending}</span>
          <span className={`chip ${conflict ? "c-a" : "c-n"}`}>冲突 {conflict}</span>
          <span className={`chip ${missing ? "c-r" : "c-n"}`}>缺证 {missing}</span>
        </span>
      </div>
      <div className="pnl pad sub mb8" role="note">差距判定的唯一输入：问卷、访谈、观察、资料 → 事实。你只确认低置信和冲突的；事实错了只在这里改，报告自动重算受影响段落。</div>
      {err && <div className="err" role="alert">{err}</div>}
      {facts && !list.length ? (
        <EmptyState title="还没有事实">问卷、访谈、观察和资料回收后，程序自动转成事实列在这里。<Link to={`${b}/n2-back`}>去 现场访谈 › 回收</Link></EmptyState>
      ) : (
        <div className="kb3">
          <nav className="pnl pad" aria-label="大纲">
            <div className="cap">大纲 · {domains.length} 域</div>
            <ul className="lst">
              <li><button type="button" className={`btn sm${dom ? "" : " on"}`} aria-pressed={!dom} onClick={() => setDom("")}>全部</button></li>
              {domains.map((d) => {
                const open = list.some((f) => domainOf(f) === d && needsYou(f));
                return (
                  <li key={d} className="sb">
                    <button type="button" className={`btn sm${dom === d ? " on" : ""}`} aria-pressed={dom === d} onClick={() => setDom(d)}>{d}</button>
                    <span className={`chip ${open ? "c-a" : "c-g"}`}>{open ? "待看" : "已定"}</span>
                  </li>
                );
              })}
            </ul>
          </nav>
          <div>
            <D3Facts code={p.code} onChanged={loadFacts} />
            <section className="pnl pad mt8" aria-label="事实表">
              <div className="sb">
                <span className="cap">{dom || "全部域"} · {all ? "全部" : "要你看的"} <span className="mono">{rows.length}</span></span>
                <button type="button" className="btn sm" onClick={() => setAll(!all)}>{all ? "只看要你看的" : "看全部"}</button>
              </div>
              {!rows.length ? <div className="sub">这里没有要你看的事实</div> : (
                <div className="tbl-wrap">
                  <table className="tbl">
                    <thead><tr><th>事实</th><th>域</th><th>置信</th><th>状态</th></tr></thead>
                    <tbody>
                      {rows.map((f) => {
                        const [st, tone] = STATUS[f.fact_status] || [f.fact_status, "c-n"];
                        return (
                          <tr key={f.id} aria-selected={cur?.id === f.id}>
                            <td><button type="button" className="rowbtn" onClick={() => setSel(f.id)}>{f.respondent_role}：{f.label || f.text}</button></td>
                            <td className="sub">{domainOf(f)}</td>
                            <td>{level(f)}</td>
                            <td><span className={`chip ${tone}`}>{st}</span>{f.conflict && <span className="chip c-a">冲突</span>}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </div>
          <aside className="pnl pad" aria-label="依据">
            <div className="cap">依据</div>
            {!cur ? <div className="sub">点左侧事实看依据</div> : (
              <>
                <div>{cur.respondent_role}：{cur.label || cur.text}</div>
                <div className="sub">来源：{SOURCE[cur.source] || "未注明"} · 渠道：{CHANNEL[cur.channel] || "未注明"} · 置信 {level(cur)}</div>
                {cur.confirmed_role && <div className="sub">确认人：{cur.confirmed_role}</div>}
                {same.length > 0 && (
                  <>
                    <div className="cap mt8">同题其他回答</div>
                    <ul className="lst">
                      {same.map((f) => (
                        <li key={f.id} className="sub">{f.respondent_role}：{f.label || f.text}（{SOURCE[f.source] || "未注明"}）</li>
                      ))}
                    </ul>
                  </>
                )}
              </>
            )}
            <div className="sub mt8">在等回收的低置信事实可先“向客户要补证”标缺证，报告中写缺证说明，补证回来自动重算。</div>
          </aside>
        </div>
      )}
      <div className="pnl pad sb mt8" aria-label="提交">
        <span className="sub">
          {pending ? `还有 ${pending} 条待你确认` : "待你确认已清零，程序对全部评估项自动初判"}
          {missing ? ` · 缺证 ${missing} 条，报告写缺证说明` : ""}
        </span>
        {pending || !facts ? <button type="button" className="btnp" disabled>确认并开始判定</button>
          : <Link className="btnp" to={`${b}/n3-report?tab=judge`}>确认并开始判定</Link>}
      </div>
      <div className="row mt8">
        <RelLink to={`${b}/n3-report?tab=judge`}>中期汇报 › 报告 › 判定例外</RelLink>
        <RelLink to={`${b}/n2-back?tab=docs`}>现场访谈 › 回收（缺证来源）</RelLink>
        <RelLink to={`${b}/n2-back?tab=follow`}>现场访谈 › 回收 › 访谈后待确认</RelLink>
      </div>
    </>
  );
}
