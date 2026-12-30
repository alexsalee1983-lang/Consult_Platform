import { mmdd } from "../fmt.js";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router";
import { api } from "../api.js";
import { bjWall } from "../localDate.js";
import { hasBusinessRole, hasRole, ROLE_NAMES, useAuth } from "../auth.jsx";
import { LoadFail, Loading } from "../components/common.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import Icon from "../components/Icon.jsx";
import AskNowDrawer from "../components/AskNowDrawer.jsx";
import ExtractionDrawer from "../components/ExtractionDrawer.jsx";
import Drawer from "../components/Drawer.jsx";
import { EarlyStarts, KbTradeoffs } from "../components/ApproveCards.jsx";
import TodaySessions from "../components/TodaySessions.jsx";
import TaskReturn from "../components/TaskReturn.jsx";
import { ADVISOR_OPEN } from "../cockpitDrawer.js";
import { JOBS, onChange } from "../push.js";
import { finished, finishedText, hidePending, optimistic, recheckRows, settle } from "../tasks/recheck.js";
import { proxyTag, setActing, signBlocked } from "../proxy.js";
import { byProject, clearTaskBack, TRADE_GO, tradeFollowup, countBy, filterTasks, findFocus, fromTasks, GROUPS, layerSections, scopeOptions, startTask, taskKey,
  toggleFilter, confirmByProject, dayLabel, greeting, isoDay, nextMeetings, pageCounts } from "../tasks/view.js";

// 我的任务（三期 B17②；四期试用反馈 11-25 并入原工作台）：平台唯一的待办入口。
// 各类待办合一，按影响 × 不确定度排好；超出每日额度的折叠；拿不准的字段标黄；可退回由 Agent 重写；
// 顶部按类型筛选。
// 四期 A29（《平台规划刷新设计》3.2）：知识侧待办也在这里；别人的卡直接隐藏，不置灰；卡片统一格式：
// 标题、情况 / 补充两栏、推荐按键在前、影响说明、预计分钟；顶部写待处理数、预计分钟与每日额度（F2：自动办完数不在这里显示）
// 五期 A84（负责人 12-04，27 号示意 #mytasks）：全平台一个“我的任务”（项目 + 知识）。第一层急缓（今天必须 / 本周 / 可以等），
// 第二层事情类型（签署与确认 / 审批认可 / 例外与处置 / 补资料）；卡片标“项目 / 知识”可一键筛选；
// 项目卡与知识卡同一个排序值（紧迫度 ÷ 预估工时），显示在卡上；知识卡固定 5 项（做什么、为什么、初稿、预计耗时、截止）。
// 卡片按库里实况生成，处理完回到本页即重算收卡。
// 六期 F2（走查 14 条）：“去处理”深链直达那一项，办完自动回到这里（components/FromBack.jsx，A186 并入统一来源回跳）；?project= 只看该项目
// （驾驶舱“本项目待办 · 逾期”跳来）；?focus=类别:引用号 定位并高亮那张卡，不在本人清单里的提示在谁那里。
// 六期 A180（55-v3 首页 C 页签，负责人 12-13）：仍是唯一待办入口兼默认首页——一行问候；今天 / 本周 / 可以等计数滚动 + 本周完成环；
// 三个快捷入口（新建项目只给有立项权限的）；今天 / 本周分组、可以等收起，筛选平滑重排；右侧窄栏只放下次会议与按项目的待我确认。首页不放图表。
// 六期 issue 1999（60-v10 data-page="tasks"，负责人 12-22）：去掉快捷入口、待处理概况、预计分钟与每日额度；主栏 1fr + 右栏 300px，
// 问候与筛选行跨整行；卡片紧凑单行（图标、标题、元信息、到期、箭头），整卡点进处理页，确认与退回都在处理页里做；
// 右栏 本周进度（后端真数）→ 下次会议 → 待我确认；首屏 brief 分页取 30 条，“以后再说”点开再取，计数一律取后端全量。

// #791（总成 2.3、知识中心 v3.2 4.3、示意 27 d:trade）：专家本周工时排满，负责人就地取舍，办完重算收卡
const TRADE = [["add", "加人：临时借调其他专家"], ["delay", "延期：在办项目推迟用到这些知识"],
  ["drop", "放弃该章：写稿处标“勉强”"]];
function TradeDrawer({ t, onClose, onDone }) {
  const [choice, setChoice] = useState("");      // F2（LD16）：担责决定不预选
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const submit = async () => {
    setBusy(true);
    setErr("");
    try {
      await api.tradeTask(t.ref_id, choice);
      setDone(choice);                              // 关抽屉时再重算收卡，免得落实入口随卡一起消失
      setBusy(false);
    } catch (e) {
      setErr(e.message);
      setBusy(false);
    }
  };
  return (
    <Drawer title="排不上，需取舍" onClose={() => { onClose(); if (done) onDone(); }}>
      <div>{t.title}</div>
      <div className="sub">{t.impact_text}</div>
      <div className="cap mt12">选一项（Agent 已列选项）</div>
      {TRADE.map(([k, label]) => (
        <label key={k} className="lbl-blk">
          <input type="radio" name="trade" value={k} checked={choice === k} onChange={() => setChoice(k)} /> {label}
        </label>
      ))}
      <div className="sub">这里记下决定，本周不再提醒；选定后按下面的入口去落实。</div>
      {done ? (
        <div className="row mt12" role="status">
          <span className="sub">已记下决定。</span>
          <Link className="u-btn pri sm" to={tradeFollowup(done)}>{TRADE_GO[done]}</Link>
        </div>
      ) : <div className="mt12"><button className="u-btn pri sm" disabled={busy || !choice} onClick={submit}>提交决定</button></div>}
      {err && <div className="err" role="alert">{err}</div>}
    </Drawer>
  );
}

