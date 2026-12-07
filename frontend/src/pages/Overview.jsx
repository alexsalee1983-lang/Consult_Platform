import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, TIER } from "../api.js";
import { Loading, TopBar } from "../components/common.jsx";
import ConfirmCard from "../components/ConfirmCard.jsx";
import Drawer from "../components/Drawer.jsx";
import { kbLineLink, kbLineText, precheckPending, precheckText } from "../kbWritable.js";
import { cockpitTodos, emitHl, gates, mine, notifyTodos, remaining, TODOS_EVENT } from "../cockpit/view.js";
import { flowNodes, label, MANAGEMENT, MATERIALS, MEETINGS, nextMeetingNode, nodeHref, STAGES, stageStates, STATE } from "../delivery/flow.js";

// 项目首页（原全景，四期 A37，docs/交付链输入输出方案.md 8.1“全景三块”）：首屏只回答“在哪个关口、还差什么、卡在谁”。
// ① 顶部一行（进度环只留左栏项目卡，五期 A51）：第 N 周 · 阶段、过关口还差几件、按期 / 预警；② 关口进度线（按产品配置，点关口跳对应页）；
// ③ “过关口还差”卡片 + “待我处理”（一行一件事，带“只看我的”）。后台自动完成的事不上全景，只进健康看板（负责人 11-27）。
// 取代 A25 的行动条与泳道全景；结项移到设置页（8.3）。确认卡在右侧抽屉就地办。

const KIND = { card: ["确认卡", "c-a"], signoff: ["签署", "c-v"], cust: ["定制项", "c-a"], judge: ["判断", "c-a"], change: ["变更单", "c-a"], revision: ["修订指令", "c-a"] };

// 六期项目首页（示意 35）→ 六期 A99 交付工序骨架（docs/项目交付整体框架.md 第六节第一级，示意 36、39）：
// 工序条 6 阶段 21 节点（节点编号 + 中文名、状态点 + 文字，会议节点紫色描边，上游改动标“需更新”，悬停看变化摘要），
// 左“现在要你做”前三件大卡、其余折叠，右“下一个客户会议 / 下一个关口 / 最近完成”，顶部一行带知识与资料。
// 页头右上“项目资料”“项目管理”两个菜单：原输入 / 需求 / 分析 / 输出四页降到这里。数据只用已有接口，不新增接口。

