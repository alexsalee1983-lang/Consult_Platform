// 六期 A171 项目栏“项目管理”两页（设计基线 design/screens/54-全平台规划设计演示-v4.html，负责人 12-08 定）：
// 交付管理 = 一页四页签（交付件 / 计划 / 变更 / 异常处理），页签在面包屑下，路径末段定页签（docs / plan / change / exc）；
// 交付设置 = 团队与转交（主数据唯一维护处）/ 定制（只显示与默认不同的项）/ 对外格式，?tab= 定页签。
// 各页签复用已有面板：交付件 = 交付件总表 + 资料台账（issue 1229），计划与变更 = 项目管理横线（PmLine 分两半），异常处理 = 暂停 / 中止 / 提前结项（验收保留期在 结项汇报 › 收尾，A127）。
import { useCallback, useEffect, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router";
import { api } from "../api.js";
import { can } from "../allowed.js";
import { Loading, LoadFail, ProjectLoading } from "../components/common.jsx";
import ClientMeetings from "../components/ClientMeetings.jsx";
import ClientRequests from "../components/ClientRequests.jsx";
import Closeout from "../components/Closeout.jsx";
import ConclusionDispute from "../components/ConclusionDispute.jsx";
import Members from "../components/Members.jsx";
import RelLink from "../components/RelLink.jsx";
import FieldMatrix from "../components/FieldMatrix.jsx";
import Handover from "../components/Handover.jsx";
import KeyPersons from "../components/KeyPersons.jsx";
import TeamTimeline from "../components/TeamTimeline.jsx";
import { ClientTemplate } from "../components/CompanyTemplates.jsx";
import { PackSamples } from "../components/TemplatePacks.jsx";
import PmLine from "../components/PmLine.jsx";
import ChangeRegister from "../components/ChangeRegister.jsx";
import ScopeAsks from "../components/ScopeAsks.jsx";
import TemplateUpdates from "../components/TemplateUpdates.jsx";
import DepthChange from "../components/DepthChange.jsx";
import { MaterialLedger } from "../components/DocsBoard.jsx";
import { AdjustPlan, ClientSide, SignActions } from "../components/PlanMandays.jsx";
import { agentDown, currentExc, custDiff, custPending, DOC_TABS, docTab, liveDelivs, MANAGE_TABS, manageTab, PLAN_TABS, planTab, SETTING_TABS, settingTab } from "../delivery.js";
import { head, OutputPage, useProject } from "./ProjectPages.jsx";
import { pageTitle } from "../cockpit/navTree.js";
import { DonutCard } from "../components/V10Tail.jsx";   // issue 2035
import { LIGHT_NAME, Legend, Radar, Ring } from "../components/charts.jsx";
import { delivParts } from "../cockpit/home.js";

const base = (code) => `/project/${encodeURIComponent(code)}`;

export function Crumb({ code, name }) {
  return <div className="sub" aria-label="面包屑">{code} › {name}</div>;
}

export function Tabs({ label, items, on, to }) {
  return (
    <nav className="u-tabs" aria-label={label}>
      {items.map(([k, n]) => <Link key={k} to={to(k)} className={k === on ? "on" : undefined} aria-current={k === on ? "page" : undefined}>{n}</Link>)}
    </nav>
  );
}


// issue 1229（54-v4 P.exc）：当前异常在上，自动触发两类（迟签、Agent 不可用）不用发起；五种情况的规则收进说明
function CurrentExc({ code }) {
  const [pm, setPm] = useState(null);
  const [health, setHealth] = useState(null);
  const [hl, setHl] = useState(null);
  const [failed, setFailed] = useState(false);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    setFailed(false);
    api.pm(code).then((d) => live && setPm(d), () => live && setFailed(true));
    Promise.resolve().then(() => api.health()).then((d) => live && setHealth(d), () => live && setHealth({ checks: {} }));
    // 可忽略：五维雷达取不到只少一张图，当前异常表照常
    Promise.resolve().then(() => api.projectHealth(code)).then((d) => live && setHl(d), () => {});
    return () => { live = false; };
  }, [code, tick]);
  if (failed) return <LoadFail what="本项目当前异常" onRetry={() => setTick((x) => x + 1)} />;
  if (!pm || !health) return <Loading />;
  const rows = currentExc(pm.chase, health);
  const sign = rows.filter((x) => x.kind === "late" || x.kind === "refused");
  const down = agentDown(health);
  const over = (pm.chase?.items || []).filter((x) => x.overdue && !["签字", "确认", "拒签"].includes(x.kind));
  const maxLate = Math.max(0, ...over.map((x) => x.late_days || 0));
  const chip = (on, t, off) => <span className={`u-chip ${on ? "c-r" : "c-g"}`}>{on ? t : off}</span>;
  return (
    <div className="ck2">
      {/* issue 2033（60-v10 交付管理 › 异常处理）：左五维雷达、右当前异常表（异常 | 触发 | 去向 | 状态） */}
      <section className="pnl pad" aria-label="五维健康">
        {hl?.lights ? <Radar items={hl.lights} label={`五维健康：${hl.lights.map((x) => `${x.axis}${LIGHT_NAME[x.light]}`).join("、")}`} /> : <div className="sub">五维健康正在计算…</div>}
        {hl?.lights && <div className="chartnote"><b>结论：</b>{hl.lights.filter((x) => x.light !== "ok").map((x) => `${x.axis}${LIGHT_NAME[x.light]}`).join("、") || "五维都正常"}</div>}
      </section>
      <section className="pnl pad" aria-label="本项目当前异常">
        <div className="row g8"><h3 className="h2">当前异常</h3>{rows.length + (over.length ? 1 : 0) > 0 && <span className="u-chip c-r">{rows.length + (over.length ? 1 : 0)}</span>}
          <span className="sub">拒签、迟签、Agent 不可用自动触发</span></div>
        <div className="tbl-wrap">
          <table className="tbl" aria-label="当前异常表">
            <thead><tr><th>异常</th><th>触发</th><th>去向</th><th>状态</th></tr></thead>
            <tbody>
              <tr><td>回收逾期</td><td className="sub">{over.length ? over.map((x) => `${x.what}（${x.late_days || 0} 天）`).join("、") : "—"}</td>
                <td>{over.length ? <Link to={`/my-tasks?project=${encodeURIComponent(code)}`}>我的任务 · 五灯“客户”</Link> : "—"}</td>
                <td>{chip(over.length, `最长逾期 ${maxLate} 天`, "无")}</td></tr>
              <tr><td>拒签 / 迟签</td><td className="sub">{sign.length ? sign.map((x) => x.title).join("、") : "—"}</td>
                <td className="sub">{sign.length ? "按原因分流到批注、变更或改期" : "—"}</td><td>{chip(sign.length, `${sign.length} 份`, "无")}</td></tr>
              <tr><td>Agent 不可用</td><td className="sub">{down ? "网关健康检查失败" : "—"}</td><td className="sub">{down ? "工作台照常，Agent 项标“未检查”" : "只记录"}</td>
                <td>{chip(down, "不可用", "正常")}</td></tr>
            </tbody>
          </table>
        </div>
        {!rows.length && !over.length && <div className="sub mt6">当前无异常</div>}
        {sign.length > 0 && (
          <ul className="lst mt6">{sign.map((x, i) => (
            <li key={i}><b>{x.title}</b> <span className="u-chip c-n">自动触发</span><div className="sub">{x.detail}</div>
              {x.level && <div className="sub">{x.level}</div>}
              {x.code && <SignActions code={code} dcode={x.code} onDone={() => setTick((n) => n + 1)} />}
            </li>))}
          </ul>
        )}
      </section>
      <section className="pnl pad" aria-label="自动触发">
        <div className="row"><b>自动触发</b><span className="sub">不用发起；出现时自动进“我的任务 · 例外与处置”和驾驶舱五灯</span></div>
        <div className="tbl-wrap">
          <table className="tbl">
          <thead><tr><th>情况</th><th>触发</th><th>本项目</th></tr></thead>
          <tbody>
            <tr><td>关口拒签 / 迟签</td><td>客户在确认卡选“不同意”或超过约定日期</td><td>{sign.length ? <span className="u-chip c-r">拒签 / 迟签 {sign.length}</span> : <span className="u-chip c-n">无</span>}</td></tr>
            <tr><td>Agent 不可用</td><td>网关健康检查失败；工作台、确认卡、导出照常，Agent 项标“未检查”</td><td>{down ? <span className="u-chip c-r">不可用</span> : <span className="u-chip c-n">正常</span>}</td></tr>
          </tbody>
        </table></div>
      </section>
    </div>
  );
}