// 六期 B49④ 萃取访谈：只进“我的任务”，不新增页面。看 Agent 备的提纲；专家（或受访人）访谈后贴转写稿；
// 受访人确认后才拆条目进审核，不认可退回。贡献者看得到自己贡献的条目数。
function InterviewDrawer({ id, onClose, onDone }) {
  const [iv, setIv] = useState(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => { api.interview(id).then(setIv).catch((e) => setErr(e.message)); }, [id]);
  const run = async (fn) => {
    setBusy(true);
    setErr("");
    try {
      await fn();
      onClose();
      onDone();
    } catch (e) {
      setErr(e.message);
      setBusy(false);
    }
  };
  return (
    <Drawer title="萃取访谈" onClose={onClose}>
      {!iv ? <div className="sub">{err || <Loading inline />}</div> : <>
        <div>{iv.topic}</div>
        <div className="sub">产品 {iv.product} · 预约 {iv.scheduled_on || "—"} · 受访人 {iv.interviewee} · 知识专家 {iv.expert}</div>
        <div className="cap mt12">访谈提纲（{iv.outline_by === "agent" ? "Agent 已备" : "通用模板"}）</div>
        <pre className="sub prew">{iv.outline}</pre>
        {iv.status === "scheduled" && <>
          <div className="cap mt12">转写稿</div>
          <textarea className="inp w100" rows={8} aria-label="转写稿" maxLength={20000} value={text}
            placeholder="贴访谈转写稿（勿写客户名称、项目代号和客户原文；会先过机密级检测）"
            onChange={(e) => setText(e.target.value)} />
          <div className="mt8">
            <button className="u-btn pri sm" disabled={busy || !text.trim()}
              onClick={() => run(() => api.interviewTranscript(id, text.trim()))}>上传转写稿</button>
          </div>
          <div className="sub">上传后由受访人确认，确认后才自动拆成候选条目进审核。</div>
        </>}
        {iv.status === "transcribed" && iv.role === "interviewee" && <>
          <div className="cap mt12">待你确认的转写稿</div>
          <pre className="sub prew">{iv.transcript}</pre>
          <div className="row g6 mt8">
            <button className="u-btn pri sm" disabled={busy} onClick={() => run(() => api.extractionInterviewConfirm(id))}>确认，拆条目进审核</button>
            <button className="u-btn sm" disabled={busy} onClick={() => run(() => api.interviewReturn(id))}>退回重传</button>
          </div>
        </>}
        <div className="sub mt12" aria-label="我的贡献">
          你已贡献 <b className="mono">{iv.contributed?.items || 0}</b> 条经验（访谈 {iv.contributed?.interviews || 0}、萃取题 {iv.contributed?.answers || 0}）
        </div>
      </>}
      {err && iv && <div className="err" role="alert">{err}</div>}
    </Drawer>
  );
}

