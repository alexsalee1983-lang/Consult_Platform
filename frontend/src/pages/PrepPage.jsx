// 六期 #1179（#924 前置①）：现场访谈 › 准备 = 访谈准备页（总成 5.3，示意 54 v4 `#n2-prep`），替换四期“输入”页。
// 一个对象“这次现场怎么问、怎么看”：问卷对齐 → 提纲 → 观察清单 → 日程；离线包是导出动作。
// 只复用已有接口，不加接口、不加迁移：
// 问卷对齐 = 调研包发布状态（survey/d2/pack）+ 客户自评包（survey/selfeval；严格档为摘要卡导入，D09 #1169 保持在准备层）
//            + 现场议程里需当场确认的题（survey/agenda：来源冲突、证据不足、开放题，按题去重合并到场次）；
// 提纲 / 日程 = 访谈计划（A106 InterviewPlan，survey/interview-plan*）各一面；
// 观察清单 = 各场提纲里“现场要看”的题按题去重（议程里现场核验类题，来源调研包）；
// 导出离线包 = 访谈计划与提纲 Word（日程 + 各场提纲，含“现场要看”），导出即外发登记。
// 原“输入”页的合同层在 立项 › 合同，资料层在 现场访谈 › 回收 › 资料（#1147），老页删除留给 #924。
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { LoadFail, Loading, ProjectLoading } from "../components/common.jsx";
import InterviewPlan from "../components/InterviewPlan.jsx";
import { EmptyState, PageHeader, RelLink, StatusChip } from "../components/kit.jsx";
import SelfEval from "../components/SelfEval.jsx";
import StrictCards from "../components/StrictCards.jsx";
import { useProject } from "./ProjectPages.jsx";
import { Tabs, useTab } from "./StepPages2.jsx";
import { delivTo } from "../cockpit/navTree.js";

const base = (code) => `/project/${encodeURIComponent(code)}`;
const KINDS = { conflict: ["部门矛盾", "warn"], insufficient: ["无证据", "danger"], open: ["开放题", "muted"] };

function useLoad(fn) {
  const [d, setD] = useState(null);
  const [bad, setBad] = useState(false);
  const load = useCallback(() => {
    setBad(false);
    Promise.resolve().then(fn).then(setD).catch(() => setBad(true));
  }, [fn]);
  useEffect(load, [load]);
  return { d, bad, load };
}

// 议程各场的“议程”段里需当场确认的题，按题去重，合并放进哪场
export function confirmFirst(agenda) {
  const by = new Map();
  for (const r of agenda?.roles || []) {
    for (const q of r.agenda || []) {
      if (!KINDS[q.reason]) continue;
      const x = by.get(q.qid) || { ...q, at: [] };
      if (!x.at.includes(r.role)) x.at.push(r.role);
      by.set(q.qid, x);
    }
  }
  return [...by.values()];
}

// 各场提纲里“现场要看”的题按题去重，记下哪几场看
export function obsList(outline) {
  const by = new Map();
  for (const c of outline?.cards || []) {
    for (const q of c.observe || []) {
      const x = by.get(q.qid) || { ...q, at: [] };
      if (!x.at.includes(c.role)) x.at.push(c.role);
      by.set(q.qid, x);
    }
  }
  return [...by.values()];
}