// issue 2033（60-v10 交付管理 › 交付件 英雄区）：交付件状态环 + 图例 + 一句结论
function DocsHero({ p }) {
  const ds = liveDelivs(p);
  const parts = delivParts(ds);
  const signed = ds.filter((d) => d.status === "signed").length;
  return (
    <section className="pnl pad row g12" aria-label="交付件状态">
      <Ring parts={parts} center={ds.length} label={`交付件状态：共 ${ds.length} 份`} />
      <div className="mw0"><Legend parts={parts} />
        <div className="chartnote"><b>结论：</b>共 {ds.length} 份交付件，已签署 {signed} 份{ds.length - signed ? `，还有 ${ds.length - signed} 份未签` : ""}。</div></div>
    </section>
  );
}

// issue 2033：页头操作。issue 2478：导出总表 / 会议表接线 1 导出接口（xlsx，导出即自动登记：哈希、件型、操作人）
function ExportBtn({ label, run }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const go = async () => {
    setBusy(true); setMsg("");
    try { const r = await run(); setMsg(`已导出 ${r?.name || label}，已自动登记`); }
    catch (e) { setMsg(`导出失败：${e?.message || "请稍后重试"}`); }
    finally { setBusy(false); }
  };
  return (
    <div className="row g6"><span className="f1" />{msg && <span className="sub" role="status">{msg}</span>}
      <button type="button" className="u-btn sm" disabled={busy} onClick={go}>{busy ? "导出中…" : label}</button></div>
  );
}
// issue 2475（总成附录 C、2.11）：“登记变更”只给项目经理（项目 allowed_actions 含 manage），无权限不渲染
function HeadActs({ code, tab, onAdd, pm }) {
  if (tab === "docs") return <ExportBtn label="导出总表" run={() => api.docsTableExport(code)} />;
  if (tab === "plan") return <ExportBtn label="导出会议表" run={() => api.meetingsTableExport(code)} />;
  if (tab === "change") return pm && <div className="row g6"><span className="f1" /><button type="button" className="u-btn sm pri" onClick={onAdd}>登记变更</button></div>;
  return null;
}