// 六期 A173（54-v4 我的任务›专家抽检卡）：知识运营按规则抽样派给专家，抽检卡就地弹框逐条通过 / 不通过；
// 不通过必填理由（后端同口径至少 5 个字），退回起草并计入抽检不通过率。对照原件仍可去知识审核“抽检”页签。
const REASON_MIN = 5;
function SpotDrawer({ t, onClose, onDone, onOptimistic }) {
  const [rows, setRows] = useState(null);
  const [pick, setPick] = useState({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => {
    const refs = new Set(t.refs?.length ? t.refs : [t.ref_id]);
    api.kbSamples(t.batch ? { batch: t.batch } : {})
      .then((d) => setRows(d.items.filter((v) => refs.has(v.id))))
      .catch((e) => setErr(e.message));
  }, [t]);
  const at = (id) => pick[id] || { decision: "pass", comment: "" };
  const set = (id, k, v) => setPick((p) => ({ ...p, [id]: { ...at(id), [k]: v } }));
  const submit = async () => {
    const bad = rows.filter((v) => at(v.id).decision === "fail" && at(v.id).comment.trim().length < REASON_MIN);
    if (bad.length) { setErr(`不通过须写理由（至少 ${REASON_MIN} 个字）`); return; }
    if (onOptimistic) {                          // 走查 C5：卡立即移到“已处理 · 等重算”，失败退回并提示
      const send = [...rows];
      onClose();
      onOptimistic(t, async () => {
        const errs = [];
        for (const v of send) {
          const p = at(v.id);
          try { await api.kbSample(v.id, p.decision, p.decision === "fail" ? p.comment.trim() : ""); } catch (e) { errs.push(`${v.title} ${e.message}`); }
        }
        if (errs.length) throw new Error(errs.join("；"));
      });
      return;
    }
    setBusy(true);
    setErr("");
    const left = [];
    const errs = [];
    for (const v of rows) {
      const p = at(v.id);
      try {
        await api.kbSample(v.id, p.decision, p.decision === "fail" ? p.comment.trim() : "");
      } catch (e) {
        left.push(v);
        errs.push(`${v.title}：${e.message}`);
      }
    }
    setBusy(false);
    if (!left.length) { onClose(); onDone(); return; }
    setRows(left);
    setErr(errs.join("；"));
  };
  return (
    <Drawer title="抽检" onClose={onClose} more={{ to: t.link, label: "到知识审核对照原件" }}>
      <div>{t.title}</div>
      <div className="sub">逐条核对：通过，或不通过并写明问题；不通过的退回起草，计入抽检不通过率。</div>
      {rows === null && !err && <Loading inline />}
      {rows && (
        <div className="mt8"><div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>条目</th><th>结论</th><th>理由</th></tr></thead>
            <tbody>
              {rows.map((v) => (
                <tr key={v.id}>
                  <td><div>{v.title}</div><div className="sub mono">{v.doc_id}</div></td>
                  <td>
                    <select className="inp" aria-label="结论" value={at(v.id).decision}
                      onChange={(e) => set(v.id, "decision", e.target.value)}>
                      <option value="pass">通过</option>
                      <option value="fail">不通过</option>
                    </select>
                  </td>
                  <td>
                    <input className="inp" aria-label="理由" maxLength={1000} disabled={at(v.id).decision !== "fail"}
                      placeholder={at(v.id).decision === "fail" ? "写明问题（必填，勿写客户原文）" : "通过无需理由"}
                      value={at(v.id).comment} onChange={(e) => set(v.id, "comment", e.target.value)} />
                  </td>
                </tr>
              ))}
              {rows.length === 0 && <tr><td colSpan={3} className="sub">这些条目已抽检完。</td></tr>}
            </tbody>
          </table>
        </div></div>
      )}
      <div className="row g6 mt12"><button className="u-btn pri sm" disabled={busy || !rows?.length} onClick={submit}>提交</button>
        {t.returnable && <TaskReturn kind={t.kind} refId={t.ref_id} onDone={() => { onClose(); onDone(); }} />}</div>
      {err && <div className="err" role="alert">{err}</div>}
    </Drawer>
  );
}

// #1249：入库流水线例外清单（唯一的人工入口：核验失败、Agent 拿不准、整批 / 单条撤回、整批拒收）并入我的任务；
// #1586 总成 6.7：依据层到期异常也列在这里（行带 tab，直达卡内抽检页签了结）。
// 只列类别、条目编号和批次号，条目链到知识审核处理。
// #1860：入库出错的批次带出错说明（平台说明，不含原文），知识管理员在这里重新提交。
// AC-kact-16：版本例外逐条补来源（只限待审的）/ 撤回 / 放行；到期异常仍到抽检页签了结。
// 六期 B88：候选抽检超 3 天（sample_overdue）同 Agent 拿不准，可撤回或放行（判抽检通过），不补来源。
const RESOLVABLE = new Set(["verify_failed", "rolled_back", "withdrawn", "unsure", "sample_overdue"]);
const NO_SOURCE = new Set(["unsure", "sample_overdue"]);
const RESOLVED = { source: "已补来源", withdraw: "已撤回", release: "已放行" };
function ResolveCell({ r, onErr }) {
  const [done, setDone] = useState("");
  const [src, setSrc] = useState(null);
  const go = (body) => api.kbIngestResolve(r.version_id, body).then(() => setDone(RESOLVED[body.decision])).catch((e) => onErr(e.message));
  if (!RESOLVABLE.has(r.kind)) return <td className="sub">—</td>;
  if (done) return <td className="sub">{done}</td>;
  return (
    <td>
      {!NO_SOURCE.has(r.kind) && (src === null
        ? <button className="u-btn sm" onClick={() => setSrc("")}>补来源</button>
        : <><input aria-label="来源说明" value={src} maxLength={300} onChange={(e) => setSrc(e.target.value)} />
          {" "}<button className="u-btn pri sm" disabled={!src.trim()} onClick={() => go({ decision: "source", source: src.trim() })}>确认补来源</button></>)}
      {" "}<button className="u-btn sm" onClick={() => go({ decision: "withdraw" })}>撤回</button>
      {" "}<button className="u-btn sm" onClick={() => go({ decision: "release" })}>放行</button>
    </td>
  );
}

function IngestDrawer({ t, onClose }) {
  const [rows, setRows] = useState(null);
  const [err, setErr] = useState("");
  const [sent, setSent] = useState({});
  useEffect(() => { api.kbIngestExceptions().then((d) => setRows(d.items)).catch((e) => setErr(e.message)); }, []);
  const retry = (batch) => api.kbIngestRetry(batch).then(() => setSent((m) => ({ ...m, [batch]: true }))).catch((e) => setErr(e.message));
  return (
    <Drawer title="入库例外" onClose={onClose} more={{ to: t.link, label: "到知识审核处理" }}>
      <div>{t.title}</div>
      <div className="sub">入库流水线自动处理不了的事项：核验失败、Agent 拿不准、整批或单条撤回、依据到期异常的条目到知识审核处理；整批拒收的批次请核对采集机回传；入库出错的批次看说明处理后重新提交。核验失败、撤回和 Agent 拿不准的条目可在本表逐条补来源、撤回或放行。</div>
      {rows === null && !err && <Loading inline />}
      {rows && (
        <div className="mt8"><div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>类别</th><th>条目</th><th>批次</th><th>处理</th></tr></thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={`${r.kind}-${r.version_id || r.batch}-${i}`}>
                  <td><span className="u-chip c-n">{r.label}</span></td>
                  <td>{r.version_id
                    ? <Link to={fromTasks(`/kb/card/version?${r.tab ? `tab=${r.tab}&` : ""}version=${r.version_id}`)} className="mono">{r.doc_id} v{r.version}</Link>
                    : <span className="sub">{r.reason || "—"}</span>}</td>
                  <td className="mono sub">{r.batch || "—"}
                    {r.kind === "batch_error" && (sent[r.batch]
                      ? <span className="sub"> 已重新提交</span>
                      : <> <button className="u-btn sm" onClick={() => retry(r.batch)}>重新提交</button></>)}</td>
                  <ResolveCell r={r} onErr={setErr} />
                </tr>
              ))}
              {rows.length === 0 && <tr><td colSpan={4} className="sub">例外已处理完。</td></tr>}
            </tbody>
          </table>
        </div></div>
      )}
      {err && <div className="err" role="alert">{err}</div>}
    </Drawer>
  );
}

