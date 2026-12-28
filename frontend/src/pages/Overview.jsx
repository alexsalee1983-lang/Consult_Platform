import { useCallback, useEffect, useState } from "react";
import { Link, useLocation } from "react-router";
import { api } from "../api.js";
import { LoadFail, ProjectLoading, useFails } from "../components/common.jsx";
import { PageHeader, RelLink } from "../components/kit.jsx";
import ConfirmCard from "../components/ConfirmCard.jsx";
import DeliveryBrief from "../components/DeliveryBrief.jsx";
import GateCard from "../components/GateCard.jsx";
import { delivName } from "../delivNames.js";
import Drawer from "../components/Drawer.jsx";
import { precheckText, tradeoffText } from "../kbWritable.js";
import KbLine from "../components/KbLine.jsx";
import PlanAdjust from "../components/PlanAdjust.jsx";
import TodaySessions from "../components/TodaySessions.jsx";
import Timeline from "../components/Timeline.jsx";
import { LIGHT_NAME, Legend, Radar, Ring } from "../components/charts.jsx";
import { projectTally } from "../tasks/view.js";
import { cockpitTodos, gates, notifyTodos, remaining, TODOS_EVENT } from "../cockpit/view.js";
import { delivTo, LIGHTS, nodesOf, stepLights, worst } from "../cockpit/navTree.js";
import { currentNode, daysTo, delivLamp, delivParts, findingParts, mmdd, nodeDates, scopeOf, topFindings } from "../cockpit/home.js";
import { bjToday } from "../localDate.js";
import { fromState } from "../fromBack.js";
import { liveDelivs } from "../delivery.js";
import PageTodo from "../components/PageTodo.jsx";
import { SampleEntry } from "../components/SampleView.jsx";

// issue 2002（60-v10 驾驶舱 .trio）：录入 / 审阅 / 签字或客户确认三栏——项目成员按项目角色分，签字人取客户关键人里的授权书签字人
export function trioOf(members, persons) {
  const nm = (m) => m.display_name || m.username;
  const ms = members || [];
  return [
    ["录入", ms.filter((m) => m.project_role !== "manager").map(nm), "顾问 · 现场记录、起草"],
    ["审阅", ms.filter((m) => m.project_role === "manager").map(nm), "项目经理 · 复核"],
    ["签字或客户确认", (persons || []).filter((k) => k.signer).map((k) => k.name), "授权书签字人 · 客户确认在关口会"],
  ];
}

// 驾驶舱（issue 1223，设计基线 54-v4 P.home，负责人 12-11“请所有都按照54演示v4的规划来”）：首页只回答四件事——到哪了、现在做什么、
// 健康不健康、在等谁。顶部一行“本项目待办 N · 逾期 M →”（待办只在“我的任务”处理，驾驶舱不列待办，54-v4 规则 7）；
// ① 进度 = 唯一一条会议轴（节点带会议日期，点节点直达；“调整会议”去交付管理 › 计划）；② 当前节点与会前待办完成度；③ 五维健康雷达；
// ④ 关键发现（差距判定分布 + 前三条）；⑤ 在等谁（等客户 / 等我们）；⑥ 团队与客户关键人（只读）；⑦ 交付件状态；⑧ 交付管理摘要。
// 数据全用已有接口（项目、全景、主计划、/health 五灯、差距判定、成员、客户关键人）。确认卡深链（?focus=card:N）仍在右侧抽屉就地办。

const LNAME = Object.fromEntries(LIGHTS);
const Lamp = ({ l }) => <i className={`l l-${l}`} role="img" aria-label={LNAME[l] || LIGHT_NAME[l]} title={LNAME[l] || LIGHT_NAME[l]} />;
const STEP_TXT = { ok: "完成", b: "进行中", y: "等我", r: "有逾期", g: "未就绪", x: "本项目不做" };
const EVID = ["自述", "资料", "抽样"];
// issue 1803（附录 F.2，AC-home-02）：新项目首次进入的“看示例（BANK-A）”——纯前端静态虚拟数据，只读、不调后端、不进任何真实计数
const SAMPLE_HOME = {
  now: "调研 · 第 3 周 / 共 12 周 · 当前节点：现场调研",
  deliv: [["调研计划", "已签署"], ["调研包", "待签署"], ["差距分析报告", "起草中"]],
  find: ["ORG.02 安全组织职责未书面化（差距）", "RSK.01 风险评估周期与制度不一致（待核实）", "OPS.01 日志留存未覆盖核心系统（差距）"],
  wait: ["等客户：信息科技部补交资料 2 份", "等我们：差距分析报告第 2 章初稿"],
};
function SampleHome() {
  const blk = (t, xs) => <div><b>{t}</b><ul className="lst">{xs.map((x) => <li key={x} className="sub">{x}</li>)}</ul></div>;
  return (
    <>
      <div>{SAMPLE_HOME.now}</div>
      {blk("交付件状态", SAMPLE_HOME.deliv.map(([n, s]) => `${n} · ${s}`))}
      {blk("关键发现（前三）", SAMPLE_HOME.find)}
      {blk("在等谁", SAMPLE_HOME.wait)}
    </>
  );
}