const EXC_RULES = [
  ["暂停 / 中止", "客户书面通知暂停或中止；项目经理发起，交付总监批。批准后时间轴停表、关口与客户提醒暂停、待客户确认卡挂起；中止转“收尾 › 提前结项”"],
  ["关口拒签 / 迟签", "拒签须写原因，按原因分流到批注、变更或改期；迟签 +3 天提醒，+7 天亮黄灯可升级，+14 天交付总监介入"],
  ["结论有异议", "顾问与客户对接人讨论 → 专家复核 → 交付总监与客户部门负责人开会；仍不一致时报告并列双方说法，不为让客户满意改专业判断"],
  ["客户换人", "通讯录标旧人“已离开”并列出影响；已确认内容不推翻，关口签字人变更须客户函"],
  ["Agent 不可用", "工作台、表格、确认卡、导出都可用，Agent 项标“未检查”；恢复后排队任务自动补跑，结果以建议给出；超过 1 天提示调整计划"],
];

// #1175 D15（54-v4 异常处理页顶）：三个发起按钮并排。暂停 / 中止在结项清单底部（只有项目经理看得到），
// 客户换人在 交付设置 › 团队与转交 › 客户关键人（主数据唯一维护处），结论异议展开本页表单。
function ExcActions({ code, onDispute }) {
  const [msg, setMsg] = useState("");
  const pause = () => {
    const at = document.getElementById("exc-pause");
    if (at) { setMsg(""); at.scrollIntoView?.({ block: "center" }); } else setMsg("只有本项目项目经理能发起暂停 / 中止");
  };
  return (
    <div className="row g6" aria-label="异常发起">
      <button className="u-btn sm" onClick={pause}>发起暂停 / 中止</button>
      <RelLink to={`${base(code)}/settings?tab=team`}>登记客户换人</RelLink>
      <button className="u-btn sm" onClick={() => { setMsg(""); onDispute(); }}>记录结论异议</button>
      {msg && <span className="sub">{msg}</span>}
    </div>
  );
}