// issue 1999（60-v10 .tk）：紧凑单行，整卡点进处理页（有抽屉的类别开抽屉，其余进 t.link）；签署不可代理的卡不可点
// issue 2071：先行启动、知识取舍从项目总览迁来（总成 5.x 我的任务›审批与认可），卡内视图在抽屉里办
const DRAWER_KINDS = new Set(["capacity_trade", "sample", "ingest_exception", "interview", "ask_now", "extraction", "early_start", "kb_tradeoff"]);
const TIER_NAME = { today: "今天", week: "本周", wait: "以后再说" };
function TaskRow({ t, kindName, onOpen, hl }) {
  const blocked = signBlocked(t);
  const body = (
    <>
      <span className="ico"><Icon name={GROUP_ICON[t.group] || "task"} /></span>
      <span className="mw0">
        <span className="tt">{t.title}
          <span className={`u-chip ${t.domain === "knowledge" ? "c-n" : "c-c"}`}>{t.domain === "knowledge" ? "知识" : "项目"}</span>
          {t.uncertainty > 0 && <span className="u-chip c-a">存疑</span>}
          {t.proxy_for && <span className="u-chip c-a" title="代理期内替对方处理的卡（总成附录 F.7）">{proxyTag(t)}</span>}
        </span>
        <span className="mt2">{[t.project_code, t.know_type || kindName, blocked ? "签署不可代理，请本人签或由项目经理换签署人" : t.impact_text]
          .filter(Boolean).join(" · ")}</span>
      </span>
      <span className={`due${t.overdue ? " r" : ""}`} title={`排序值 ${t.priority} = 紧迫度 ${t.score} ÷ 预估工时`}>{t.overdue ? "逾期" : TIER_NAME[t.layer || "week"]}</span>
      <span className="arr"><Icon name="arrow" /></span>
    </>
  );
  const go = () => { setActing(t); onOpen(t); };
  return (
    <li aria-label="任务卡" data-task={taskKey(t)} className={hl ? "flash" : undefined} data-focus={hl || undefined}>
      {blocked ? <div className="tk off">{body}</div>
        : DRAWER_KINDS.has(t.kind) ? <button type="button" className="tk" title={t.action || "去处理"} onClick={go}>{body}</button>
        : t.link ? <Link className="tk" to={fromTasks(t.link)} title={t.action || "去处理"} onClick={() => { startTask(t); setActing(t); }}>{body}</Link>
        : <div className="tk off">{body}</div>}
    </li>
  );
}

// 六期 issue 1910（总成第四节“会议行动项……逾期冒泡”“没回流的冒泡进我的任务”）：本人名下逾期项聚合置顶，
// 与下方分层同一份 myTasks 数据（总成 2.12 唯一数据源），办完重算后自然消失；无逾期不显示
function OverdueBubble({ tasks, onFocus }) {
  const over = tasks.filter((t) => t.overdue);
  if (!over.length) return null;
  const row = (t) => <span>{t.project_code && <span className="mono sub">{t.project_code} · </span>}{t.title} <span className="u-chip c-r">逾期</span></span>;
  return (
    <section className="pnl todo" aria-label="逾期冒泡">
      <div className="bd">
        <h3 className="tier"><i className="dot r" />逾期 <span className="cnt mono">{over.length}</span></h3>
        <ul className="lst">{over.map((t) => (
          <li key={taskKey(t)}>{/* issue 2071（60-v10 整卡点击）：整行点进处理页；没有处理页的定位到下方那张卡 */}
            {t.link && !signBlocked(t)
              ? <Link className="sb" to={fromTasks(t.link)} onClick={() => { startTask(t); setActing(t); }}>{row(t)}</Link>
              : <button type="button" className="sb btn-plain" onClick={() => onFocus(taskKey(t))}>{row(t)}</button>}
          </li>
        ))}</ul>
      </div>
    </section>
  );
}

// 六期 #922（建议 4 / B62）：去标识周汇总，只给负责人看计数（低风险例外由管理员一步处置，负责人按周看）
const DEID_PARTS = [["auto", "自动通过", "ok"], ["one_step", "管理员一步", "c"],
  ["two_step", "转负责人批准", "a"], ["rejected", "退回", "r"]];

function DeidWeekly() {
  const [w, setW] = useState(null);
  const [bad, setBad] = useState(false);
  const load = useCallback(() => api.kbDeidWeekly().then((v) => { setBad(false); setW(v); }, () => setBad(true)), []);
  useEffect(() => { load(); }, [load]);
  if (bad) return <LoadFail what="去标识周汇总" onRetry={load} />;
  if (!w?.total) return null;
  const cats = Object.entries(w.categories || {}).filter(([k, n]) => k && n > 0).sort((a, b) => b[1] - a[1]);
  return (
    <section className="pnl pad col g6" aria-label="去标识周汇总">
      <div className="sb"><h2 className="h2">去标识周汇总</h2>
        <span className="sub">近 {w.days} 天处置 <b className="mono">{w.total}</b> 件</span></div>
      <div className="deid-split" role="img" aria-label="处置方式占比">
        {DEID_PARTS.map(([k, , color]) => w[k] > 0 && <span key={k} className={`bg-${color}`} style={{ "--w": w[k] }} />)}
      </div>
      <div className="row g12 wrap">
        {DEID_PARTS.map(([k, label, color]) => (
          <span key={k} className="sub"><span className={`tx-${color}`}>●</span> {label} <b className="mono">{w[k] || 0}</b></span>))}
      </div>
      {cats.length > 0 && <div className="sub">替换类别：{cats.map(([k, n]) => `${k} ${n}`).join("、")}</div>}
    </section>
  );
}

// 五期 A64③（25 号示意）：“全组”是同一批知识待办的全组表，供知识专家 / 管理员看派给谁、卡在哪；只读
function GroupQueue() {
  const [g, setG] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => { setError(null); api.myTasksGroup().then(setG).catch((e) => setError(e.message || "failed")); }, []);
  useEffect(load, [load]);
  if (error) return <LoadFail what="全组队列" onRetry={load} />;
  if (!g) return <Loading />;
  return (
    <section className="pnl pad" aria-label="知识工作队列 · 全组">
      <div className="sb"><h2 className="h2">知识工作队列 · 全组 <span className="sub mono">{g.total ?? g.rows.length}</span></h2>
        <span className="sub">按影响排；超时 3 个工作日提醒，7 天升级
          {g.total > g.rows.length && <>；显示前 <b className="mono">{g.rows.length}</b> 条 / 共 <b className="mono">{g.total}</b> 条</>}</span></div>
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>类型</th><th>事项</th><th>派给</th><th>已等</th><th>超时</th><th></th></tr></thead>
        <tbody>
          {g.rows.map((r) => (
            <tr key={`${r.kind}-${r.ref_id}`}>
              <td>{r.kind_name}</td>
              <td>{r.title}</td>
              <td>{r.assignee || "待派"}</td>
              <td className="mono">{r.days} 天</td>
              <td className={r.overdue ? "tx-a" : undefined}>{r.overdue}</td>
              <td><Link className="u-btn sm" to={r.link}>去看</Link></td>
            </tr>
          ))}
          {g.rows.length === 0 && <tr><td colSpan={6} className="sub">全组没有等人处理的知识事项。</td></tr>}
        </tbody>
      </table>
      </div>
    </section>
  );
}

