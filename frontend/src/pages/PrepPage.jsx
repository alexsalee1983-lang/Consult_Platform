// 六期 #1179（#924 前置①）：现场访谈 › 准备 = 访谈准备页（总成 5.3，示意 54 v4 `#n2-prep`），替换四期“输入”页。
// 一个对象“这次现场怎么问、怎么看”：问卷对齐 → 提纲 → 观察清单 → 日程；离线包是导出动作。
// 只复用已有接口，不加接口、不加迁移：
// 问卷对齐 = 调研包发布状态（survey/d2/pack）+ 客户自评包（survey/selfeval；严格保护为摘要卡导入，D09 #1169 保持在准备层）
//            + 现场议程里需当场确认的题（survey/agenda：来源冲突、证据不足、开放题，按题去重合并到场次）；
// 提纲 / 日程 = 访谈计划（A106 InterviewPlan，survey/interview-plan*）各一面；
// 观察清单 = 各场提纲里“现场要看”的题按题去重（议程里现场核验类题，来源调研包）；
// 导出离线包 = 访谈计划与提纲 Word（日程 + 各场提纲，含“现场要看”），导出即外发登记。
// 原“输入”页的合同层在 立项 › 合同，资料层在 现场访谈 › 回收 › 资料（#1147），老页删除留给 #924。
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { api } from "../api.js";
import { LoadFail, Loading, ProjectLoading } from "../components/common.jsx";
import EvidenceMap from "../components/EvidenceMap.jsx";
import InterviewPlan from "../components/InterviewPlan.jsx";
import { CalTab, DistTab } from "../components/PrepCalDist.jsx";
import QuestionnaireEditor from "../components/QuestionnaireEditor.jsx";
import { Drawer, EmptyState, PageHeader, RelLink, StatusChip } from "../components/kit.jsx";
import SelfEval from "../components/SelfEval.jsx";
import StrictCards from "../components/StrictCards.jsx";
import Carryover from "../components/Carryover.jsx";
import { useProject } from "./ProjectPages.jsx";
import Workbench from "../components/Workbench.jsx";
import { BENCHES, benchTabs } from "../bench/benches.js";
import { useFinal } from "../bench/useFinal.js";
import { delivTo, pageTitle } from "../cockpit/navTree.js";
import { fmtTime } from "../localDate.js";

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

// 六期 issue 1360（54 v4 f-m2-survey）：问卷全景。自评三级按题选项的成熟度顺序判（选项从低到高排，“不清楚”不计）：
// 最高一档 = 已具备，最低一档 = 未具备，其余 = 部分；作废的答案不计。
export function selfLevel(f) {
  const i = (f.options || []).findIndex((o) => o.key === f.value);
  if (i < 0 || f.options.length < 2) return null;
  return i === f.options.length - 1 ? "ok" : i === 0 ? "no" : "part";
}

export function panorama(facts, rows) {
  const live = (facts || []).filter((f) => f.fact_status !== "superseded");
  const domOf = new Map(live.map((f) => [f.qid, f.domain || "其他"]));
  const doms = new Map();
  let ok = 0, all = 0;
  for (const f of live) {
    const lv = selfLevel(f);
    if (!lv) continue;
    const d = doms.get(domOf.get(f.qid)) || { name: domOf.get(f.qid), ok: 0, part: 0, no: 0, conflict: new Set(), insufficient: 0 };
    d[lv] += 1;
    if (f.conflict) d.conflict.add(f.qid);
    doms.set(d.name, d);
    all += 1;
    if (lv === "ok") ok += 1;
  }
  for (const q of rows) {
    const d = doms.get(domOf.get(q.qid));
    if (d && q.reason === "insufficient") d.insufficient += 1;
  }
  return {
    roles: new Set(live.map((f) => f.respondent_role).filter(Boolean)).size,
    ready: all ? Math.round((ok / all) * 100) : null,
    conflicts: rows.filter((q) => q.reason === "conflict").length,
    insufficient: rows.filter((q) => q.reason === "insufficient").length,
    domains: [...doms.values()],
  };
}