export function DeliveryManagePage({ code }) {
  const { pathname } = useLocation();
  const tab = manageTab(pathname);
  const [params] = useSearchParams();
  const dc = docTab(params.get("dc"));   // issue 1229：交付件 › 交付件总表 / 资料台账
  const pn = planTab(params.get("pn"));   // issue 1229：计划 › 主计划与周报 / 人日 / 客户侧安排
  const [planKey, setPlanKey] = useState(0);
  const { p, error, load } = useProject(code);
  const [dispute, setDispute] = useState(0);
  const [add, setAdd] = useState(0);   // issue 2033：页头“登记变更”打开登记册的登记框   // D15：页顶“记录结论异议”展开下面的表单
  return (
    <>
      <Crumb code={code} name="交付管理" />
      <Tabs label="交付管理页签" items={MANAGE_TABS} on={tab} to={(k) => `${base(code)}/${k}`} />
      {!p ? <ProjectLoading code={code} error={error} onRetry={load} /> : (
        <>
          {head(p, "交付管理")}{/* issue 2033：v10 四页签同一标题“交付管理”，页签说明在哪一页 */}
          <HeadActs code={code} tab={tab} pm={can(p, "manage")} onAdd={() => setAdd((n) => n + 1)} />
          {tab === "docs" && (
            <>
              <Tabs label="交付件页签" items={DOC_TABS} on={dc} to={(k) => `${base(code)}/docs?dc=${k}`} />
              {dc === "ledger" ? <MaterialLedger code={code} /> : <><DocsHero p={p} /><OutputPage code={code} bare /><div className="ck2"><TemplateUpdates code={code} /><PackSamples p={p} /></div></>}
            </>
          )}
          {tab === "plan" && (
            <>
              <AdjustPlan code={code} edit={can(p, "manage")} onSaved={() => setPlanKey((n) => n + 1)} />
              <Tabs label="计划页签" items={PLAN_TABS} on={pn} to={(k) => `${base(code)}/plan?pn=${k}`} />
              {pn === "gantt" && <><PmLine key={planKey} code={code} part="plan" /><ClientMeetings key={`m${planKey}`} code={code} /></>}
              {pn === "cust" && <ClientSide code={code} edit={can(p, "manage")} />}
            </>
          )}
          {tab === "change" && <><DepthChange code={code} onChange={load} /><ChangeRegister code={code} addSignal={add} /><ScopeAsks code={code} /><PmLine code={code} part="change" /></>}
          {tab === "exc" && (
            <>
              <div className="sub">不按计划走时在这里处置；每一步留痕。</div>
              <ExcActions code={code} onDispute={() => setDispute((n) => n + 1)} />
              <ClientRequests code={code} onChange={load} />
              <CurrentExc code={code} />
              <Closeout p={p} onChange={load} />
              <ConclusionDispute p={p} openSignal={dispute} />
              <details><summary>说明 · 五种情况的处理规则</summary>
                <div className="tbl-wrap">
                  <table className="tbl"><tbody>{EXC_RULES.map(([a, b]) => <tr key={a}><td>{a}</td><td>{b}</td></tr>)}</tbody></table></div>
              </details>
            </>
          )}
        </>
      )}
    </>
  );
}