// 页头菜单：一组链接，收在 details 里
function HeadMenu({ name, base, links }) {
  return (
    <details className="pmenu">
      <summary className="btn sm">{name} ▾</summary>
      <ul aria-label={name}>
        {links.map(([to, t]) => <li key={t}><Link to={`${base}/${to}`}>{t}</Link></li>)}
      </ul>
    </details>
  );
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
  useEffect(() => { api.health().then((h) => setExternal(Boolean(h.llm_external))).catch(() => {}); }, []);

  const [pano, setPano] = useState(null);
  const [members, setMembers] = useState(null);
  const [kbLine, setKbLine] = useState(null);
  const [pre, setPre] = useState(null);           // 六期 A101 知识预检
  const [preMsg, setPreMsg] = useState("");
  const [onlyMine, setOnlyMine] = useState(false);
  const [needs, setNeeds] = useState({});         // 六期 A99：定制项 needs_update → 节点“需更新”
  const [drawer, setDrawer] = useState(focus?.startsWith("card:") ? `drawer:${focus}` : null);   // "drawer:card:{id}"
  const navigate = useNavigate();
  const load = useCallback(() => {
    setError(null);
    api.project(code).then(setP).catch(setError);
    api.panorama(code).then(setPano).catch(() => setPano(null));
    api.members(code).then(setMembers).catch(() => setMembers(null));
    api.kbLine(code).then(setKbLine).catch(() => setKbLine(null));   // 六期 A91
    api.kbPrecheck(code).then(setPre).catch(() => setPre(null));     // 六期 A101
  }, [code]);
  useEffect(load, [load]);
  // 待我处理与左栏、四页“待你做”同一来源（五期 A75）：另取定制项、分析判断台、A73 变更单与修订指令，办完待办后重取
  const [extra, setExtra] = useState({});
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const f = () => setTick((t) => t + 1);
    window.addEventListener(TODOS_EVENT, f);
    return () => window.removeEventListener(TODOS_EVENT, f);
  }, []);
  useEffect(() => {
    let live = true;
    api.customizations(code).then((r) => { if (live) { setExtra((o) => ({ ...o, cust: r.items })); setNeeds(r.needs_update || {}); } }).catch(() => {});
    api.analysisDesk(code).then((d) => live && setExtra((o) => ({ ...o, desk: d }))).catch(() => {});
    api.changeOrders(code).then((r) => live && setExtra((o) => ({ ...o, orders: r.items }))).catch(() => {});   // A73
    api.revisionInstructions(code).then((r) => live && setExtra((o) => ({ ...o, revs: r }))).catch(() => {});
    return () => { live = false; };
  }, [code, tick]);
  const close = useCallback(() => setDrawer(null), []);
  useEffect(() => () => emitHl([]), []);   // 离开全景时撤掉左栏高亮

  if (!p) return <Loading error={error} />;
  const tier = TIER[p.tier] || TIER.standard;
  const base = `/project/${encodeURIComponent(p.code)}`;
  const gl = gates(pano);
  const curGate = gl.find((g) => g.state === "cur");
  const left = remaining(p, pano);
  const all = pano ? cockpitTodos({ pano, ...extra, base }) : [];
  const rows = onlyMine && pano ? mine(pano, all) : all;
  const sched = pano?.schedule?.late ? pano.schedule.reasons : [];   // 五期 A79：里程碑周次比对
  const late = left.some((r) => r.blocked) || sched.length > 0;
  const alone = members?.length === 1;
  const card = drawer?.startsWith("drawer:card:") ? p.confirmations.find((c) => `drawer:card:${c.id}` === drawer) : null;
  const flow = flowNodes({ p, pano, needs, precheckPending: precheckPending(pre) });
  const ss = stageStates(pano);
  const meetNode = nextMeetingNode(flow);
  const stale = flow.filter((n) => n.stale);
  const doTodo = (t) => (t.target.startsWith("drawer:") ? setDrawer(t.target) : navigate(t.target));

  return (
    <>
      <TopBar cap={`${p.code} · ${p.industry} · ${tier.label}`} title={`项目首页 · ${p.service}`}>
        <span className={`chip ${p.tier === "strict" ? "c-r" : "c-c"}`}>{p.tier === "strict" ? "资料不出场" : (external ? "当前为外部测试模型 · 只用虚拟数据" : "模型在公司内部")}</span>
        <HeadMenu name="项目资料" base={base} links={MATERIALS} />
        <HeadMenu name="项目管理" base={base} links={MANAGEMENT} />
      </TopBar>
      {error && <div className="err">{error.message}</div>}

      <section className="pnl hero" aria-label="项目进度">
        <div style={{ flex: 1, minWidth: 0 }}>
          <div className="hero-t">第 {p.week} 周 · {p.phase_name}阶段</div>
          {alone   // 新项目只有项目经理一人时先提示加成员（负责人 2026-11-26）
            ? <Link to={`${base}/settings`}>先添加项目成员 → 去设置页勾选同事</Link>
            : <div className="sub">{curGate
              ? <>过关口 {curGate.n}「{curGate.name}」还差 <b style={{ color: "var(--amber)" }}>{left.length} 件事</b> · 下一个里程碑：{p.next_milestone}</>
              : "关口已全部通过"}</div>}
          {kbLine && (
            <div className="sub" aria-label="知识与客户资料">
              <Link to={kbLineLink(kbLine)} title="知识按本项目产品、行业对账；客户资料是待客户补证的事实">{kbLineText(kbLine)}</Link>
              {precheckText(pre) && <> · <span title={pre.need_by_note}>{precheckText(pre)}</span></>}
              {precheckPending(pre) && (
                <> <button type="button" className="btn sm" title="把本项目的知识缺口按需要日期推入知识健康导入计划（项目经理）"
                  onClick={() => { setPreMsg(""); api.kbPrecheckFill(code).then(setPre).catch((e) => setPreMsg(e.message || "生成补齐失败")); }}>生成补齐</button></>
              )}
              {pre?.defined && <> · <Link to={pre.intake_link} title="有一句经验或资料，去投料箱（勿写客户原文）">去投料箱</Link></>}
              {preMsg && <span style={{ color: "var(--crim)" }}> {preMsg}</span>}
            </div>
          )}
        </div>
        <span className={`chip ${late ? "c-a" : "c-g"}`} title={sched.join("；") || undefined}>● {late ? "预警" : "按期"}</span>
      </section>

      <section className="pnl pad" aria-label="工序条">
        <div className="flow">
          {STAGES.map((st) => (
            <div key={st.id} className="stg" data-state={ss[st.id]} aria-current={ss[st.id] === "cur" ? "step" : undefined}>
              <b>{st.name}</b>
              <ul className="nds">
                {flow.filter((n) => n.stage === st.id).map((n) => (
                  <li key={n.no} className="nd" data-st={n.state} data-meeting={n.meeting || undefined}
                    onMouseEnter={() => emitHl(n.d || [])} onMouseLeave={() => emitHl([])}>
                    <Link to={nodeHref(base, n)} title={[n.label, STATE[n.state][0], n.stale].filter(Boolean).join(" · ")}>
                      <i className="sd" aria-hidden="true" /><span className="lbl">{n.label}</span>
                      {n.stale && <span className="chip c-a" title={n.stale}>需更新</span>}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
        <div className="flow-legend" aria-label="图例">
          {["ok", "warn", "blk", "cur", "todo"].map((k) => <span key={k} className="nd" data-st={k}><i className="sd" aria-hidden="true" />{STATE[k][0]}</span>)}
          <span className="nd" data-meeting><i className="sd" aria-hidden="true" />客户会议</span>
        </div>
      </section>

      <div className="home">
        <section aria-label="现在要你做">
          <div className="sb">
            <h2 className="h2">现在要你做 <span className="mono">{rows.length}</span></h2>
            <span className="row" style={{ gap: 4 }}>
              {[[false, "全部"], [true, "只看我的"]].map(([v, t]) => (
                <button key={t} type="button" className="btn sm" aria-pressed={onlyMine === v} onClick={() => setOnlyMine(v)}
                  style={onlyMine === v ? { borderColor: "var(--amber)", color: "var(--amber)" } : undefined}>{t}</button>
              ))}
            </span>
          </div>
          <ol className="lst big">
            {rows.slice(0, 3).map((t, i) => (
              <li key={t.id} className="todo" style={{ "--i": i }}>
                <div style={{ flex: 1, minWidth: 0 }}>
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
              <ol className="lst" style={{ gap: 6 }}>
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
          {meetNode && (
            <section className="pnl pad" aria-label="下一个客户会议">
              <div className="cap">下一个客户会议</div>
              <div className="hero-t" style={{ fontSize: 15 }}>{MEETINGS.find((m) => m.id === meetNode.meet)?.name}</div>
              <div className="sub"><Link to={nodeHref(base, meetNode)}>{label(meetNode)}</Link> · {STATE[meetNode.state][0]}</div>
            </section>
          )}
          {stale.length > 0 && (
            <section className="pnl pad" aria-label="需更新">
              <div className="cap">需更新</div>
              <ul className="lst" style={{ gap: 4, marginTop: 6 }}>
                {stale.map((n) => <li key={n.no} className="sub"><Link to={nodeHref(base, n)}>{n.label}</Link>：{n.stale}</li>)}
              </ul>
            </section>
          )}
          {curGate && (
            <section className="pnl pad" aria-label="下一个关口">
              <div className="cap">下一个关口</div>
              <div className="hero-t" style={{ fontSize: 15 }}>关口 {curGate.n} · {curGate.name}</div>
              <div className="sub">{left.length ? `还差 ${left.length} 件` : "要人做的事都已办完，等待过关"} · 下一个里程碑：{p.next_milestone}</div>
              <ul className="lst" style={{ gap: 4, marginTop: 8 }}>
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
            <ul className="lst" style={{ gap: 4, marginTop: 6 }}>
              {gl.filter((g) => g.state === "ok").map((g) => <li key={g.id} className="sub">✓ {g.name}关口已过</li>)}
              {(p.deliverables || []).filter((d) => d.status === "signed").map((d) => <li key={d.code} className="sub">✓ {d.code} {d.title} 已签署</li>)}
              {!gl.some((g) => g.state === "ok") && !(p.deliverables || []).some((d) => d.status === "signed") && <li className="sub">还没有完成的关口或交付件</li>}
            </ul>
          </section>
        </aside>
      </div>

      {card && (
        <Drawer title="确认卡" onClose={close} more={{ to: `${base}/analysis`, label: "查看全部待确认" }}>
          <ul className="lst"><ConfirmCard c={card} onDone={() => { close(); load(); notifyTodos(); }} /></ul>
        </Drawer>
      )}
    </>
  );
}