export default function Overview({ code, focus }) {
  const { pathname, search } = useLocation();
  const back = (to) => fromState(to, pathname + search);   // issue 2365（总成 2.12 ③）：驾驶舱只读引用，跳源页一律带回跳
  const [p, setP] = useState(null);
  const [error, setError] = useState(null);
  const [external, setExternal] = useState(false);   // 当前接的是外部测试模型
  // 可忽略：只决定标题旁“外部测试模型”提示，取不到按内部模型显示（生产不会开外部模型）
  useEffect(() => { api.health().then((h) => setExternal(Boolean(h.llm_external))).catch(() => {}); }, []);   // 可忽略：见上一行

  const [pano, setPano] = useState(null);
  const [members, setMembers] = useState(null);
  const [kbLine, setKbLine] = useState(null);
  const [pre, setPre] = useState(null);           // 六期 A101 知识预检
  const [side, setSide] = useState({});           // pm 主计划、health 五灯、gj 差距判定、kp 客户关键人
  const [drawer, setDrawer] = useState(focus?.startsWith("card:") ? `drawer:${focus}` : null);   // "drawer:card:{id}"
  const { bad, load: track } = useFails();   // 六期 A157（CX28）：取数失败在对应卡片提示重试，不当成“空”
  const loadPano = useCallback(() => { track("pano", () => api.panorama(code), setPano); }, [code, track]);
  const loadSide = useCallback(() => {
    const put = (k) => (v) => setSide((o) => ({ ...o, [k]: v }));
    track("members", () => api.members(code), setMembers);
    track("kbline", () => api.kbLine(code), setKbLine);   // 六期 A91
    track("pre", () => api.kbPrecheck(code), setPre);     // 六期 A101
    track("pm", () => api.pm(code), put("pm"));
    track("health", () => api.projectHealth(code), put("health"));
    track("gj", () => api.gapJudgement(code, true), put("gj"));
    track("kp", () => api.keyPersons(code), put("kp"));
  }, [code, track]);
  const load = useCallback(() => {
    setError(null);
    Promise.resolve(api.cockpit(code)).catch(() => {});   // 可忽略：只预取（api.cockpit 不返回 Promise，同步包一层，不推迟发出），失败由下面各段取数处理（issue 1952）；issue 1462：首屏一次取齐（左栏已发过则共用），下面各段取数共用它
    api.project(code).then(setP).catch(setError);
    loadPano();
    loadSide();
  }, [code, loadPano, loadSide]);
  useEffect(load, [load]);
  // 工序灯与左栏同源（五期 A75）：另取定制项、分析判断台、变更单与修订指令，办完待办后重取
  const [extra, setExtra] = useState({});
  const [tick, setTick] = useState(0);
  const [box, setBox] = useState(null);
  useEffect(() => {
    const f = () => setTick((t) => t + 1);
    window.addEventListener(TODOS_EVENT, f);
    return () => window.removeEventListener(TODOS_EVENT, f);
  }, []);
  useEffect(() => {
    let live = true;
    const put = (k) => (v) => live && setExtra((o) => ({ ...o, [k]: v }));
    track("cust", () => api.customizations(code), (r) => put("cust")(r.items));
    track("desk", () => api.analysisDesk(code), put("desk"));
    track("orders", () => api.changeOrders(code), (r) => put("orders")(r.items));   // A73
    track("revs", () => api.revisionInstructions(code), put("revs"));
    track("box", () => api.myTasks({ brief: true }), (r) => { if (live) { setBox(r.tasks); put("tasks")(r.tasks); } });   // 六期 F2：本项目待办 · 逾期，与我的任务同口径
    return () => { live = false; };
  }, [code, tick, track]);
  const close = useCallback(() => setDrawer(null), []);

  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const base = `/project/${encodeURIComponent(p.code)}`;
  const depth = p.depth;
  const nodes = nodesOf(depth);
  const gl = gates(pano);
  const curGate = gl.find((g) => g.state === "cur");
  const left = remaining(p, pano);
  const tally = box ? projectTally(box, p.code) : null;
  const items = pano ? cockpitTodos({ pano, ...extra, code: p.code, base }) : [];
  const lights = stepLights(p, pano, items, depth);
  const plan = side.pm?.plan;
  const dates = nodeDates(plan, depth);
  const now = plan?.today || bjToday();
  const cur = currentNode(p, depth);
  const curNode = nodes.find(([id]) => id === cur) || nodes[0];
  const curDate = dates[cur];
  const sched = [...(pano?.schedule?.late ? pano.schedule.reasons : []), ...(plan?.late ? ["主计划里程碑顺延"] : [])];   // 五期 A79
  const late = left.some((r) => r.blocked) || sched.length > 0;
  const alone = members?.length === 1;
  const card = drawer?.startsWith("drawer:card:") ? p.confirmations.find((c) => `drawer:card:${c.id}` === drawer) : null;
  // 会前待办完成度：当前关口要人做的事（交付件 + 客户资料）里已办完的件数
  const colDel = (pano?.nodes || []).filter((n) => n.col === pano?.current && n.type === "deliverable" && n.status !== "skip");
  const ev = (pano?.nodes || []).find((n) => n.col === pano?.current && n.id === "client:evidence");
  const total = colDel.length + (ev ? 1 : 0);
  const ready = Math.max(total - left.length, 0);
  const hl = side.health;
  const waitOf = (g) => hl?.issues?.find((x) => x.group === g)?.items || [];
  const fparts = findingParts(side.gj);
  const ftop = topFindings(side.gj);
  const ds = liveDelivs(p);
  const dparts = delivParts(ds);
  const scope = scopeOf(depth);
  const persons = (side.kp?.persons || []).filter((k) => k.status !== "left");
  const linkOf = (l) => (l === "kb" ? "/kb/health" : `${base}/${l}`);

  return (
    <>
      <PageHeader cap={`${p.code} · ${p.service} · ${p.industry} · ${scope.name} · ${p.tier === "strict" ? "严格保护" : "标准保护"}`} title="驾驶舱"
        desc="首页只回答四件事：到哪了、现在做什么、健康不健康、在等谁">
        <span className={`u-chip ${p.tier === "strict" ? "c-v" : "c-c"}`}>{p.tier === "strict" ? "资料不出场" : (external ? "当前为外部测试模型 · 只用虚拟数据" : "模型在公司内部")}</span>
        <button type="button" className="u-btn sm" onClick={() => setDrawer("timeline")}>动态时间线</button>
        <button type="button" className="u-btn sm" title="浅色版打印（A200）" onClick={() => window.print()}>打印预览</button>
      </PageHeader>
      {error && <div className="err">{error.message}</div>}
      {bad.pano && <LoadFail what="工序与关口" onRetry={loadPano} />}
      {(bad.members || bad.kbline || bad.pre || bad.pm || bad.health || bad.gj || bad.kp) && <LoadFail what="驾驶舱部分区块" onRetry={loadSide} />}

      {/* issue 2002（60-v10 .trio）：谁录入、谁审阅、谁签字或客户确认 */}
      <div className="trio mt8" aria-label="录入审阅签字">
        {trioOf(members, side.kp?.persons?.filter((k) => k.status !== "left")).map(([cap, names, note], i) => (
          <div key={cap}><span className="cap">{cap}</span><b>{names.length ? names.join("、") : ((i < 2 ? members : side.kp) ? "未登记" : "…")}</b><div className="sub">{note}</div></div>
        ))}
      </div>
      {/* issue 2002（60-v10 .oneline）：知识 / 客户资料 / 本项目待办 一行。驾驶舱不列待办，只给数，跳“我的任务”并只看本项目（54-v4 规则 7，六期 F2） */}
      <div className="oneline mt8" aria-label="知识与客户资料">
        {kbLine ? <KbLine line={kbLine} /> : <span className="sub">知识与客户资料…</span>}
        {precheckText(pre) && <span className="sub" title={pre.need_by_note}>{precheckText(pre)}</span>}
        <RelLink to={`${base}/p0-facts?view=kb`}>知识准备度</RelLink>{/* issue 2033（60-v10 .oneline）：知识准备度在项目全景 */}
        <RelLink to={`${base}/n2-run?tab=collect`}>回收台账</RelLink>
        <span className="sep">|</span>
        <Link className="ck-todo" to={`/my-tasks?project=${encodeURIComponent(p.code)}`} state={back("/my-tasks")} aria-label="本项目待办">
          本项目待办 <b className="mono">{tally ? tally.n : "…"}</b> · 逾期{" "}
          <b className={`mono${tally?.overdue ? " tx-r" : ""}`}>{tally ? tally.overdue : "…"}</b> →</Link>
      </div>
      <PageTodo code={p.code} />{/* 六期 A247（总成 2.10）：第二层“待你处理”，本项目全部、与左栏驾驶舱角标同数 */}
      {alone && <div className="sub mt6"><RelLink to={`${base}/settings`}>先添加项目成员，去交付设置勾选同事</RelLink></div>}
      {!ds.length && <div className="row g8 mt6"><span className="sub">新项目：先排定交付件，驾驶舱随工序推进自动填满。</span>
        <SampleEntry what="驾驶舱"><SampleHome /></SampleEntry></div>}

      {/* 档位对照条（54-v4 TIERBAR）：本档位做什么、不做什么，证据强度 */}
      <section className="pnl pad mt8" aria-label="档位对照">
        <div className="row g8"><b>本档位做什么、不做什么</b><span className="u-chip c-n">{scope.name}</span><span className="f1" />
          <span className="sub">证据强度</span>
          {EVID.map((x, i) => <span key={x} className={`u-chip ${i < scope.ev ? "c-c" : "c-n"}`}>{x}</span>)}</div>
        <div className="ck2 mt6">
          <div className="sub"><span className="cap">做</span><br />{scope.yes}</div>
          <div className="sub"><span className="cap">不做</span><br />{scope.no}</div>
        </div>
        <div className="sub mt6">任何档位都只做差距分析、符合性初判和整改建议，不出具测评、密评或认证结论。</div>
      </section>

      <section className="pnl pad mt8" aria-label="进度">
        <div className="row g8"><b>① 进度</b>
          <span className="sub">第 {plan?.week ?? p.week}{p.total_weeks ? ` / ${p.total_weeks}` : ""} 周 · 今天 {mmdd(now)}</span>
          <span className={`u-chip ${late ? "c-a" : "c-g"}`} title={sched.join("；") || undefined}>● {late ? "预警" : "按期"}</span>
          <span className="f1" />
          <Link className="u-btn sm" to={`${base}/plan`} state={back(`${base}/plan`)}>调整会议（合并、跳过、加会）</Link>
        </div>
        <div className="tl6 mt8">
          {nodes.map(([id, name, kids]) => {
            const w = worst(kids.map(([s]) => lights[s]));
            const on = id === cur;
            return (
              <Link key={id} to={`${base}/${kids[0][0]}`} state={back(`${base}/${kids[0][0]}`)} data-node={id} data-light={w} aria-current={on ? "step" : undefined}
                className={on ? "on" : undefined}>
                <b>{name}</b>{on && <> <span className="u-chip c-n">当前</span></>}
                <div className="sub mono">{mmdd(dates[id]) || "未排期"}</div>
                <div className="sub">{STEP_TXT[w]}</div>
              </Link>
            );
          })}
        </div>
        <div className="sub mt6">灯随页面状态；点节点直达。会议日期、延期天数都从“计划”来，这里不另维护</div>
      </section>

      <TodaySessions project={p.code} />{/* 六期 E7：今日场次进调研助手 */}

      {/* 六期 A217：进度泳道（基线虚影）与调整计划四步向导，计划层延期唯一入口 */}
      <PlanAdjust code={p.code} />

      <section className="pnl pad mt8" aria-label="当前节点">
        <div className="row g8"><b>② 当前：{curNode[1]} · 会前准备</b>
          {curDate && <span className="u-chip c-a">{mmdd(curDate)} · {daysTo(curDate, now) >= 0 ? `还有 ${daysTo(curDate, now)} 天` : `已过 ${-daysTo(curDate, now)} 天`}</span>}
          <span className="f1" />
          {total > 0 && <span className="sub">会前待办完成度 <b className="mono">{ready} / {total}</b></span>}
          <RelLink to={`${base}/${curNode[2][0][0]}`}>进入节点</RelLink>
        </div>
        {total > 0 && <svg className="bar mt6" viewBox="0 0 100 4" preserveAspectRatio="none" aria-hidden="true"><rect className="fill-c" width={Math.round((ready / total) * 100)} height="4" /></svg>}
        <ul className="lst g4 mt8">
          {left.map((r) => (
            <li key={r.id} className={focus === r.id ? "flash" : undefined} data-node={r.id}>
              <Link to={r.target}>{r.id.startsWith("deliv:") ? delivName(r.id.slice(6)) : r.title}</Link> <span className={`u-chip ${r.blocked ? "c-r" : "c-n"}`}>{r.note}</span>
              <span className="sub"> 卡在：{r.who}</span>
            </li>
          ))}
          {pano && !left.length && <li className="sub">{curGate ? "要人做的事都已办完，等待过关" : "关口已全部通过"}</li>}
        </ul>
        {/* 六期 #1147：预检与“是否等补齐”取舍卡在 立项 › 预检，驾驶舱只留摘要 */}
        {pre?.defined && (
          <div className="sub" aria-label="知识取舍">
            {pre.tradeoff && pre.decision?.state === "pending" && <span className={pre.tradeoff.late ? "tx-r" : "tx-a"}>{tradeoffText(pre)} · 是否等补齐待业务负责人决定 </span>}
            {pre.decision?.state === "decided" && <>知识取舍：业务负责人 {pre.decision.by} 已决定「{pre.decision.choice_name}」 </>}
            <RelLink to={`${base}/p0-facts?view=kb`}>项目全景 › 知识准备度</RelLink>
          </div>
        )}
      </section>

      <GateCard code={p.code} />{/* issue 1801：关口卡“看条件 / 放行 / 登记变更”只给入口（附录 C，负责人 12-20 选 A） */}

      <section className="pnl pad mt8" aria-label="项目健康">
        <div className="row g8"><b>③ 项目健康</b><span className="f1" />
          <span className="sub">平台按规则自动打分（0～100），低于 60 为红；点任一维度看原因</span></div>
        {hl ? (
          <div className="ck-hl mt6">
            <Radar items={hl.lights} label={`五维健康：${hl.lights.map((x) => `${x.axis}${LIGHT_NAME[x.light]}`).join("、")}`} />
            <ul className="lst g4">
              {hl.lights.map((x) => (
                <li key={x.axis}><Link to={linkOf(x.link)} className="row g8">
                  <Lamp l={x.light} /><b>{x.axis}</b><span className={`mono lt-${x.light}`}>{x.score}</span>
                  <span className="sub">{x.why}</span></Link></li>
              ))}
            </ul>
          </div>
        ) : !bad.health && <div className="sub">正在计算…</div>}
        {hl?.rule_version && <div className="sub mt6" aria-label="阈值来源">{/* #1536：页脚记规则集版本 */}
          阈值按规则集 {hl.rule_version}（设置 › 规则与阈值 › 交付规则，改值经负责人审批）</div>}
      </section>

      <div className="ck2 mt8">
        <section className="pnl pad" aria-label="关键发现">
          <div className="row g8"><b>④ 关键发现（随时能讲的三句话）</b><span className="f1" /><span className="u-chip c-n">差距分析初判</span></div>
          {fparts.length > 0 && (
            <div className="row g8 mt6">
              <Ring parts={fparts} center={fparts.reduce((s, x) => s + x.value, 0)} label="判定分布" />
              <div><Legend parts={fparts} /><div className="sub">差距项 {fparts.filter((x) => x.label !== "符合").reduce((s, x) => s + x.value, 0)} = 部分符合 + 不符合</div></div>
            </div>
          )}
          <ul className="lst g4 mt6">
            {ftop.map((f) => (
              <li key={f.fid}><Lamp l={f.risk_level === "高" ? "r" : "y"} /> {f.domain ? `${f.domain}：` : ""}{f.gap}{f.risk_level ? `（${f.risk_level}）` : ""}</li>
            ))}
            {side.gj && !ftop.length && <li className="sub">还没有差距项；差距判定出来后自动取前三。</li>}
          </ul>
          <div className="sub mt6">从差距判定自动取前三，随判定更新；不是测评或认证结论</div>
          <RelLink to={`${base}/n3-report`}>差距分析报告</RelLink>
        </section>

        <section className="pnl pad" aria-label="在等谁">
          <div className="row g8"><b>⑤ 在等谁</b><span className="f1" /><RelLink to={`${base}/settings`}>维护相关人</RelLink></div>
          <div className="ck2 mt6">
            {[["客户", "等客户"], ["我方", "等我们（对客户的承诺）"]].map(([g, t]) => (
              <div key={g} aria-label={t}>
                <div className="cap">{t}</div>
                <ul className="lst g4">
                  {waitOf(g).map((x, i) => <li key={i}><Link to={linkOf(x.link)}><Lamp l={x.light} /> {x.text}</Link></li>)}
                  {hl && !waitOf(g).length && <li className="sub">暂无</li>}
                </ul>
              </div>
            ))}
          </div>
        </section>

        <section className="pnl pad" aria-label="客户关键人">{/* issue 1332：54-v4 ⑥ 只放客户关键人表格；我方团队在交付设置 › 团队与转交 */}
          <div className="row g8"><b>⑥ 客户关键人</b><span className="u-chip c-n">只读</span></div>
          {persons.length > 0 && (
            <div className="mt6"><div className="tbl-wrap">
              <table className="tbl">
                <thead><tr><th>角色</th><th>姓名</th><th>作用</th><th>态度 / 关注</th><th>上次接触</th></tr></thead>
                <tbody>{persons.map((k) => (
                  <tr key={k.id}><td>{k.role}</td><td>{k.name}</td><td>{k.signer ? "授权书签字人" : "—"}</td>
                    <td>{k.attitude || "—"}</td><td>{k.last_contact || "—"}</td></tr>
                ))}</tbody>
              </table>
            </div></div>
          )}
          {side.kp && !persons.length && <div className="sub mt6">还没有登记</div>}
          <RelLink to={`${base}/settings?tab=team`}>客户通讯录（维护）</RelLink>
        </section>

        <section className="pnl pad" aria-label="交付件状态">
          <b>⑦ 交付件状态</b>
          {ds.length > 0 ? (
            <div className="row g8 mt6">
              <Ring parts={dparts} center={`${ds.filter((d) => d.status === "signed").length}/${ds.length}`} label="交付件状态" />
              <div className="mw0">
                <Legend parts={dparts} />
                <div className="sub mt6">{ds.map((d) => (
                  <Link key={d.code} to={delivTo(p.code, d.code)} state={back(delivTo(p.code, d.code))} className="ck-dl"><Lamp l={delivLamp(d.status)} /> {delivName(d.code, d.title)}</Link>
                ))}</div>
              </div>
            </div>
          ) : <div className="sub mt6">本项目还没有交付件</div>}
          <RelLink to={`${base}/docs`}>交付件总表</RelLink>
        </section>
      </div>

      <div className="ck2 mt8">
        <DeliveryBrief code={p.code} depth={depth} />
        {/* issue 2033（60-v10 驾驶舱 › 团队）：我方团队只读摘要，维护在 交付设置 › 团队与转交 */}
        <section className="pnl pad" aria-label="团队">
          <div className="row g8"><h3 className="h2">团队</h3><span className="sub">只读摘要</span><span className="f1" /><RelLink to={`${base}/settings?tab=team`}>维护</RelLink></div>
          {members?.length > 0 ? (
            <div className="mt6"><div className="tbl-wrap">
              <table className="tbl"><tbody>{members.map((m) => (
                <tr key={m.username}><td>{m.display_name || m.username}</td><td className="sub">{m.project_role === "manager" ? "项目经理" : "顾问"}</td></tr>))}</tbody></table>
            </div></div>
          ) : members && <div className="sub mt6">还没有项目成员</div>}
        </section>
      </div>{/* 六期 A171：⑧ 交付管理三页签摘要，只读，维护在交付管理页 */}

      {drawer === "timeline" && (
        <Drawer title="动态时间线" onClose={close}><Timeline code={p.code} title="项目动态" eager /></Drawer>
      )}
      {card && (
        <Drawer title="确认卡" onClose={close} more={{ to: `${base}/n3-report?part=facts`, label: "查看全部待确认" }}>
          <ul className="lst"><ConfirmCard c={card} onDone={() => { close(); load(); notifyTodos(); }} /></ul>
        </Drawer>
      )}
    </>
  );
}