// 定制：只列与产品默认不同、仍在生效的项；待确认的去变更页办。issue 1229（54-v4 P.settings）：加默认值列、恢复默认（撤回，留痕）、数据档位行、继承自
const TIER_NAME = { strict: "严格保护", standard: "标准保护" };
function CustomDiff({ p }) {
  const code = p.code;
  const [items, setItems] = useState(null);
  const [th, setTh] = useState([]);   // AC-p59-onsite-ov-05：项目级阈值（取证覆盖率），与默认不同才进上表
  const [failed, setFailed] = useState(false);
  const [msg, setMsg] = useState("");
  // 六期 A157：取数失败显示“没取到 · 重试”，不当成“全部沿用默认”
  const load = useCallback(() => { setFailed(false); api.customizations(code).then((r) => { setItems(r.items || []); setTh(r.thresholds || []); }, () => setFailed(true)); }, [code]);
  useEffect(load, [load]);
  if (failed) return <LoadFail what="定制项" onRetry={load} />;
  if (!items) return <Loading />;
  const rows = custDiff(items), pending = custPending(items), edit = can(p, "manage");
  const thDiff = th.filter((t) => t.value !== t.default);
  const setCov = (pct) => api.research.setCoverage(code, pct / 100).then(() => { setMsg(`已把取证覆盖率阈值改为 ${pct}%（留痕）`); load(); }, (e) => setMsg(e?.message || "没改成"));
  const restore = (x) => api.withdrawCustomization(code, x.id).then(() => { setMsg(`已恢复默认：${x.kind_name}（留痕）`); load(); }, (e) => setMsg(e?.message || "恢复默认失败"));
  // issue 1530：合同要求交周报的，在这里开“调研周报”交付件（默认关）；开了就出现在上表，恢复默认即关
  const weeklyOn = items.some((x) => x.action === "open" && x.status === "active");
  const openWeekly = () => api.openResearchWeekly(code).then(() => { setMsg("已开调研周报（留痕），交付件总表里可见"); load(); }, (e) => setMsg(e?.message || "没有开成"));
  const nDiff = rows.length + thDiff.length;
  return (
    <>
      <DonutCard cap="只显示与公司默认不同的项" center={nDiff} label={`与默认不同 ${nDiff} 项`}
        parts={[{ label: "与默认不同", value: nDiff, color: "var(--amber)" }, { label: "待确认", value: pending, color: "var(--s3)" }]}>
        <div className="sub mt6">其余沿用 规则与阈值 › 交付规则；数据保护等级只在此处显示，改动经变更登记册。</div>
      </DonutCard>
      <section className="pnl pad" aria-label="与默认不同的项">
        <div className="sb"><span className="row"><b>与默认不同的项</b><span className="u-chip c-n">{rows.length + thDiff.length}</span></span>
          <span className="sub">其余与产品默认一致，不列出</span>
          {edit && <><span className="f1" /><RelLink to={`${base(code)}/change`}>新增定制</RelLink></>}</div>
        {rows.length + thDiff.length ? (
          <div className="tbl-wrap">
            <table className="tbl">
            <thead><tr><th>项</th><th>公司默认</th><th>本项目</th><th>理由</th><th>改动人</th></tr></thead>{/* issue 2035：列按 60-v10 settings-custom */}
            <tbody>{rows.map((x) => (
              <tr key={x.id}>
                <td>{x.kind_name}{x.section_title ? ` · ${x.section_title}` : ""}</td>
                <td className="sub">产品默认{x.layer ? `（本条按“${x.layer}”生效）` : ""}</td>
                <td><b>{x.text}</b>{x.one_time ? <span className="sub">（一次性）</span> : null}</td>
                <td>{x.reason || "—"}</td>
                <td>{x.decided_by || "—"}{edit && x.status === "active" ? <> <button className="u-btn sm" onClick={() => restore(x)}>恢复默认</button></> : null}</td>
              </tr>))}
            {thDiff.map((t) => (
              <tr key={t.key}>
                <td>{t.name}</td>
                <td className="sub">默认 {Math.round(t.default * 100)}%</td>
                <td><b>{Math.round(t.value * 100)}%</b></td>
                <td>—</td>
                <td>{t.set_by || "—"}{edit ? <> <button className="u-btn sm" onClick={() => setCov(Math.round(t.default * 100))}>恢复默认</button></> : null}</td>
              </tr>))}
            </tbody>
          </table></div>
        ) : <div className="sub">本项目全部沿用产品默认。</div>}
        {edit && <div className="row mt6"><span className="f1" /><button type="button" className="u-btn sm"
          onClick={() => setMsg("新增定制：在对应工序页或下面的阈值处改，改动自动进这张表（留痕）；范围、交付件清单走变更登记册")}>新增定制</button></div>}
        {msg && <div className="sub" role="status">{msg}</div>}
      </section>
      {edit && th.some((t) => t.key === "coverage_min") && <CoverageSet t={th.find((t) => t.key === "coverage_min")} onSave={setCov} />}
      {edit && !weeklyOn && (
        <div className="pnl pad row g8 wrap" aria-label="调研周报">
          <b>调研周报</b><span className="sub">默认关；合同要求交周报的在这里开，开启后进交付件总表，本周进展由每日进度摘要汇总</span>
          <span className="f1" /><button type="button" className="u-btn sm" onClick={openWeekly}>开调研周报</button>
        </div>)}
      {pending > 0 && <div className="sub">另有 {pending} 项待确认，<RelLink to={`${base(code)}/change`}>去 交付管理 › 变更 确认</RelLink></div>}
      <div className="pnl pad sub">范围、交付件清单不在这里改：<RelLink to={`${base(code)}/change`}>记为变更</RelLink></div>
      <details aria-label="继承自"><summary>继承自（只读）</summary>
        <div className="tbl-wrap">
          <table className="tbl">
          <thead><tr><th>层级</th><th>内容</th></tr></thead>
          <tbody>
            <tr><td>公司模板</td><td>Word 报告母版（规则与阈值 › 公司模板）</td></tr>
            <tr><td>产品级流程模板</td><td>{p.service || "本项目产品"}（规则与阈值 › 产品与模块配置）</td></tr>
          </tbody>
        </table></div>
        <div className="sub">公司级和产品级在管理端改，变更走专家认可。</div>
      </details>
    </>
  );
}

// AC-p59-onsite-ov-05：项目经理在 50%～100% 调取证覆盖率阈值（现场调研回收关口第六条），审计记原值、新值
function CoverageSet({ t, onSave }) {
  const [v, setV] = useState(String(Math.round(t.value * 100)));
  const n = Number(v), ok = Number.isInteger(n) && n >= 50 && n <= 100;
  return (
    <div className="pnl pad row g8 wrap" aria-label="取证覆盖率阈值">
      <b>取证覆盖率阈值</b><span className="sub">现场调研回收关口第六条：已证实检查点占比达到它才算满足；默认 {Math.round(t.default * 100)}%，可在 50%～100% 调</span>
      <span className="f1" />
      <input className="in" type="number" min="50" max="100" step="1" aria-label="取证覆盖率阈值（%）" value={v} onChange={(e) => setV(e.target.value)} />
      <button type="button" className="u-btn sm" disabled={!ok || n === Math.round(t.value * 100)} onClick={() => onSave(n)}>保存</button>
    </div>
  );
}