// 六期 A174（拍板 10）→ A180（55-v3）：下次会议——本人所在项目主计划里本周今天及以后的会议节点，今天的有呼吸点；点项进对应会议节点。
// 只列会名与项目代号，不显示节点编号与交付件编号；接口失败不挡任务列表。
const WEEKDAY = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
function NextMeetings({ today }) {
  const [w, setW] = useState(null);
  useEffect(() => { api.myMeetings().then(setW).catch(() => setW(null)); }, []);
  if (!w) return null;
  const items = nextMeetings(w.items, today);
  return (
    <aside className="pnl pad col g4" aria-label="下次会议">
      <div className="sb"><h2 className="h2">下次会议</h2><span className="sub">我参与的项目</span></div>
      {items.length ? (
        <ul className="lst">
          {items.map((m) => (
            <li key={`${m.project_code}-${m.stage}-${m.date}`} className="mtg">
              <span className={`mtg-d${m.soon ? " today" : ""}`}>
                <b className="mono">{m.date.slice(8)}</b><span>{m.soon ? "今天" : WEEKDAY[new Date(`${m.date}T00:00:00`).getDay()]}</span>
              </span>
              <span className="mw0">
                <Link to={m.link}>{m.soon && <i className="breath" title="会议临近" />}<b>{m.project_code} {m.name}</b></Link>
                <div className="sub mono">{mmdd(m.date)}{[m.strict && " · 严格保护", m.slip_days > 0 && ` · 顺延 ${m.slip_days} 天`].filter(Boolean).join("")}</div>
              </span>
            </li>
          ))}
        </ul>
      ) : <span className="sub">本周没有客户会。</span>}
    </aside>
  );
}

// A180：按项目的待我确认（签署与确认类），点项进项目
function ConfirmRail({ tasks }) {
  const rows = confirmByProject(tasks);
  if (!rows.length) return null;
  return (
    <aside className="pnl pad col g4" aria-label="待我确认">
      <div className="sb"><h2 className="h2">待我确认</h2><span className="sub">按项目</span></div>
      <ul className="lst">
        {rows.map((r) => (
          <li key={r.code}>
            <Link className="cf-row" to={`/project/${encodeURIComponent(r.code)}`}>
              <span className="mono">{r.code}</span><span className="sub mw0 ell">{r.titles.join("、")}</span><b className="mono">{r.n}</b>
            </Link>
          </li>
        ))}
      </ul>
    </aside>
  );
}

// A180：计数滚动（约 0.7 秒缓出；减少动效或不支持时直接显示终值）
const calm = () => typeof window === "undefined" || !window.matchMedia || !window.requestAnimationFrame
  || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
