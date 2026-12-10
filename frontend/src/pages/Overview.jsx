import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, TIER } from "../api.js";
import { LoadFail, ProjectLoading, useFails } from "../components/common.jsx";
import { PageHeader, RelLink } from "../components/kit.jsx";
import ConfirmCard from "../components/ConfirmCard.jsx";
import DeliveryBrief from "../components/DeliveryBrief.jsx";
import { delivName } from "../delivNames.js";
import Drawer from "../components/Drawer.jsx";
import { precheckPending, precheckText, tradeoffText } from "../kbWritable.js";
import { can } from "../allowed.js";
import KbLine from "../components/KbLine.jsx";
import { projectTally } from "../tasks/view.js";
import { cockpitTodos, gates, mine, notifyTodos, remaining, TODOS_EVENT } from "../cockpit/view.js";
import { EmptyState } from "../components/kit.jsx";

// 项目首页（原全景，四期 A37，docs/交付链输入输出方案.md 8.1“全景三块”）：首屏只回答“在哪个关口、还差什么、卡在谁”。
// ① 顶部一行（进度环只留左栏项目卡，五期 A51）：第 N 周 · 阶段、过关口还差几件、按期 / 预警；② 关口进度线（按产品配置，点关口跳对应页）；
// ③ “过关口还差”卡片 + “待我处理”（一行一件事，带“只看我的”）。后台自动完成的事不上全景，只进健康看板（负责人 11-27）。
// 取代 A25 的行动条与泳道全景；结项移到设置页（8.3）。确认卡在右侧抽屉就地办。

const KIND = { card: ["确认卡", "c-a"], signoff: ["签署", "c-a"], cust: ["定制项", "c-a"], judge: ["判断", "c-a"], change: ["变更单", "c-a"], revision: ["修订指令", "c-a"] };

// 点关口跳哪一页：有交付件的跳该关口第一份交付件，否则回输入页
const gateTo = (base, g) => (g.outputs[0] ? `${base}/deliverables/${g.outputs[0]}` : `${base}/n2-prep`);


// 六期项目首页（docs/项目交付整体框架.md 第三节，示意 design/screens/35 ①）：工序条每个关口下挂本关口交付件的节点点，
// 左“现在要你做”前三件大卡、其余折叠，右“下一个关口 / 最近完成”。数据仍只用项目、全景与驾驶舱待办，不新增接口。
const nodesOf = (pano, col) => (pano?.nodes || []).filter((n) => n.col === col && n.type === "deliverable" && n.status !== "skip");
function dotState(g, n) {
  if (g.state === "ok" || n.status === "ok") return "ok";
  if (n.status === "blk") return "blk";
  return n.status === "cur" || n.status === "ai" ? "cur" : "todo";
}
// 待办在哪：全景节点带所在关口；其余（定制项、变更单等）记在当前关口
function whereOf(gl, t, cur) {
  const g = gl.find((x) => x.id === t.col) || cur;
  return g ? `${g.name}阶段` : "";
}