function verdict(d) {
  const parts = [];
  if (d.conflict.size) parts.push(`部门间矛盾 ${d.conflict.size} 题`);
  if (d.insufficient) parts.push(`无证据 ${d.insufficient} 题`);
  const n = d.ok + d.part + d.no;
  const head = d.ok * 2 > n ? "多数已具备，现场快速确认" : d.no * 2 > n ? "多数未具备，差距集中" : "部分具备，现场逐题核实";
  return parts.length ? `${parts.join("、")} → 现场先确认` : head;
}

const LV = [["ok", "已具备", "var(--ok)"], ["part", "部分", "var(--amber)"], ["no", "未具备", "var(--crim)"]];

function LevelBar({ d }) {
  const n = d.ok + d.part + d.no;
  let x = 0;
  return (
    <svg viewBox="0 0 100 4" width="100%" height="8" preserveAspectRatio="none" role="img"
      aria-label={`已具备 ${d.ok} · 部分 ${d.part} · 未具备 ${d.no}`}>
      <rect x="0" y="0" width="100" height="4" fill="var(--s3)" />
      {n > 0 && LV.map(([k, , color]) => {
        const w = (d[k] / n) * 100;
        const el = <rect key={k} x={x} y="0" width={w} height="4" fill={color} />;
        x += w;
        return el;
      })}
    </svg>
  );
}