function CountUp({ to }) {
  const [n, setN] = useState(() => (calm() ? to : 0));
  useEffect(() => {
    if (calm()) { setN(to); return undefined; }
    let raf = 0;
    const t0 = performance.now();
    const step = () => {
      const k = Math.min(1, (performance.now() - t0) / 700);
      setN(Math.round((1 - (1 - k) ** 3) * to));
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [to]);
  return <>{n}</>;
}

// A180 → issue 1999（60-v10）：首页顶部——问候、今天 / 本周 / 逾期三格计数（后端全量计数）
const TIERS = [["today", "今天", "a"], ["week", "本周", "c"], ["overdue", "逾期", "r"]];
const GROUP_ICON = { sign: "sign", approve: "approve", exception: "exc", material: "fill" };

// #1406（57-v3）→ issue 1999：“以后再说”收起行写明件数、含哪几类、几点汇总提醒
export function waitLine(L, n = L.count) {
  const parts = L.groups.map((g) => `${g.rows.length} 件${g.name}`);
  return `以后再说 ${n} 件已收起${parts.length ? `（含 ${parts.join("、")}）` : ""}，每日 08:30 汇总提醒`;
}
function Greet({ user, counts, now }) {
  return (
    <div className="greet">
      <div><h1 className="h1">{greeting(now.getHours())}，{user?.displayName || user?.username || "你好"}<span className="sub greet-d">{dayLabel(now)}</span></h1>
        <div className="sub greet-sum">只列必须由你做的事；Agent 自动完成的不出现</div></div>
      <div className="tiers" aria-label="待办计数">
        {TIERS.map(([k, label, dot]) => (
          <div key={k} className="tierbox" data-tier={k}>
            <div className={`n${k === "overdue" && counts.overdue ? " crim" : ""}`}><CountUp to={counts[k]} /></div>
            <div className="k"><i className={`dot ${dot}`} />{label}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

// issue 1999（60-v10 右栏第一块）：本周进度甜甜圈——已完成（后端真数）/ 待办（后端全量）；后端未给已完成数时只写待办
function WeekProgress({ done, open }) {
  const total = (done || 0) + open;
  const pct = total ? ((done || 0) / total) * 100 : 0;
  return (
    <aside className="pnl pad col g6" aria-label="本周进度">
      <h2 className="h2">本周进度</h2>
      <div className="row g12">
        <svg width="96" height="96" viewBox="0 0 44 44" role="img" aria-label="已完成 / 待办">
          <circle cx="22" cy="22" r="18" fill="none" stroke="var(--amber)" strokeWidth="6" />
          <circle className="wk-arc" cx="22" cy="22" r="18" fill="none" stroke="var(--ok)" strokeWidth="6"
            pathLength="100" strokeDasharray={`${pct} 100`} transform="rotate(-90 22 22)" />
          <text x="22" y="24" textAnchor="middle" fontSize="8" fill="var(--tx)" className="mono">{done == null ? open : `${done}/${total}`}</text>
        </svg>
        <div className="sub col g4">
          {done != null && <span><i className="dot g" /> 已完成 <b className="mono">{done}</b> 项</span>}
          <span><i className="dot a" /> 待办 <b className="mono">{open}</b> 项</span>
        </div>
      </div>
    </aside>
  );
}

// A180：筛选平滑重排（FLIP，原生 Web Animations；减少动效或不支持时不动）
function useFlip(box, deps) {
  const first = useRef(null);
  const snap = () => {
    if (calm() || !box.current) return;
    first.current = new Map([...box.current.querySelectorAll("[data-task]")].map((x) => [x.dataset.task, x.getBoundingClientRect().top]));
  };
  useLayoutEffect(() => {
    const m = first.current;
    first.current = null;
    if (!m || !box.current) return;
    for (const x of box.current.querySelectorAll("[data-task]")) {
      if (!x.animate) continue;
      const top = x.getBoundingClientRect().top;
      if (m.has(x.dataset.task)) {
        const dy = m.get(x.dataset.task) - top;
        if (dy) x.animate([{ transform: `translateY(${dy}px)` }, { transform: "none" }], { duration: 320, easing: "cubic-bezier(.2,.7,.2,1)" });
      } else x.animate([{ opacity: 0, transform: "translateY(6px)" }, { opacity: 1, transform: "none" }], { duration: 280, delay: 60, easing: "ease-out", fill: "backwards" });
    }
  }, deps); // eslint-disable-line react-hooks/exhaustive-deps
  return snap;
}

const PAGE = 30;                                  // issue 1999：首屏只取 30 条（brief），其余点开再取
export default function MyTasks() {
  const { user } = useAuth();
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [more, setMore] = useState(false);
  const [domain, setDomain] = useState("");
  const [group, setGroup] = useState("");
  const [scope, setScope] = useState("mine");
  const [showWait, setShowWait] = useState(false);
  const [now] = useState(() => bjWall());   // issue 2311：问候语、日期行按服务器北京时间
  const box = useRef(null);
  const flip = useFlip(box, [domain, group, showWait]);
  const [params, setParams] = useSearchParams();
  const notice = useLocation().state?.notice;      // 六期 A156：单卡页办完回来提示“已收 1 张”
  const project = params.get("project") || "";
  const focus = params.get("focus") || "";
  const done = params.get("done") || "";
  const [where, setWhere] = useState(null);       // F10：focus 的卡不在本人清单里时，在谁那里
  const scrolled = useRef("");
  const [tradeId, setTradeId] = useState(() => Number(params.get("trade")) || 0);
  const [interviewId, setInterviewId] = useState(() => Number(params.get("interview")) || 0);
  const [askId, setAskId] = useState(() => Number(params.get("ask")) || 0);
  const [extractId, setExtractId] = useState(() => Number(params.get("extraction")) || 0);   // #923：萃取页并入抽屉
  const [spot, setSpot] = useState(null);
  const [ingest, setIngest] = useState(null);
  const [approve, setApprove] = useState(null);     // issue 2071：先行启动 / 知识取舍抽屉
  const [pend, setPend] = useState([]);             // 走查 C5：乐观移到“已处理 · 等重算”的卡
  const [optMsg, setOptMsg] = useState("");         // 提交失败退回 / 重算完关卡的提示
  const prevRe = useRef(null);
  const approved = useRef(false);
  const canGroup = hasRole(user, "knowledge_expert") || hasRole(user, "knowledge_admin");
  const whole = Boolean(focus || project);          // 定位某张卡 / 只看某项目时取全量，免得要找的卡在后面的页
  const loaded = useRef(PAGE);
  const load = useCallback(() => {
    (whole ? api.myTasks() : api.myTasks({ limit: Math.max(PAGE, loaded.current) }))
      .then((r) => { setError(null); setD(r); }).catch((e) => setError(e.message || "failed"));
  }, [whole]);
  useEffect(load, [load]);
  useEffect(() => {                                 // 走查 C5：服务端刷新后收掉已确认的乐观项；离开排队的重算出提示
    if (!d) return;
    setPend((p) => settle(p, d.tasks));
    const now = d.rechecking || [];
    if (prevRe.current) {
      const text = finishedText(finished(prevRe.current, now, d.tasks));
      if (text) setOptMsg(text);
    }
    prevRe.current = now;
  }, [d]);
  const waiting = (d?.rechecking || []).length > 0;
  useEffect(() => (waiting ? onChange([JOBS], load) : undefined), [waiting, load]);   // 重算任务结束即刷新（推送，不轮询）
  const act = (t, run) => optimistic(t, run, setPend, setOptMsg).then(load);   // 成功或部分失败都按服务端实况刷新
  const rest = d && !whole ? Math.max(0, (d.total ?? d.tasks.length) - d.tasks.length) : 0;
  const loadMore = () => {                          // 取剩下的（一次最多 500，与接口上限一致）
    if (!rest || more) return;
    setMore(true);
    api.myTasks({ offset: d.tasks.length, limit: 500 }).then((r) => {
      setD((x) => { loaded.current = x.tasks.length + r.tasks.length; return { ...x, tasks: [...x.tasks, ...r.tasks] }; });
    }).catch((e) => setError(e.message || "failed")).finally(() => setMore(false));
  };
  useEffect(clearTaskBack, []);                    // 回到本页即结束“办完自动回”
  useEffect(() => {                                // #1406（57-v3）：首页按“/”问顾问助手（输入框里不拦）
    const f = (e) => {
      if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey || e.target?.closest?.("input, textarea, select, [contenteditable]")) return;
      e.preventDefault();
      window.dispatchEvent(new Event(ADVISOR_OPEN));
    };
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
  }, []);
  const hit = d && focus ? findFocus(d.tasks, focus) : null;
  useEffect(() => {
    setWhere(null);
    if (!d || !focus) return;
    if (hit) {
      if (scrolled.current === focus) return;
      scrolled.current = focus;
      document.querySelector(`[data-task="${taskKey(hit)}"]`)?.scrollIntoView?.({ block: "center" });
      return;
    }
    const [kind, ref] = focus.split(":");
    api.locateTask(kind, Number.parseInt(ref, 10) || 0).then(setWhere).catch(() => setWhere({ state: "none" }));
  }, [d, focus, hit]);
  const drop = (k) => { const q = new URLSearchParams(params); q.delete(k); setParams(q, { replace: true }); };
  const pickProject = (code) => {                 // issue 2032：按项目切换走 ?project=（取全量，免得该项目的卡在后面的页）
    if (code === project) return;
    const q = new URLSearchParams(params);
    if (code) q.set("project", code); else q.delete("project");
    setParams(q, { replace: true });
  };
  if (!d && error) {
    return (
      <div className="col g12">
        <PageHeader cap={`任务 · ${(user?.roles || []).map((r) => ROLE_NAMES[r] || r).join("、") || "本人"}`} title="我的任务" desc="先按急缓分层，层内越急、越省事的越靠前" />
        <LoadFail what="我的任务" onRetry={load} />
      </div>
    );
  }
  if (!d) return <Loading />;
  const name = (k) => d.kinds[k]?.name || k;
  const pool = byProject(hidePending(d.tasks, pend), project);
  const re = recheckRows(pend, d.rechecking);
  const all = filterTasks(pool);
  const inDomain = filterTasks(pool, domain);
  const rows = filterTasks(pool, domain, group);   // issue 2071：超出每日额度不再折叠（v10 无），排序仍用后端额度与工时估算
  const server = !project && rest > 0;              // 只取了一页时，筛选角标用后端全量计数
  const domainCount = server && d.domains ? d.domains : countBy(all, "domain");
  const groupCount = server && !domain && d.groups
    ? Object.fromEntries(Object.entries(d.groups).map(([k, v]) => [k, v.count])) : countBy(inDomain, "group");
  const counts = project ? pageCounts({ tasks: pool }) : pageCounts(d, pool);
  const open = counts.today + counts.week + counts.later;
  const side = d.member_projects > 0;     // A174：项目成员右栏放下次会议
  const trade = tradeId ? d.tasks.find((t) => t.kind === "capacity_trade" && t.ref_id === tradeId) : null;
  const openTask = (t) => {
    if (t.kind === "capacity_trade") setTradeId(t.ref_id);
    else if (t.kind === "sample") setSpot(t);
    else if (t.kind === "ingest_exception") setIngest(t);
    else if (t.kind === "interview") setInterviewId(t.ref_id);
    else if (t.kind === "ask_now") setAskId(t.ref_id);
    else if (t.kind === "extraction") setExtractId(t.ref_id);
    else if (t.kind === "early_start" || t.kind === "kb_tradeoff") setApprove(t);
  };
  const list = (rows) => (
    <ul className="lst tk-lst">{rows.map((t) => <TaskRow key={taskKey(t)} t={t} kindName={name(t.kind)} hl={t === hit} onOpen={openTask} />)}</ul>
  );
  return (
    <div className="col g12">
      {notice && <div className="pnl pad sub" role="status">{notice}</div>}
      {optMsg && <div className="pnl pad sub" role="alert" aria-label="提交提示">{optMsg}</div>}
      {canGroup && (
        <div className="u-seg" role="tablist" aria-label="我的 / 全组">
          {[["mine", "我的"], ["group", "全组"]].map(([k, label]) => (
            <button key={k} type="button" role="tab" aria-selected={scope === k} className={scope === k ? "on" : undefined}
              onClick={() => setScope(k)}>{label}</button>
          ))}
        </div>
      )}
      {scope === "group" ? <GroupQueue /> : <div className="home-grid">
      <Greet user={user} counts={counts} now={now} />
      <div className="qa" aria-label="筛选">
        <div className="u-seg" role="group" aria-label="按类型筛选">
          <button type="button" className={!group ? "on" : undefined} aria-pressed={!group} onClick={() => { flip(); setGroup(""); }}>
            全部 <em>{server && !domain ? d.total : inDomain.length}</em>
          </button>
          {GROUPS.map(([k, label]) => (
            <button key={k} type="button" className={group === k ? "on" : undefined} aria-pressed={group === k}
              onClick={() => { flip(); setGroup((g) => toggleFilter(g, k)); }}>
              <Icon name={GROUP_ICON[k]} />{label} <em>{groupCount[k] || 0}</em>
            </button>
          ))}
        </div>
        <div className="u-seg" role="group" aria-label="按项目筛选">
          {scopeOptions(d.tasks).map(([k, label]) => {
            const on = k === "kb" ? domain === "knowledge" && !project : k ? project === k : !project && !domain;
            const n = k === "kb" ? (server ? domainCount.knowledge || 0 : filterTasks(d.tasks, "knowledge").length) : k ? byProject(d.tasks, k).length : server ? d.total : filterTasks(d.tasks).length;
            return (
              <button key={k || "all"} type="button" className={on ? "on" : undefined} aria-pressed={on}
                onClick={() => { flip(); setDomain(k === "kb" ? "knowledge" : ""); setGroup(""); pickProject(k === "kb" ? "" : k); }}>
                {label} <em>{n}</em>
              </button>
            );
          })}
        </div>
        {hasRole(user, "knowledge_expert") && <>
          {d.tasks.some((t) => ["kb_content", "practice", "benchmark"].includes(t.kind)) && <Link className="u-btn sm" to="/kb/card/practice?view=groups">知识内容按组成批认可</Link>}
          <Link className="u-btn sm" to="/kb/card/practice?view=profile">我的专长</Link>
        </>}
        <span className="more">排序：紧迫度 ÷ 预估工时 · 其余进每日汇总（08:30）</span>
      </div>
      <div className="col g12 mw0" ref={box}>
      <OverdueBubble tasks={all} onFocus={(k) => { const q = new URLSearchParams(params); q.set("focus", k); setParams(q, { replace: true }); }} />
      {hasRole(user, "project_lead") && <DeidWeekly />}
      {(project || focus || done || (tradeId > 0 && !trade)) && (
        <div className="row g8 wrap" role="status" aria-label="定位">
          {project && <><span className="u-chip">只看 {project}</span><button type="button" className="u-btn ghost sm" onClick={() => drop("project")}>清除</button></>}
          {tradeId > 0 && !trade && <span className="sub">这张取舍卡已处理</span>}
          {done && <span className="sub ok-msg">刚办完的那一项已收卡</span>}
          {focus && !hit && where && (
            <span className="sub">{where.state === "other"
              ? `这张卡在 ${where.who} 的“我的任务”里${where.title ? `：${where.title}` : ""}`
              : "这张卡已处理，或不在你的待办里"}</span>
          )}
        </div>
      )}
      {!d.member_projects && (hasRole(user, "consultant") || hasRole(user, "project_lead")) && (   // F2（EX6）：纯知识专家不提示
        <section className="pnl pad">
          <span className="sub">{hasRole(user, "project_lead")
            ? "你还不是任何项目的成员。立项时把自己指定为项目经理，或请项目经理把你加入项目。"
            : "你还不是任何项目的成员，请项目经理把你加入项目；公司知识问答和投料箱不需要项目。"}</span>
        </section>
      )}
      {hasBusinessRole(user) && <TodaySessions project={project || ""} />}{/* #1724 走查：sysadmin 无业务角色时不拉取今日场次（该接口要求业务角色；本页对 sysadmin 只显示系统例外卡） */}
      <section className="pnl todo" aria-label="待办">
        <div className="bd">
          {d.tasks.length === 0 ? <EmptyState title="现在没有待办">新的任务出现时会在这里列出。</EmptyState> : layerSections(rows).map((L) => {
            const n = L.key === "wait" && !project && !domain && !group ? counts.later : L.count;
            if (L.key === "wait") {
              if (!n) return null;
              return (
                <div key={L.key} className="tier-sec" data-layer={L.key} aria-label="以后再说">
                  {!showWait ? (
                    <div className="later"><Icon name="task" />{waitLine(L, n)}
                      <button type="button" className="u-btn ghost sm" onClick={() => { flip(); setShowWait(true); loadMore(); }}>展开</button></div>
                  ) : <>
                    <h3 className="tier"><i className="dot n" />以后再说 <span className="cnt mono">{n}</span></h3>
                    {L.groups.length ? list(L.groups.flatMap((g) => g.rows)) : more && <Loading inline />}
                  </>}
                </div>
              );
            }
            return (
              <div key={L.key} className="tier-sec" data-layer={L.key} aria-label={TIER_NAME[L.key]}>
                <h3 className="tier"><i className={`dot ${L.key === "today" ? "a" : "c"}`} />{TIER_NAME[L.key]} <span className="cnt mono">{L.count}</span></h3>
                {L.groups.length ? list(L.groups.flatMap((g) => g.rows)) : <div className="sub">这一层没有待办。</div>}
              </div>
            );
          })}
          {re.length > 0 && (
            <div className="tier-sec" data-layer="recheck" aria-label="已处理 · 等重算">
              <h3 className="tier"><i className="dot n" />已处理 · 等重算 <span className="cnt mono">{re.length}</span></h3>
              <ul className="lst tk-lst">{re.map((r) => (
                <li key={r.key} aria-label="等重算"><div className="tk off"><span className="ico"><Icon name="approve" /></span>
                  <span className="mw0"><span className="tt">{r.title}</span>
                    <span className="mt2">只重算受影响检查点的格子，变好即关卡；没变好会退回并写明原因</span></span>
                  <span className="due">重算中</span></div></li>
              ))}</ul>
            </div>
          )}
          {rest > 0 && (showWait || !counts.later) && (
            <div className="row mt12"><button type="button" className="u-btn ghost sm" disabled={more} onClick={loadMore}>加载更多（还有 {rest} 项）</button></div>
          )}
        </div>
      </section>
      </div>
      <div className="col g12 rail5">
        <WeekProgress done={counts.done} open={open} />
        {side && <NextMeetings today={isoDay(now)} />}
        <ConfirmRail tasks={inDomain} />
      </div>
      </div>}
      <div className="xs t3 row g12 mt12" aria-label="颜色图例">
        <span>颜色一色一义：</span>
        <span style={{ color: "var(--ok)" }}>绿 完成、已签</span>
        <span style={{ color: "var(--amber)" }}>琥珀 要你动手</span>
        <span style={{ color: "var(--crim)" }}>红 逾期、阻断</span>
        <span style={{ color: "var(--vio)" }}>紫 严格保护</span>
        <span style={{ color: "var(--cyan)" }}>青 推进、链接</span>
        <span>灰 等前置</span>
      </div>
      {trade && <TradeDrawer t={trade} onClose={() => setTradeId(0)} onDone={load} />}
      {askId > 0 && <AskNowDrawer id={askId} onClose={() => setAskId(0)} onDone={load} />}
      {extractId > 0 && <ExtractionDrawer id={extractId} onClose={() => setExtractId(0)} onDone={load} />}
      {interviewId > 0 && <InterviewDrawer id={interviewId} onClose={() => setInterviewId(0)} onDone={load} />}
      {spot && <SpotDrawer t={spot} onClose={() => setSpot(null)} onDone={load} onOptimistic={act} />}
      {ingest && <IngestDrawer t={ingest} onClose={() => setIngest(null)} />}
      {approve && <Drawer title={approve.kind === "early_start" ? "先行启动确认" : "知识取舍"} onClose={() => { setApprove(null); if (approved.current) load(); approved.current = false; }}>
        {approve.kind === "early_start"
          ? <EarlyStarts only={approve.project_code} onChange={() => { approved.current = true; }} />
          : <KbTradeoffs only={approve.project_code} onChange={() => { approved.current = true; }} />}
      </Drawer>}
    </div>
  );
}