// issue 1373（54-v4 CUST12）：数据档位条放定制页首；切换档位须客户书面同意，走变更登记
function TierBar({ p }) {
  const strict = p.tier === "strict";
  return (
    <section className="pnl pad row g8 wrap" aria-label="数据档位">
      <b>数据档位</b>
      <span className={`u-chip ${strict ? "c-v" : "c-n"}`}>{TIER_NAME[p.tier] || p.tier || "—"}</span>
      <span className="sub">{strict ? "资料不出客户现场，只收客户书面同意后的去标识摘要卡；交付件一律占位符" : "立项后只读"}</span>
      <span className="f1" />
      {can(p, "manage") && <RelLink to={`${base(p.code)}/change`}>申请切换（须客户书面同意，走变更）</RelLink>}
    </section>
  );
}

// issue 2480（总成附录 C 交付设置“改审阅级”）：各交付件当前审阅级；项目经理行内往上改（降级在规则与阈值），写版本 v+1，
// 带所读版本号保存，别人先改过（409）提示并重新取数，不覆盖
const TIER_ORDER = ["exempt", "glance", "review", "sign"];
const TIER_LV = { sign: "签", review: "审", glance: "看", exempt: "免" };
function TierRow({ code, d, edit, setMsg }) {
  const [v, setV] = useState(null);
  const [want, setWant] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => Promise.resolve(api.reviewTier(code, d.code)).then((r) => { setV(r); setWant(r?.level || ""); }, () => setV(false)), [code, d.code]);
  useEffect(() => { load(); }, [load]);
  const save = () => {
    setBusy(true);
    api.raiseReviewTier(code, d.code, want, v.rev ?? 0).then((r) => { setV(r); setWant(r.level); setMsg(`已改 ${d.code} ${d.title} 为${TIER_LV[r.level]}级（v${r.rev}，留痕）`); },
      (e) => { setMsg(e?.status === 409 ? `${e.message}，已重新取数` : e?.message || "没改成"); if (e?.status === 409) load(); }).finally(() => setBusy(false));
  };
  const from = v ? TIER_ORDER.indexOf(v.level) : -1;
  return (
    <tr>
      <td>{d.code} · {d.title}</td>
      <td className="sub">{v ? `${TIER_LV[v.base] || "—"}（${v.source === "rule" ? "交付规则" : "产品配置"}）` : "—"}</td>
      <td>{v === null ? "…" : v === false ? "没取到" : edit ? (
        <select className="sm" aria-label={`${d.code} 审阅级`} value={want} disabled={busy} onChange={(e) => setWant(e.target.value)}>
          {TIER_ORDER.slice(Math.max(from, 0)).map((k) => <option key={k} value={k}>{TIER_LV[k]}</option>)}
        </select>) : <b>{v.level_name || TIER_LV[v.level]}</b>}</td>
      <td className="sub">{v ? `v${v.rev ?? 0}${v.by ? ` · ${v.by}` : ""}` : ""}</td>
      {edit && <td>{v ? <button type="button" className="u-btn sm" disabled={busy || want === v.level} onClick={save}>保存</button> : null}</td>}
    </tr>
  );
}
function TierEdit({ p }) {
  const [msg, setMsg] = useState("");
  const edit = can(p, "manage"), ds = liveDelivs(p);
  if (!ds.length) return null;
  return (
    <section className="pnl pad" aria-label="审阅分级">
      <div className="sb"><b>审阅分级</b><span className="sub">签 / 审 / 看 / 免；项目只能往上调，往下调在 规则与阈值 › 交付规则</span></div>
      <div className="tbl-wrap">
        <table className="tbl">
        <thead><tr><th>交付件</th><th>默认</th><th>本项目</th><th>版本</th>{edit && <th>操作</th>}</tr></thead>
        <tbody>{ds.map((d) => <TierRow key={d.code} code={p.code} d={d} edit={edit} setMsg={setMsg} />)}</tbody>
      </table></div>
      {msg && <div className="sub" role="status">{msg}</div>}
    </section>
  );
}