export default function Overview({ code, focus }) {
  const [p, setP] = useState(null);
  const [error, setError] = useState(null);
  const [external, setExternal] = useState(false);   // 当前接的是外部测试模型
  // 可忽略：只决定标题旁“外部测试模型”提示，取不到按内部模型显示（生产不会开外部模型）
  useEffect(() => { api.health().then((h) => setExternal(Boolean(h.llm_external))).catch(() => {}); }, []);

  const [pano, setPano] = useState(null);
  const [members, setMembers] = useState(null);
  const [kbLine, setKbLine] = useState(null);
  const [pre, setPre] = useState(null);           // 六期 A101 知识预检
  const [preMsg, setPreMsg] = useState("");
  const [preNote, setPreNote] = useState("");     // #1128 取舍卡：业务负责人决定，项目经理抄送可补充意见
  const [onlyMine, setOnlyMine] = useState(false);
  const [drawer, setDrawer] = useState(focus?.startsWith("card:") ? `drawer:${focus}` : null);   // "drawer:card:{id}"
  const navigate = useNavigate();
  const { bad, load: track } = useFails();   // 六期 A157（CX28）：取数失败在对应卡片提示重试，不当成“空”
  const loadPano = useCallback(() => { track("pano", api.panorama(code), setPano); }, [code, track]);
  const loadSide = useCallback(() => {
    track("members", api.members(code), setMembers);
    track("kbline", api.kbLine(code), setKbLine);   // 六期 A91
    track("pre", api.kbPrecheck(code), setPre);     // 六期 A101
  }, [code, track]);
  const load = useCallback(() => {
    setError(null);
    api.project(code).then(setP).catch(setError);
    loadPano();
    loadSide();
  }, [code, loadPano, loadSide]);
  useEffect(load, [load]);
  // 待我处理与左栏、四页“待你做”同一来源（五期 A75）：另取定制项、分析判断台、A73 变更单与修订指令，办完待办后重取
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
    track("cust", api.customizations(code), (r) => put("cust")(r.items));
    track("desk", api.analysisDesk(code), put("desk"));
    track("orders", api.changeOrders(code), (r) => put("orders")(r.items));   // A73
    track("revs", api.revisionInstructions(code), put("revs"));
    track("box", api.myTasks(), (r) => live && setBox(r.tasks));   // 六期 F2：本项目待办 · 逾期，与我的任务同口径
    return () => { live = false; };
  }, [code, tick, track]);
  const close = useCallback(() => setDrawer(null), []);

  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const tier = TIER[p.tier] || TIER.standard;
  const base = `/project/${encodeURIComponent(p.code)}`;
  const gl = gates(pano);
  const curGate = gl.find((g) => g.state === "cur");
  const left = remaining(p, pano);
  const tally = box ? projectTally(box, p.code) : null;
  const all = pano ? cockpitTodos({ pano, ...extra, base }) : [];
  const rows = onlyMine && pano ? mine(pano, all) : all;
  const sched = pano?.schedule?.late ? pano.schedule.reasons : [];   // 五期 A79：里程碑周次比对
  const late = left.some((r) => r.blocked) || sched.length > 0;
  const alone = members?.length === 1;
  const card = drawer?.startsWith("drawer:card:") ? p.confirmations.find((c) => `drawer:card:${c.id}` === drawer) : null;
  const doTodo = (t) => (t.target.startsWith("drawer:") ? setDrawer(t.target) : navigate(t.target));

  return (
    <>
      <PageHeader cap={`${p.code} · ${p.industry} · ${tier.label}`} title={`驾驶舱 · ${p.service}`}>
        <span className={`chip ${p.tier === "strict" ? "c-v" : "c-c"}`}>{p.tier === "strict" ? "资料不出场" : (external ? "当前为外部测试模型 · 只用虚拟数据" : "模型在公司内部")}</span>
      </PageHeader>
      {error && <div className="err">{error.message}</div>}
      {bad.pano && <LoadFail what="关口与待办全景" onRetry={loadPano} />}
      {(bad.cust || bad.desk || bad.orders || bad.revs) && <LoadFail what="待我处理的事项" onRetry={() => setTick((t) => t + 1)} />}
      {(bad.members || bad.kbline || bad.pre) && <LoadFail what="成员与知识预检" onRetry={loadSide} />}

      <section className="pnl hero" aria-label="项目进度">
        <div className="f1 mw0">
          <div className="hero-t">第 {p.week} 周 · {p.phase_name}阶段</div>
          {alone   // 新项目只有项目经理一人时先提示加成员（负责人 2026-11-26）
            ? <div><RelLink to={`${base}/settings`}>先添加项目成员，去交付设置勾选同事</RelLink></div>
            : <div className="sub">{curGate
              ? <>过关口 {curGate.n}「{curGate.name}」还差 <b style={{ color: "var(--amber)" }}>{left.length} 件事</b> · 下一个里程碑：{p.next_milestone}</>
              : "关口已全部通过"}</div>}
          {kbLine && (
            <div className="sub" aria-label="知识与客户资料">
              <KbLine line={kbLine} />
              {precheckText(pre) && <> · <span title={pre.need_by_note}>{precheckText(pre)}</span></>}
              {precheckPending(pre) && (
                <> <button type="button" className="btn sm" title="把本项目的知识缺口按需要日期推入知识健康导入计划（项目经理）"
                  onClick={() => { setPreMsg(""); api.kbPrecheckFill(code).then(setPre).catch((e) => setPreMsg(e.message || "生成补齐失败")); }}>生成补齐</button></>
              )}
              {pre?.defined && <> · <Link to={pre.intake_link} title="有一句经验或资料，去投料箱（勿写客户原文）">去投料箱</Link></>}
              {preMsg && <span className="err"> {preMsg}</span>}
            </div>
          )}
          {pre?.tradeoff && pre.decision?.state === "pending" && (
            <div className="sub" role="group" aria-label="知识取舍" title={pre.tradeoff.note}>
              <span style={{ color: pre.tradeoff.late ? "var(--crim)" : "var(--amber)" }}>{tradeoffText(pre)}</span>
              {" · "}{pre.tradeoff.question}
              {can(pre.decision, "decide") ? pre.tradeoff.options.map((o) => (
                <button key={o.key} type="button" className="btn sm ml6" title={o.hint}
                  onClick={() => {
                    setPreMsg("");
                    api.kbTradeoffDecide(code, o.key).then(() => api.kbPrecheck(code)).then(setPre)
                      .catch((e) => setPreMsg(e.message || "决定失败"));
                  }}>{o.label}</button>
              )) : <span className="ml6">（由业务负责人决定，已抄送项目经理）</span>}
              {(pre.decision.notes || []).map((n, i) => <div key={i}>项目经理 {n.by} 补充：{n.text}</div>)}
              {can(pre.decision, "note") && (
                <div className="row">
                  <input className="inp" aria-label="补充意见" maxLength={200} value={preNote} placeholder="补充一句意见给业务负责人（勿写客户原文）"
                    onChange={(e) => setPreNote(e.target.value)} />
                  <button type="button" className="btn sm" disabled={!preNote.trim()}
                    onClick={() => {
                      setPreMsg("");
                      api.kbTradeoffNote(code, preNote.trim()).then(() => { setPreNote(""); return api.kbPrecheck(code); }).then(setPre)
                        .catch((e) => setPreMsg(e.message || "补充意见失败"));
                    }}>补充意见</button>
                </div>
              )}
            </div>
          )}
          {pre?.decision?.state === "decided" && (
            <div className="sub" aria-label="知识取舍">知识取舍：业务负责人 {pre.decision.by} 已决定「{pre.decision.choice_name}」</div>
          )}
        </div>
        <span className={`chip ${late ? "c-a" : "c-g"}`} title={sched.join("；") || undefined}>● {late ? "预警" : "按期"}</span>
      </section>

      <section className="pnl pad" aria-label="工序条">
        <div className="proc" style={{ "--n": gl.length }}>
          {gl.map((g) => (
            <Link key={g.id} to={gateTo(base, g)} className="seg" data-state={g.state || "todo"} aria-current={g.state === "cur" ? "step" : undefined}>
              <b>{g.name}</b>
              <span className="pds">
                {nodesOf(pano, g.id).map((n) => <i key={n.id} className="pd" title={n.title} data-st={dotState(g, n)} />)}
              </span>
            </Link>
          ))}
        </div>
      </section>

      <div className="home">
        <section aria-label="现在要你做">
          <div className="sb">
            <h2 className="h2">现在要你做 <span className="mono">{rows.length}</span></h2>
            {tally && (   // 六期 F2（拍板 10、P09/P10）：跳我的任务并只看本项目
              <Link to={`/my-tasks?project=${encodeURIComponent(p.code)}`} aria-label="本项目待办">
                本项目待办 <b className="mono">{tally.n}</b> · 逾期{" "}
                <b className="mono" style={tally.overdue ? { color: "var(--crim)" } : undefined}>{tally.overdue}</b> →
              </Link>
            )}
            <span className="row g4">
              {[[false, "全部"], [true, "只看我的"]].map(([v, t]) => (
                <button key={t} type="button" className="btn sm" aria-pressed={onlyMine === v} onClick={() => setOnlyMine(v)}
                  style={onlyMine === v ? { background: "var(--s3)", color: "var(--tx)" } : undefined}>{t}</button>
              ))}
            </span>
          </div>
          <ol className="lst big">
            {rows.slice(0, 3).map((t, i) => (
              <li key={t.id} className="todo" style={{ "--i": i }}>
                <div className="f1 mw0">
                  <span className={`chip ${KIND[t.type]?.[1] || "c-n"}`}>{t.card_type || KIND[t.type]?.[0] || "待办"}</span> <b>{t.title}</b>
                  <div className="sub">{whereOf(gl, t, curGate)}{t.impact > 0 ? ` · 卡住下游 ${t.impact} 项` : ""}</div>
                </div>
                <button type="button" className={i === 0 ? "btnp" : "btn sm"} onClick={() => doTodo(t)}>去处理</button>
              </li>
            ))}
            {rows.length === 0 && <li className="sub">没有待你处理的事项</li>}
          </ol>
          {rows.length > 3 && (
            <details className="more">
              <summary className="sub">其余 {rows.length - 3} 件</summary>
              <ol className="lst g6">
                {rows.slice(3).map((t, i) => (
                  <li key={t.id} className="todo" style={{ "--i": i }}>
                    <span className={`chip ${KIND[t.type]?.[1] || "c-n"}`}>{t.card_type || KIND[t.type]?.[0] || "待办"}</span>
                    <b style={{ flex: 1, fontWeight: 400 }}>{t.title}</b>
                    <button type="button" className="btn sm" onClick={() => doTodo(t)}>去处理</button>
                  </li>
                ))}
              </ol>
            </details>
          )}
        </section>

        <aside className="home-side">
          {curGate && (
            <section className="pnl pad" aria-label="下一个关口">
              <div className="cap">下一个关口</div>
              <div className="hero-t fs3">关口 {curGate.n} · {curGate.name}</div>
              <div className="sub">{left.length ? `还差 ${left.length} 件` : "要人做的事都已办完，等待过关"} · 下一个里程碑：{p.next_milestone}</div>
              <ul className="lst g4 mt8">
                {left.map((r) => (
                  <li key={r.id} className={focus === r.id ? "flash" : undefined} data-node={r.id}>
                    <Link to={r.target}>{r.title}</Link> <span className={`chip ${r.blocked ? "c-r" : "c-n"}`}>{r.note}</span>
                    <span className="sub"> 卡在：{r.who}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          <section className="pnl pad" aria-label="最近完成">
            <div className="cap">最近完成</div>
            <ul className="lst g4 mt6">
              {gl.filter((g) => g.state === "ok").map((g) => <li key={g.id} className="sub">✓ {g.name}关口已过</li>)}
              {(p.deliverables || []).filter((d) => d.status === "signed").map((d) => <li key={d.code} className="sub">✓ {delivName(d.code, d.title)} 已签署</li>)}
              {!gl.some((g) => g.state === "ok") && !(p.deliverables || []).some((d) => d.status === "signed") && <li><EmptyState title="还没有完成的关口或交付件">去“我的任务”处理当前关口的待办。</EmptyState></li>}
            </ul>
          </section>
        </aside>
      </div>

      <DeliveryBrief code={p.code} />{/* 六期 A171：⑧ 交付管理三页签摘要，只读，维护在交付管理页 */}

      {card && (
        <Drawer title="确认卡" onClose={close} more={{ to: `${base}/n3-facts`, label: "查看全部待确认" }}>
          <ul className="lst"><ConfirmCard c={card} onDone={() => { close(); load(); notifyTodos(); }} /></ul>
        </Drawer>
      )}
    </>
  );
}