function SurveyAlign({ code, strict }) {
  const agenda = useLoad(useCallback(() => api.surveyAgenda(code), [code]));
  const packs = useLoad(useCallback(() => api.surveyPacks(code), [code]));
  const [d2, setD2] = useState(null);
  useEffect(() => { api.d2Pack(code).then(() => setD2({ ok: true })).catch((e) => setD2({ error: e.message })); }, [code]);
  const rows = confirmFirst(agenda.d);
  const manual = (agenda.d?.manual || []).length;
  return (
    <>
      {d2?.error && (
        <div className="note-amber" role="status">先发布调研包：{d2.error}。<Link to={delivTo(code, "D2")}>去调研包</Link></div>
      )}
      {strict ? (
        <>
          <div className="pnl pad sub" role="note">严格档不发客户自评包：客户在现场去标识后按摘要卡提交，先登记书面同意再导入。</div>
          <StrictCards code={code} />
        </>
      ) : packs.bad ? <LoadFail what="调研包与客户自评" onRetry={packs.load} />
        : packs.d ? <SelfEval code={code} packs={packs.d} /> : <Loading inline />}
      <section className="pnl pad mt8" aria-label="本场先确认">
        <div className="sb">
          <h2 className="h2">待确认（进“本场先确认”）{rows.length || ""}</h2>
          {manual > 0 && <StatusChip tone="warn">转人工 {manual} 项</StatusChip>}
        </div>
        {agenda.bad ? <LoadFail what="现场议程" onRetry={agenda.load} /> : !agenda.d ? <Loading inline /> : rows.length ? (
          <div className="tbl-wrap">
            <table className="tbl" aria-label="本场先确认">
              <thead><tr><th align="left">待确认</th><th align="left">放进哪场</th><th align="left">类型</th></tr></thead>
              <tbody>
                {rows.map((q) => (
                  <tr key={q.qid}>
                    <td><span className="mono">{q.qid}</span> {q.text}</td>
                    <td>{q.at.join("、")}</td>
                    <td><StatusChip tone={KINDS[q.reason][1]}>{KINDS[q.reason][0]}</StatusChip></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <EmptyState title="没有要当场确认的题">问卷回收与客户资料已能回答的，现场只快速确认。</EmptyState>}
        <div className="sub mt8">矛盾、无证据、开放题由议程自动放进相关场次；已访谈仍定不了的转人工确认卡。</div>
      </section>
    </>
  );
}

function ObsChecklist({ code, depth }) {
  const outline = useLoad(useCallback(() => api.interviewOutline(code), [code]));
  if (depth === "lite") return <EmptyState title="轻量档不做现场观察">本档只做访谈；需要现场观察时由项目经理调整档位。</EmptyState>;
  if (outline.bad) return <LoadFail what="观察清单" onRetry={outline.load} />;
  if (!outline.d) return <Loading inline />;
  const rows = obsList(outline.d);
  return (
    <section className="pnl pad" aria-label="观察清单区">
      <h2 className="h2">观察清单（{code} 定制）{rows.length || ""}</h2>
      <div className="sub mb12">来自调研包里要现场核验的题，按场次挂好；随离线包导出现场填写，回来后在 回收 › 纪要与观察 录入。文字证据不拍屏、不记 IP 和拓扑。</div>
      {rows.length ? (
        <div className="tbl-wrap">
          <table className="tbl" aria-label="观察清单">
            <thead><tr><th align="left">编号</th><th align="left">观察项</th><th align="left">哪几场看</th></tr></thead>
            <tbody>
              {rows.map((q) => (
                <tr key={q.qid}>
                  <td className="mono">{q.qid}</td>
                  <td>{q.text}{q.key_control && <> <StatusChip tone="warn">关键控制项</StatusChip></>}</td>
                  <td>{q.at.join("、")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <EmptyState title="还没有观察项">调研包发布、提纲生成后，要现场核验的题自动列在这里。</EmptyState>}
    </section>
  );
}

// 六期 issue 1336（示意 54 v4 f-m2-pack）：离线包页签——带走哪些、上次导出哪版、现场模式、禁拍照。
// 内容与数量取自访谈提纲（各场）与观察清单；上次导出取外发登记（client-files，kind=interview）；不加接口。
const MODES = [
  ["online", "在线", "现场能连公司网络时直接用平台"],
  ["offline", "离线包", "带 Word / Excel，回公司导入（资料回流）"],
  ["strict", "严格档现场工具", "资料不出现场，只带回摘要卡"],
];

export function lastExport(files) {
  return (files?.exports || []).filter((x) => x.kind === "interview").sort((a, b) => (a.at < b.at ? 1 : -1))[0] || null;
}

function OfflinePack({ code, strict }) {
  const outline = useLoad(useCallback(() => api.interviewOutline(code), [code]));
  const files = useLoad(useCallback(() => api.clientFiles(code), [code]));
  const [msg, setMsg] = useState({});
  const [busy, setBusy] = useState(false);
  const run = async (fn, ok) => {
    setBusy(true);
    setMsg({});
    try {
      const r = await fn();
      setMsg({ ok: ok(r) });
      files.load();
    } catch (e) {
      setMsg({ err: e.message || "导出失败" });
    } finally {
      setBusy(false);
    }
  };
  const pack = () => run(() => api.interviewExport(code),
    (r) => `已导出 ${r?.name || "访谈计划与提纲"}（日程 + 各场提纲，含现场要看），外发已自动登记`);
  const xlsx = () => run(() => api.clientMaterialsXlsx(code), () => "已下载资料回收台账（Excel）");
  const cards = outline.d?.cards?.length;
  const obs = outline.d ? obsList(outline.d).length : null;
  const last = lastExport(files.d);
  const cur = strict ? "strict" : "";
  return (
    <div className="row g14 od-top">
      <section className="pnl pad f1 mw0" aria-label="本次离线包">
        <b>本次离线包</b>
        <div className="sub mb8">客户现场不能连公司网络时，把这次要用的材料带走；回公司后在 回收 › 资料 一次导入。</div>
        {outline.bad && <LoadFail what="访谈提纲" onRetry={outline.load} />}
        <div className="tbl-wrap">
          <table className="tbl" aria-label="离线包内容">
            <thead><tr><th align="left">内容</th><th align="left">格式</th><th align="left">数量</th></tr></thead>
            <tbody>
              <tr><td>访谈日程与提纲（按角色，逐题记 已问 / 未问 / 客户不清楚）</td><td>Word</td><td>{cards == null ? "—" : `${cards} 场`}</td></tr>
              <tr><td>现场观察清单（随提纲“现场要看”，只记文字，不拍照）</td><td>Word</td><td>{obs == null ? "—" : `${obs} 项`}</td></tr>
              <tr><td>资料回收台账</td><td>Excel</td><td>1 份</td></tr>
            </tbody>
          </table>
        </div>
        <div className="sub mt8">每个文件带隐藏编号，回流按编号对位；改了文件名也能识别。</div>
        <div className="row mt8">
          <span className="sub">{last ? `上次导出 ${last.at.slice(5, 16).replace("T", " ")} · v${last.version}` : "还没导出过"}</span>
          <span className="f1" />
          <button type="button" className="btn sm" disabled={busy || strict} onClick={xlsx}>下载资料回收台账</button>
          <button type="button" className="btnp" disabled={busy || strict} onClick={pack}>导出离线包</button>
        </div>
        {strict && <div className="sub mt6" role="note">严格档资料不出现场，不导出离线包，用现场工具带回摘要卡。</div>}
        {msg.ok && <div className="sub ok-msg mt6" role="status">{msg.ok}</div>}
        {msg.err && <div className="err sub mt6" role="alert">{msg.err}</div>}
      </section>
      <div className="f1 mw0">
        <section className="pnl pad" aria-label="现场模式">
          <b>现场模式</b>
          <ul className="lst">
            {MODES.map(([k, name, desc]) => {
              const on = cur ? k === cur : k !== "strict";
              return (
                <li key={k}><StatusChip tone={on ? "ok" : "muted"}>{on ? "本项目可用" : "本项目不用"}</StatusChip> <b>{name}</b>
                  <div className="sub">{desc}</div></li>
              );
            })}
          </ul>
          <RelLink to={`${base(code)}/settings`}>在项目设置里改</RelLink>
        </section>
        <div className="note-amber mt6" role="note">机房照片、配置截图不进平台；观察只记文字，看到 IP、口令的地方写“已查看，未记录”。</div>
      </div>
    </div>
  );
}

// 现场访谈 › 准备：问卷对齐 → 提纲 → 观察清单 → 日程 → 离线包
export function PrepPage({ code }) {
  const { p, error, load } = useProject(code);
  const [tab, setTab] = useTab(["survey", "outline", "obsl", "sched", "pack"]);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const strict = p.tier === "strict";
  const b = base(p.code);
  return (
    <>
      <PageHeader cap={`${p.code} · ${p.industry} · 阶段 ${p.phase_name}`} title={`访谈准备 · ${p.service}`}
        desc="这次现场怎么问、怎么看：问卷对齐 → 提纲 → 观察清单 → 日程 → 离线包" />
      <Tabs label="访谈准备页签" tab={tab} onTab={setTab}
        tabs={[["survey", "问卷对齐"], ["outline", "提纲"], ["obsl", "观察清单"], ["sched", "日程"], ["pack", "离线包"]]} />
      {tab === "pack" && <OfflinePack code={p.code} strict={strict} />}
      {tab === "survey" && <SurveyAlign code={p.code} strict={strict} />}
      {tab === "outline" && <InterviewPlan code={p.code} view="outline" />}
      {tab === "obsl" && <ObsChecklist code={p.code} depth={p.depth} />}
      {tab === "sched" && (
        <>
          <InterviewPlan code={p.code} view="schedule" />
          <div className="row mt8">
            <RelLink to={`${b}/plan`}>交付管理 › 计划（拉长访谈周期、影响客户会议）</RelLink>
            <RelLink to={`${b}/change`}>交付管理 › 变更（超出合同工期）</RelLink>
          </div>
        </>
      )}
      <div className="row mt8">
        <RelLink to={`${b}/n2-run`}>现场访谈 › 现场</RelLink>
        <RelLink to={`${b}/n2-back`}>现场访谈 › 回收（资料、纪要与观察）</RelLink>
        <RelLink to={`${b}/p0-contract`}>立项 › 合同（要点卡与授权台账）</RelLink>
      </div>
    </>
  );
}