// 对外格式：本项目导出时用的版式（现有平台能力，只读）；六期 #1149 D17 并入密级标注与术语口径（后端 client-template 一并给）
// issue 1373（54-v4 P.settings fmt）：交付语言下拉、联合署名、术语映射新增、封面预览；字段由后端 client-template 的 format 给（issue 1372）
const LANGS = [["zh", "中文"], ["zh-en", "中英对照"], ["en", "英文"]];
const LANG_NAME = Object.fromEntries(LANGS);
const FMT_DEFAULT = { language: "zh", co_sign: false, co_sign_name: "", term_map: [], cover_title: "" };
function OutFormat({ p }) {
  const strict = p.tier === "strict";
  const [ct, setCt] = useState(null);
  const [msg, setMsg] = useState("");
  const [term, setTerm] = useState({ ours: "", theirs: "" });
  const [failed, setFailed] = useState(false);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    setFailed(false);
    Promise.resolve().then(() => api.clientTemplate(p.code)).then((r) => live && setCt(r), () => live && setFailed(true));
    return () => { live = false; };
  }, [p.code, tick]);
  const t = ct?.terms;
  // #1092 走查 #14：取数失败或还在取时不显示兜底文案，免得看着像已确认的事实
  const pending = !ct && (failed ? "没取到" : <Loading inline />);
  const rows = [
    ["报告模板", "公司 Word 报告模板（知识管理员在“规则与阈值 › 公司模板”维护）", "公司级"],
    ["密级标注", pending || (ct.level ? `每页页眉“${ct.level}”（程序锁定，模板不能改写）` : "按数据档位自动标注"), "随数据档位 · 只读"],
    ["术语与口径", pending || (!t ? "从启动包、调研事实清单自动建" : (t.term || t.number)
      ? `术语 ${t.term} 条、关键数字 ${t.number} 条${t.sample.length ? `（${t.sample.join("、")}${t.term > t.sample.length ? " 等" : ""}）` : ""}；起草统一用语，签署前比对`
      : "还没有：启动包、调研事实清单定稿后自动建"), "本项目 · 自动"],
    ["交付件文字", strict ? "严格保护：一律用占位符，不出现客户真名" : "标准保护：按项目资料起草", "随数据档位"],
    ["草稿标记", "未签署的交付件导出带“草稿”页眉，导出自动留痕", "公司级 · 只读"],
    ["阶段包", "交付管理 › 交付件 里按阶段一键导出", "公司级 · 只读"],
  ];
  const f = { ...FMT_DEFAULT, ...ct?.format };
  const edit = can(p, "manage") && !!ct;
  const save = (patch, ok) => api.saveClientFormat(p.code, patch).then((r) => { setCt({ ...ct, format: { ...f, ...r } }); setMsg(ok); return true; },
    (e) => { setMsg(e?.message || "没有保存"); return false; });
  const addTerm = () => save({ term_map: [...f.term_map, { ours: term.ours.trim(), theirs: term.theirs.trim() }] }, "已新增一条映射（留痕）")
    .then((ok) => ok && setTerm({ ours: "", theirs: "" }));
  const client = strict ? "【客户】" : p.code;
  const own = [
    ["交付语言", edit
      ? <select className="in" aria-label="交付语言" value={f.language} onChange={(e) => save({ language: e.target.value }, "已改交付语言（留痕）")}>
        {LANGS.map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select>
      : LANG_NAME[f.language] || f.language, "客户级"],
    ["联合署名", <span key="co" className="row g6 wrap">
      <label className="sub"><input type="checkbox" aria-label="封面加客户联合署名" disabled={!edit} checked={!!f.co_sign}
        onChange={(e) => save({ co_sign: e.target.checked }, e.target.checked ? "封面加客户联合署名" : "已取消联合署名")} /> 封面加客户联合署名</label>
      {edit && f.co_sign ? <input className="in" aria-label="联合署名单位" defaultValue={f.co_sign_name} placeholder={strict ? "【客户牵头部门】" : "客户牵头部门"}
        onBlur={(e) => e.target.value !== f.co_sign_name && save({ co_sign_name: e.target.value }, "已保存联合署名单位")} />
        : f.co_sign && f.co_sign_name ? <b>{f.co_sign_name}</b> : null}</span>, "客户级"],
    ["术语映射", <span key="tm">
      {f.term_map.length ? f.term_map.map((m) => <span key={m.ours} className="u-chip c-n ml6">我方“{m.ours}”＝客户“{m.theirs}”</span>) : <span className="sub">还没有客户叫法映射</span>}
      {edit && <span className="row g6 mt6">
        <input className="in" aria-label="我方用语" value={term.ours} placeholder="我方用语" onChange={(e) => setTerm({ ...term, ours: e.target.value })} />
        <input className="in" aria-label="客户叫法" value={term.theirs} placeholder="客户叫法" onChange={(e) => setTerm({ ...term, theirs: e.target.value })} />
        <button type="button" className="u-btn sm" disabled={!term.ours.trim() || !term.theirs.trim()} onClick={addTerm}>＋ 新增</button></span>}
    </span>, "客户级 + 公司级"],
  ];
  return (
    <section className="pnl pad" aria-label="对外格式">
      {failed && <LoadFail what="密级标注与术语口径" onRetry={() => setTick((x) => x + 1)} />}
      <div className="grid-main">
        <div className="tbl-wrap">
          <table className="tbl">
          <thead><tr><th>项</th><th>本项目</th><th>层级</th></tr></thead>
          <tbody>{[...rows.slice(0, 3), ...own, ...rows.slice(3)].map(([a, b, c]) => <tr key={a}><td>{a}</td><td>{b}</td><td>{c}</td></tr>)}</tbody>
        </table></div>
        <div className="paper cover" aria-label="封面预览">
          <div className="sub">预览 · 封面</div>
          <b>{f.cover_title || `${client} ${p.service || ""}报告`}</b>
          {f.co_sign && <div>{f.co_sign_name || (strict ? "【客户牵头部门】" : "客户牵头部门")} · 联合署名</div>}
          <div className="sub">{ct ? ct.level || "密级随数据档位自动标注" : "—"}</div>
          <div className="sub">{LANG_NAME[f.language] || f.language} · 版本页：版本 · 日期 · 编写 · 审核 · 密级（自动填）</div>
        </div>
      </div>
      {msg && <div className="sub" role="status">{msg}</div>}
      <section className="mt8" aria-label="密级与术语">{/* issue 2035（60-v10 settings-format） */}
        <h3 className="h3">密级与术语</h3>
        <ul className="lst">{[
          ["密级", pending || ct.level || "按数据档位自动标注"],
          ["术语对照", pending || (t ? `${t.term} 条${t.sample.length ? `（如 ${t.sample.slice(0, 2).join("、")}）` : ""}` : "从启动包、调研事实清单自动建")],
          ["客户叫法", f.term_map.length ? `${f.term_map.length} 条` : "还没有"],
          ["项目口径", pending || (t ? `关键数字 ${t.number} 条，起草时注入` : "—")],
        ].map(([k, v]) => <li key={k} className="sb"><span className="sub">{k}</span><span>{v}</span></li>)}</ul>
      </section>
      <div className="sub">客户指定模板在下面上传；客户级设置属客户资料，随项目删除。</div>
    </section>
  );
}