function Panorama({ pano, rows, questions }) {
  const kpi = (cap, v, sub, tone) => (
    <div className="pnl pad">
      <div className="cap">{cap}</div><div className={`kpi-v mono${tone ? ` ${tone}` : ""}`}>{v}</div><div className="sub">{sub}</div>
    </div>
  );
  return (
    <>
      <div className="kpis mb12" aria-label="问卷全景">
        {kpi("回收", `${pano.roles} 部门`, questions ? `${questions} 题` : "按部门裁题")}
        {kpi("自评“已具备”", pano.ready == null ? "—" : `${pano.ready}%`, "按可判定的封闭题计")}
        {kpi("部门间矛盾", pano.conflicts, "同一题答案不同")}
        {kpi("待确认", rows.length, `含无证据 ${pano.insufficient}`)}
      </div>
      <section className="pnl pad mb8" aria-label="分领域自评区">
        <div className="sb"><h2 className="h2">分领域自评</h2>
          <span className="row g10">{LV.map(([k, n, color]) => (
            <span key={k} className="sub"><svg width="8" height="8" aria-hidden="true"><rect width="8" height="8" fill={color} /></svg> {n}</span>
          ))}</span>
        </div>
        {pano.domains.length ? (
          <div className="tbl-wrap">
            <table className="tbl" aria-label="分领域自评">
              <thead><tr><th align="left">领域</th><th align="left">已具备 / 部分 / 未具备</th><th align="left">汇总结论</th></tr></thead>
              <tbody>
                {pano.domains.map((d) => (
                  <tr key={d.name}>
                    <td>{d.name}</td>
                    <td><LevelBar d={d} /><span className="sub mono">{d.ok} / {d.part} / {d.no}</span></td>
                    <td className="sub">{verdict(d)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <EmptyState title="问卷还没回收">客户自评回收后按领域汇总在这里。</EmptyState>}
      </section>
    </>
  );
}

// 你的审阅：待确认默认全勾进“本场先确认”，取消勾选的现场不问；标“访谈要追问”；审阅完成才开始访谈。
// 审阅记录先存在本机浏览器（按项目），剔除未勾项、追问标记写回提纲接口由后端单跟进。
const reviewKey = (code) => `prep-review:${code}`;
function loadReview(code) {
  try { return JSON.parse(localStorage.getItem(reviewKey(code))) || {}; } catch { return {}; }
}

function SurveyAlign({ code, strict }) {
  const agenda = useLoad(useCallback(() => api.surveyAgenda(code), [code]));
  const packs = useLoad(useCallback(() => api.surveyPacks(code), [code]));
  const facts = useLoad(useCallback(() => api.surveyFacts(code), [code]));
  const [d2, setD2] = useState(null);
  const [rv, setRv] = useState(() => loadReview(code));
  useEffect(() => { api.d2Pack(code).then(() => setD2({ ok: true })).catch((e) => setD2({ error: e.message })); }, [code]);
  const save = (n) => { setRv(n); try { localStorage.setItem(reviewKey(code), JSON.stringify(n)); } catch { /* 本机存不下不影响页面 */ } };
  const rows = confirmFirst(agenda.d);
  const manual = (agenda.d?.manual || []).length;
  const off = new Set(rv.off || []);
  const ask = new Set(rv.ask || []);
  const flip = (k, qid) => {
    const s = new Set(rv[k] || []);
    if (s.has(qid)) s.delete(qid); else s.add(qid);
    save({ ...rv, [k]: [...s], done: false });
  };
  const picked = rows.filter((q) => !off.has(q.qid)).length;
  const pano = facts.d ? panorama(facts.d, rows) : null;
  return (
    <>
      {d2?.error && (
        <div className="note-amber" role="status">先发布调研包：{d2.error}。<Link to={delivTo(code, "D2")}>去调研包</Link></div>
      )}
      <div className="sb mb8">
        <div className="sub">你审阅问卷全景、标“访谈要追问”；对齐结论放进每场提纲开头的“本场先确认”。审阅完才能开始访谈。</div>
        <button type="button" className="u-btn pri" disabled={!agenda.d || rv.done} onClick={() => save({ ...rv, done: true })}>
          {rv.done ? "已审阅" : "审阅完成，注入提纲"}
        </button>
      </div>
      {rv.done && <div className="sub ok-msg mb8" role="status">已完成访谈前对齐；勾选的 {picked} 项进各场提纲“本场先确认”。</div>}
      {facts.bad ? <LoadFail what="问卷回收" onRetry={facts.load} />
        : pano ? <Panorama pano={pano} rows={rows} questions={agenda.d?.counts?.questions} /> : <Loading inline />}
      <div className="row g14 od-top">
        <section className="pnl pad f1 mw0" aria-label="本场先确认">
          <div className="sb">
            <h2 className="h2">待确认清单 {rows.length || ""}</h2>
            {manual > 0 && <StatusChip tone="warn">转人工 {manual} 项</StatusChip>}
          </div>
          <div className="sub mb8">勾选的进对应场次提纲“本场先确认”；问卷已答清的可取消勾选。</div>
          {agenda.bad ? <LoadFail what="现场议程" onRetry={agenda.load} /> : !agenda.d ? <Loading inline /> : rows.length ? (
            <div className="tbl-wrap">
              <table className="tbl" aria-label="本场先确认">
                <thead><tr><th align="left">进提纲</th><th align="left">待确认</th><th align="left">放进哪场</th><th align="left">类型</th><th align="left">访谈要追问</th></tr></thead>
                <tbody>
                  {rows.map((q) => (
                    <tr key={q.qid}>
                      <td><input type="checkbox" aria-label={`进提纲 ${q.qid}`} checked={!off.has(q.qid)} onChange={() => flip("off", q.qid)} /></td>
                      <td><span className="mono">{q.qid}</span> {q.text}</td>
                      <td>{q.at.join("、")}</td>
                      <td><StatusChip tone={KINDS[q.reason][1]}>{KINDS[q.reason][0]}</StatusChip></td>
                      <td><button type="button" className="u-btn sm" aria-pressed={ask.has(q.qid)} onClick={() => flip("ask", q.qid)}>
                        {ask.has(q.qid) ? "已标追问" : "标追问"}</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <EmptyState title="没有要当场确认的题">问卷回收与客户资料已能回答的，现场只快速确认。</EmptyState>}
          <div className="sub mt8">矛盾、无证据、开放题由议程自动放进相关场次；已访谈仍定不了的转人工确认卡。</div>
        </section>
        <div className="mw0 prep-side">
          <section className="pnl pad" aria-label="你的审阅">
            <b>你的审阅</b>
            <svg viewBox="0 0 100 4" width="100%" height="6" preserveAspectRatio="none" role="img" aria-label={`已勾 ${picked} / ${rows.length}`} className="mt6">
              <rect x="0" y="0" width="100" height="4" fill="var(--s3)" />
              <rect x="0" y="0" width={rows.length ? (picked / rows.length) * 100 : 0} height="4" fill="var(--cyan)" />
            </svg>
            <ul className="lst sub mt6">
              <li>全景领域 {pano ? pano.domains.length : "—"} 个</li>
              <li>待确认 {rows.length} 项 · 已勾 {picked}</li>
              <li>标“访谈要追问” {ask.size} 题</li>
            </ul>
            <div className="sub mt6">审阅记录暂存本机浏览器。</div>
          </section>
          <div className="pnl pad sub mt6" role="note">问卷题量随档位；按部门裁题，不问与该部门业务无关的题。</div>
        </div>
      </div>
      <Carryover code={code} />
      {strict ? (
        <>
          <div className="pnl pad sub mt8" role="note">严格保护不发客户自评包：客户在现场去标识后按摘要卡提交，先登记书面同意再导入。</div>
          <StrictCards code={code} />
        </>
      ) : packs.bad ? <LoadFail what="调研包与客户自评" onRetry={packs.load} />
        : packs.d ? <div className="mt8"><SelfEval code={code} packs={packs.d} /></div> : <Loading inline />}
    </>
  );
}

// 六期 issue 1687（演示 v10 要点抽屉）：按场次（观察区域）看完整要点与知识条目；打印表只印要点前两行，会前准备看这里。
export function ObsGuide({ code }) {
  const guide = useLoad(useCallback(() => api.observeGuide(code), [code]));
  const [open, setOpen] = useState(null);
  if (guide.bad) return <LoadFail what="观察要点" onRetry={guide.load} />;
  const areas = guide.d?.areas || [];
  if (!areas.length) return null;
  const a = areas.find((x) => x.area === open);
  return (
    <div className="mt12" aria-label="观察要点">
      <div className="cap">要点抽屉：按场次看完整要点与知识条目</div>
      <div className="row g8 wrap mt6">
        {areas.map((x) => (
          <button key={x.area} type="button" className="u-btn sm" onClick={() => setOpen(x.area)}>{x.area} · {x.count} 项</button>
        ))}
        <button type="button" className="u-btn sm" onClick={printObs}>打印观察表</button>
      </div>
      <ObsPrint areas={areas} />
      {a && (
        <Drawer title={`要点抽屉 · ${a.area}`} onClose={() => setOpen(null)}>
          <div className="tbl-wrap">
            <table className="tbl" aria-label="完整要点">
              <thead><tr><th align="left">项</th><th align="left">完整要点</th><th align="left">知识条目</th></tr></thead>
              <tbody>
                {a.points.map((q) => (
                  <tr key={q.qid}>
                    <td className="mono">{q.qid}</td>
                    <td>{q.text}{q.key_control && <> <StatusChip tone="warn">关键控制项</StatusChip></>}</td>
                    <td>{q.entries.length ? q.entries.map((e) => <div key={e.doc_id}><span className="mono">{e.doc_id}</span> {e.title}</div>)
                      : <span className="sub">知识中心暂无挂在该控制项上的条目</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="sub mt8">打印表上只印两行；会前准备看这里。涉 IP、口令只勾“已查看，未记录”。</div>
        </Drawer>
      )}
    </div>
  );
}

// 总成 5.12.5 / 附录 F.8（issue 1785）：观察表打印（A4 纵向，一个区域一页，浅色纸面令牌）。屏幕上不显示；
// 每项四个 5mm 勾选框（符合 / 部分 / 不符 / 未看到）、要点前两行新手提示、隐藏编号小字印在右侧供回录对位；
// 涉 IP、口令只勾“已查看，未记录”（红线 3）。
export const OBS_MARKS = ["符合", "部分", "不符", "未看到"];
export function printObs() {
  document.body.classList.add("print-obs");
  try { window.print(); } finally { document.body.classList.remove("print-obs"); }
}
export function ObsPrint({ areas }) {
  return (
    <div className="obs-print" aria-hidden="true">
      {areas.map((a) => (
        <section key={a.area} className="obs-page">
          <div className="obs-h">观察表 · {a.area} · {a.points.length} 项</div>
          <div className="obs-note">每项勾一个结论，现象只记文字；涉 IP、口令只勾“已查看，未记录”，不抄写。</div>
          <div className="tbl-wrap">
          <table className="obs-tbl">
            <thead><tr><th>观察项与新手提示</th><th>结论</th><th>现象描述 / 陪同人</th></tr></thead>
            <tbody>
              {a.points.map((q) => (
                <tr key={q.qid}>
                  <td><div className="obs-item">{q.control || q.qid}{q.key_control ? " · 关键控制项" : ""}<span className="hid-no">{q.qid}</span></div>
                    <div className="obs-hint">{q.text}</div></td>
                  <td className="obs-marks">{[...OBS_MARKS, "已查看，未记录"].map((m) => <span key={m} className="ck-line"><span className="ck5" />{m}</span>)}</td>
                  <td className="obs-write" />
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        </section>
      ))}
    </div>
  );
}

function ObsChecklist({ code }) {
  const outline = useLoad(useCallback(() => api.interviewOutline(code), [code]));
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
      <ObsGuide code={code} />
    </section>
  );
}

// 六期 issue 1336（示意 54 v4 f-m2-pack）：离线包（issue 1528 起是工作台“发放”页签）——带走哪些、上次导出哪版、现场模式、禁拍照。
// 内容与数量取自访谈提纲（各场）与观察清单；上次导出取外发登记（client-files，kind=interview）；不加接口。
const MODES = [
  ["online", "在线", "现场能连公司网络时直接用平台"],
  ["offline", "离线包", "带 Word / Excel，回公司导入（资料回流）"],
  ["strict", "严格保护现场工具", "资料不出现场，只带回摘要卡"],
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
          <span className="sub">{last ? `上次导出 ${fmtTime(last.at, { short: true })} · v${last.version}` : "还没导出过"}</span>
          <span className="f1" />
          <button type="button" className="u-btn sm" disabled={busy || strict} onClick={xlsx}>下载资料回收台账</button>
          <button type="button" className="u-btn pri" disabled={busy || strict} onClick={pack}>导出离线包</button>
        </div>
        {strict && <div className="sub mt6" role="note">严格保护资料不出现场，不导出离线包，用现场工具带回摘要卡。</div>}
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

// 现场访谈 › 准备。issue 1528 第 7 条：换工作台外壳，页签按 v7 调研准备（信息源地图 / 问卷 / 访谈提纲 / 观察清单 / 发放）；
// issue 1514：首页签为信息源地图（满宽矩阵，总成 v3.5 5.12.2），访谈日程暂在其下，日程页签另由 A242 搬；
// 旧四页签与页头离线包搬入：日程 = 信息源地图页签，离线包 = 发放；导出编辑 = 导出离线包（访谈计划与提纲 Word）；定稿去调研包签字。
// A242（总成 5.13.2）：日程搬入“日程”页签，发放页签加三渠道计数、发放表、部门卡与流水线，离线包留在发放页签下部。
// 老链接 ?tab=survey / outline / obsl / sched / pack 仍直达对应页签，v10 锚点 map / q / guide / cal / dist 同样直达；不带 ?tab 停在问卷（访谈前先对齐问卷）。
// issue 2034（v10 对齐）：访谈提纲、观察清单合成“提纲与观察表”一个页签（v10 guide），旧 ?tab=outline / obsl / observe 兼容跳到它。
const OLD_TAB = { survey: "survey", outline: "guide", obsl: "guide", observe: "guide", sched: "cal", cal: "cal", matrix: "matrix", pack: "send", send: "send",
  map: "matrix", q: "survey", guide: "guide", dist: "send" };

function Dist({ code, base: b, strict }) {
  const outline = useLoad(useCallback(() => api.interviewOutline(code), [code]));
  return <DistTab code={code} base={b} observe={outline.d ? obsList(outline.d).length : null}><OfflinePack code={code} strict={strict} /></DistTab>;
}

export function PrepPage({ code }) {
  const { p, error, load } = useProject(code);
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [members, setMembers] = useState([]);
  const [msg, setMsg] = useState({});
  const fin = useFinal(code, "D2");            // issue 1606：定稿按审阅分级
  useEffect(() => {
    Promise.resolve().then(() => api.members(code)).then((m) => setMembers(Array.isArray(m) ? m : [])).catch(() => setMembers([]));
  }, [code]);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const strict = p.tier === "strict";
  const b = base(p.code);
  const exportPack = () => api.interviewExport(p.code)
    .then((r) => setMsg({ ok: `已导出 ${r?.name || "访谈计划与提纲"}（日程 + 各场提纲，含现场要看），外发已自动登记` }))
    .catch((e) => setMsg({ err: e.message || "导出失败" }));
  const render = (k) => {
    if (k === "matrix") return <EvidenceMap code={p.code} base={b} />;
    if (k === "cal") return <CalTab code={p.code} base={b} />;
    // 六期 A241：问卷页签 = 页内增删改与增量补发（总成 5.13.2）；原问卷对齐（调研包、自评包、现场议程）放其下
    if (k === "survey") return (
      <>
        <QuestionnaireEditor code={p.code} />
        <h2 className="h2 mt12">问卷对齐（调研包与自评包）</h2>
        <SurveyAlign code={p.code} strict={strict} />
      </>
    );
    if (k === "guide") return (
      <>
        <InterviewPlan code={p.code} view="outline" />
        <div className="mt12"><ObsChecklist code={p.code} /></div>
      </>
    );
    if (k === "send") return <Dist code={p.code} base={b} strict={strict} />;
    return null;
  };
  return (
    <>
      <PageHeader cap={`${p.code} · ${p.industry} · ${p.service} · 阶段 ${p.phase_name}`} title={pageTitle("n2-prep", p.depth)}
        desc="这次现场怎么问、怎么看：信息源地图 → 问卷 → 提纲与观察表 → 日程 → 发放" />
      {msg.ok && <div className="sub ok-msg mb8" role="status">{msg.ok}</div>}
      {msg.err && <div className="err sub mb8" role="alert">{msg.err}</div>}
      <Workbench title={BENCHES.survey.title} tabs={benchTabs("survey", render)} at={OLD_TAB[params.get("tab")] || "survey"}
        reopen="version" members={members} drafter="Agent" changeTo={`${b}/change`}
        guide={{ text: "先在问卷页审阅问卷全景、勾“本场先确认”、标访谈要追问，审阅完成才开始访谈；观察只记文字不拍照；现场不能连网时在发放页导出离线包。" }}
        level={fin.level} pending={fin.pending} sections={fin.sections} bulkPassable={fin.bulkPassable} onPass={fin.onPass} selfCheck={fin.selfCheck}
        onBatchPass={fin.bulkPassable ? fin.onBatchPass : undefined} projectCode={p.code}
        onExport={strict ? undefined : exportPack}
        onFinal={() => fin.finalize().then(() => navigate(delivTo(p.code, "D2"))).catch((e) => setMsg({ err: e.message || "定稿失败" }))} />
      <div className="row mt8">
        <RelLink to={`${b}/n2-run`}>现场调研</RelLink>
        <RelLink to={`${b}/n2-run?tab=collect`}>现场调研 › 回收（资料、纪要与观察）</RelLink>
        <RelLink to={`${b}/p0-facts?view=contract`}>项目全景 › 合同包（要点卡与授权台账）</RelLink>
      </div>
    </>
  );
}