export function DeliverySettingsPage({ code }) {
  const [params] = useSearchParams();
  const tab = settingTab(params.get("tab"));
  const { p, error, load } = useProject(code);
  const fresh = params.get("new") === "1";
  return (
    <>
      <Crumb code={code} name="交付设置" />
      <Tabs label="交付设置页签" items={SETTING_TABS} on={tab} to={(k) => `${base(code)}/settings?tab=${k}`} />
      {!p ? <ProjectLoading code={code} error={error} onRetry={load} /> : (
        <>
          {head(p, pageTitle("settings", p.depth, tab === "team" ? "team" : ""))}{/* issue 2035：团队与转交页用 60-v10 页名 */}
          <div className="sub">团队与转交（主数据唯一维护处）· 定制（只显示与默认不同的项）· 对外格式 · {can(p, "manage") ? "可改，改动留痕 v+1" : "你是只读"}</div>
          {fresh && (
            <div className="pnl pad" role="status" aria-label="立项后下一步">
              立项完成。下一步：在下面勾选项目成员并添加，然后<Link to={base(p.code)}>回驾驶舱</Link>开始启动包。
            </div>
          )}
          {tab === "team" && (
            <>
              <div className="sub">团队成员在这里增减与转交，这里是项目主数据唯一维护处；驾驶舱只读并链到这里。有未完成任务的人先转交再移除。</div>
              <TeamTimeline code={p.code} />
              <Members code={p.code} title="我方成员" />
              <Handover code={p.code} />
              <KeyPersons code={p.code} />
              <FieldMatrix code={p.code} />
            </>
          )}
          {tab === "custom" && <><TierBar p={p} /><TierEdit p={p} /><div className="sub"><RelLink to={`${base(p.code)}/plan`}>客户会议表已移至计划页</RelLink></div><CustomDiff p={p} /></>}
          {tab === "fmt" && <><OutFormat p={p} /><ClientTemplate code={p.code} /></>}
        </>
      )}
    </>
  );
}
