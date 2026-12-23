import { Fragment, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api.js";
import { canSee } from "../visibility.js";
import { Loading } from "../components/common.jsx";
import { EmptyState, onEnter, PageHeader } from "../components/kit.jsx";
import RelLink from "../components/RelLink.jsx";
import { hasRole, useAuth } from "../auth.jsx";
import { BatchBar, confirmBig, PickAll, PickOne, useSelection } from "../components/ListTools.jsx";
import { askAdvisor } from "../cockpitDrawer.js";
import { domainChapters, domainGaps, domainLayers, gapsLink, healthLink, NO_BASIS, panoConclusion, panoramaQuery, ringDash, shade } from "../kbPanorama.js";
import KbPending from "../components/KbPending.jsx";
import KbProduct from "./KbProduct.jsx";
import { CHART_H, Legend, Ring as Donut } from "../components/charts.jsx";
import { SampleEntry } from "../components/SampleView.jsx";

// 六期 A141 知识全景（docs/知识中心整体架构.md 第三屏，示意 design/screens/53）：回答“库里有什么”。
// 12 统一控制域 × 4 知识层单色深浅（只表数量不表好坏，不标红绿）；页头 现状 / 对照某日（不做基线对照）；
// 统一本体 / 各产品视图；行业、地区筛选；按控制项、条目编号、标准条款号反查；右侧映射覆盖、引用与复用、行业参考。
// #2073（#2010 负责人 12-23 按建议，严格按 v10）：删 v10 与总成都无的“按类型构成”“90 天增长”；热力图一次只展开一个领域（手风琴），
// 展开处列本域控制项与“进入该域 →”（领域页照旧，域名仍是真链接）；条目关系在条目详情里（总成 6.1 / AC-kpano-09）保留。
// 下钻 控制域 → 控制项 → 检查点与条目，到条目标题为止。替代原知识地图（KbMap）与使用统计（KbUsage），旧地址跳到这里。
// 未挂载数只有负责人、专家、管理员拿得到（后端不给顾问该字段）；每行“→ 看缺口”所有角色都有：
// 负责人、专家、管理员跳缺口与补齐（#1150 D22），顾问、项目经理看不到缺口页，仍到健康总览看格子状态。
// K3（#1228，54-v4 kpano）：“看缺口”放进每一格；“未挂 N”可点，到缺口与补齐的待挂载池；右栏补“引用 · 复用”表。
const REF = "行业参考";
const COLS = ["依据", "方法", "实践", "样例", REF];   // O7：四层 + 行业参考（后端 meta.KNOWLEDGE_LAYERS）
const STEP = { 0: "全部", 1: "控制域", 2: "控制项", 3: "条目" };
// #1432（A190 N-06）：域、控制项、条目都是真链接（可新开、可复制地址）；条目进 ?item= 详情
// A187：下钻链接保留地址里的视图、筛选与对照日期，只替换 domain/control/item
function useHref() {
  const [p] = useSearchParams();
  return (o) => {
    const n = new URLSearchParams(p);
    for (const k of ["domain", "control", "item"]) n.delete(k);
    for (const [k, v] of Object.entries(o)) if (v) n.set(k, v);
    return `?${n}`;
  };
}
const stop = (e) => e.stopPropagation();

function Cell({ n, max, industry, to }) {
  const p = shade(n, max) || 0;
  return (
    <td className={industry ? "hm-c ind" : "hm-c"} style={{ "--p": p }}>
      <b>{n}</b>
      <div className="sub"><RelLink to={to} onClick={(e) => e.stopPropagation()}>看缺口</RelLink></div>
    </td>
  );
}

function Ring({ label, rate, sub }) {
  const [len, circ] = ringDash(rate, 16);
  return (
    <div className="row">
      <svg width={CHART_H.card} height={CHART_H.card} viewBox="0 0 40 40" role="img" aria-label={`${label} ${rate}%`}>
        <circle cx="20" cy="20" r="16" fill="none" stroke="var(--ln)" strokeWidth="5" />
        <circle cx="20" cy="20" r="16" fill="none" stroke="var(--cyan)" strokeWidth="5" strokeDasharray={`${len} ${circ}`} transform="rotate(-90 20 20)" />
      </svg>
      <div><b>{rate}%</b> {label}<div className="sub">{sub}</div></div>
    </div>
  );
}

function Side({ data }) {
  const [, setParams] = useSearchParams();
  const onlyRef = () => {
    setParams((cur) => { const n = new URLSearchParams(cur); n.set("f", "ref"); n.delete("p"); return n; }, { replace: true });
    document.querySelector("[aria-label='条目列表区']")?.scrollIntoView?.({ block: "start" });
  };
  return (
    <div className="col g12">
      <section className="pnl pad" aria-label="标准映射覆盖">
        <h3 className="cap">标准映射</h3>
        <div className="sub">覆盖 — 视图内控制项已对应到条款的比例</div>
        {data.coverage.map((c) => <Ring key={c.key} label={c.label} rate={c.rate} sub={`${c.controls} 个控制项 · ${c.clauses} 条条款`} />)}
        <div className="sub">映射只用于差距分析定位依据。</div>
      </section>
      <section className="pnl pad" aria-label="引用 · 复用">
        <h3 className="cap">引用与复用</h3>
        <div className="sub">条目记引用次数与最后引用日</div>
        {data.reuse ? (<>
          {data.reuse.cited_30d !== undefined && (
            <div aria-label="引用三数">
              <div className="sb"><span>有效引用</span><span className="mono">{data.reuse.cited_30d.toLocaleString("zh-CN")} 次 / 30 天</span></div>
              <div className="sb"><span>复用率</span><span className="mono">{data.reuse.reuse_rate}%</span></div>
              <div className="sb"><span>集中度</span><span className="mono">{data.reuse.top10_share == null ? "—" : `前 10% 条目占 ${data.reuse.top10_share}% 引用`}</span></div>
            </div>
          )}
          {data.reuse.top.length ? (
            <div className="tbl-wrap">
            <table className="tbl">
              <thead><tr><th>条目</th><th>引用</th><th>最后引用</th></tr></thead>
              <tbody>
                {data.reuse.top.map((x) => (
                  <tr key={x.doc_id}><td title={x.doc_id}>{x.title}</td><td className="mono">{x.citations}</td>
                    <td className="mono">{x.last_cited ? x.last_cited.slice(5) : "—"}</td></tr>
                ))}
              </tbody>
            </table>
            </div>
          ) : <EmptyState title="还没有条目被引用">条目被交付件或顾问对话引用后在这里计数。</EmptyState>}
          <div className="sub">零引用 {data.reuse.zero} 条{data.reuse.zero ? "（180 天零引用进归档候选）" : ""}</div>
        </>) : <div className="sub">引用统计暂时取不到</div>}
      </section>
      {data.layers.includes(REF) && (
        <section className="pnl pad" aria-label="行业参考">
          <h3 className="cap">行业参考</h3>
          <div className="sb"><span>条目</span><span className="mono">{data.domains.reduce((s, d) => s + (d.cells[REF] || 0), 0)} 条</span></div>
          <div className="sb"><span>用途</span><span>只作写法参照，不计可写</span></div>
          <button type="button" className="u-btn sm mt8" onClick={onlyRef}>只看行业参考</button>
        </section>
      )}
    </div>
  );
}

// 六期 O8（总成 v3.5 6.9 第 3 条）：产品视图选能力视角时，同一批条目按能力项展开（条目挂多个控制项只计一次）；
// 能力项名称公司自写、只引 SOC-CMM 编号，只表数量，不作任何测评或认证判定。
function CapMatrix({ caps, layers, product }) {
  const href = useHref();
  const max = Math.max(1, ...caps.flatMap((c) => layers.filter((l) => l !== REF).map((l) => c.cells[l] || 0)));
  return (
    <section className="pnl pad" aria-label="能力视角">
      <div className="cap">{product} 按能力视角展开 · 能力项 × 知识层 · 条数 — 同一批条目换分组，底数仍按控制项只算一次</div>
      {caps.length ? (
        <div className="tbl-wrap">
        <table className="tbl" aria-label="能力视角矩阵">
          <thead><tr><th>能力项</th>{layers.map((l) => <th key={l}>{l}</th>)}<th>挂的控制项</th></tr></thead>
          <tbody>
            {caps.map((c) => (
              <tr key={c.key}>
                <th className="hm-p">{c.name}<div className="sub mono">{c.key}{c.ref ? ` · ${c.ref}` : ""}</div></th>
                {layers.map((l) => {
                  const p = shade(c.cells[l] || 0, max) || 0;
                  return <td key={l} className={l === REF ? "hm-c ind" : "hm-c"} style={{ "--p": p }}><b>{c.cells[l] || 0}</b></td>;
                })}
                <td className="sub">{c.controls.map((x) => <Link key={x} className="u-btn sm mono" to={href({ control: x })}>{x}</Link>)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      ) : <EmptyState title="该产品的能力视角还没有挂到控制项">能力项挂载在本体能力视角目录里维护；先按统一控制域看。</EmptyState>}
    </section>
  );
}

// 六期 O9（总成 v3.5 6.9 第 4 条）：条目之间的关系（实施 / 佐证 / 细化 / 取代，含指进来的）；取不到时不挡详情
function Relations({ doc }) {
  const href = useHref();
  const [r, setR] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    setR(null); setErr(null);
    api.kbItemRelations(doc).then(setR).catch(setErr);
  }, [doc]);
  if (err) return <div className="sub" role="note">条目关系暂时取不到：{err.message || "请稍后刷新"}</div>;
  if (!r) return <Loading inline />;
  return (
    <div aria-label="条目关系">
      <div className="cap">条目关系</div>
      {r.relations.length ? (
        <ul className="lst">
          {r.relations.map((x, i) => (
            <li key={`${x.relation}-${x.doc_id || x.ref}-${i}`}>
              <span className="u-chip">{x.relation}</span>{" "}
              {x.doc_id ? <Link className="u-btn sm" to={href({ item: x.doc_id })}><span className="mono">{x.doc_id}</span> {x.title}</Link>
                : <span className="sub">{x.ref}（库外文号）</span>}
              {x.retired && <span className="sub"> · 已下线</span>}
            </li>
          ))}
        </ul>
      ) : <EmptyState title="还没有登记与其他条目的关系">知识专家登记实施、佐证、细化、取代后在这里列出；先回控制项看同组条目。</EmptyState>}
      {r.hidden > 0 && <div className="sub">另有 {r.hidden} 条关系指向你无权查看的条目。</div>}
    </div>
  );
}

// #2073：展开行——本域控制项（编号、名称、对应条款）+ 进入该域；取不到只写一行
function DomainPeek({ dkey, name, qs, cols }) {
  const href = useHref();
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    setD(null); setErr(null);
    api.kbPanoramaDomain(dkey, qs).then(setD).catch(setErr);
  }, [dkey, qs]);
  return (
    <tr aria-label={`${name} 展开`}>
      <td colSpan={cols}>
        {err ? <div className="sub" role="note">本域控制项暂时取不到：{err.message || "请稍后刷新"}</div>
          : !d ? <Loading inline />
          : d.controls.length ? (
            <ul className="lst">
              {d.controls.map((c) => (
                <li key={c.id} className="sb">
                  <span><span className="mono">{c.id}</span> <Link to={href({ domain: dkey, control: c.id })}>{c.name}</Link></span>
                  <span className="sub mono">{["MLPS", "ISO", "CSF"].map((k) => c.clauses[k]?.[0]).filter(Boolean).join(" · ") || "—"}</span>
                </li>
              ))}
            </ul>
          ) : <EmptyState title="该域还没有控制项">控制项挂到本体后在这里列出；先进入该域看条目。</EmptyState>}
        <RelLink to={href({ domain: dkey })}>进入该域</RelLink>
      </td>
    </tr>
  );
}

function Matrix({ data, qs }) {
  const href = useHref();
  const [open, setOpen] = useState(null);   // #2073 手风琴：一次只展开一个领域
  const toggle = (k) => setOpen((o) => (o === k ? null : k));
  const { user } = useAuth();
  const gaps = canSee(user, "gaps");
  const max = Math.max(1, ...data.domains.flatMap((d) => data.layers.filter((l) => l !== REF).map((l) => d.cells[l])));
  const maxRef = Math.max(1, ...data.domains.map((d) => d.cells[REF]));
  const conclusion = panoConclusion(data.domains, data.layers);
  return (
    <section className="pnl pad">
      <div className="sb wrap"><h3 className="cap">12 域 × 4 层</h3><span className="sub">单色深浅 = 条数，只表数量不表好坏；能不能写：每格“→ 看缺口”</span></div>
      <div className="tbl-wrap">
      <table className="tbl" aria-label="知识全景矩阵">
        <thead>
          <tr>
            <th>控制域</th><th>控制项 · 检查点</th>
            {data.layers.map((l) => <th key={l} className={l === REF ? "th-ref" : undefined}>{l}{l === REF && <div className="sub">{NO_BASIS}</div>}</th>)}
            <th>30 天</th>
          </tr>
        </thead>
        <tbody>
          {data.domains.map((d, i) => (<Fragment key={d.key}>
            <tr onClick={() => toggle(d.key)} tabIndex={0} onKeyDown={onEnter(() => toggle(d.key))} aria-expanded={open === d.key}
              className={d.in_view === 0 ? "rowsel dim" : "rowsel"}>
              <td><span className="mono">{String(i + 1).padStart(2, "0")}</span> <Link to={href({ domain: d.key })} onClick={stop}>{d.name}</Link></td>
              <td className="mono">{d.controls} · {d.checkpoints}</td>
              {data.layers.map((l) => <Cell key={l} n={d.cells[l]} max={l === REF ? maxRef : max} industry={l === REF}
                to={(gaps ? gapsLink : healthLink)(data.view, data.product, d.key)} />)}
              <td className="mono">+{d.new_30d}</td>
            </tr>
            {open === d.key && <DomainPeek dkey={d.key} name={d.name} qs={qs} cols={data.layers.length + 3} />}
          </Fragment>))}
        </tbody>
      </table>
      </div>
      {conclusion && <div className="sub" data-testid="pano-conclusion"><b>结论：</b>{conclusion}</div>}
      <div className="sub">{data.view === "product" ? "产品视图只算该产品用到的控制项，没用到的域灰显。" : "点行展开该域（一次只展开一个）。"}行业参考列虚线框：{NO_BASIS}。</div>
    </section>
  );
}

// issue 1586（v10 域详情）：控制项状态环 + 各层条数，全部取真数。环取健康总览本域各产品章节合计（同一筛选），
// 取不到只写一行，不挡控制项表（F.2）；条数取本域控制项各层合计（不分好坏，单色）
function DomainCharts({ d, dkey, layers, hq }) {
  const [ov, setOv] = useState(undefined);
  const hqs = JSON.stringify(hq);
  useEffect(() => {
    let live = true;
    setOv(undefined);
    Promise.resolve().then(() => api.kbHealthOverview(JSON.parse(hqs))).then((x) => live && setOv(x)).catch(() => live && setOv(null));
    return () => { live = false; };
  }, [hqs]);
  const ch = domainChapters(ov, dkey);
  const parts = ch && [{ label: "可写", value: ch.writable, color: "var(--ok)" },
    { label: "勉强", value: ch.weak, color: "var(--amber)" }, { label: "不能写", value: ch.blocked, color: "var(--crim)" }];
  const rows = domainLayers(d.controls, layers);
  const max = Math.max(1, ...rows.map((r) => r.n));
  const four = rows.filter((r) => r.layer !== REF);
  const by = [...four].sort((a, b) => b.n - a.n);
  const layerNote = by.length > 1 && by[0].n ? `${by[0].layer}层最厚（${by[0].n} 条），${by.at(-1).layer}层最薄（${by.at(-1).n} 条）；能不能写看控制项状态。` : "";
  return (
    <div className="row g12 wrap">
      <section className="pnl pad row g14" aria-label="本域章节状态">
        <h3 className="cap">控制项状态</h3>
        {ov === undefined && <span className="sub">章节状态 …</span>}
        {ov === null && <span className="sub">章节状态暂时取不到，看健康总览</span>}
        {ov && !ch && <span className="sub">本域还没有定义章节需求</span>}
        {ch && <>
          <Donut parts={parts} size={CHART_H.card} center={`${ch.writable}/${ch.writable + ch.weak + ch.blocked}`} label="本域章节可写" />
          <div><div className="sub">章节可写</div><Legend parts={parts} /></div>
        </>}
      </section>
      <section className="pnl pad f1" aria-label="本域各层条数">
        <h3 className="cap">4 层覆盖</h3>
        <div className="sub">条数</div>
        {rows.map((r) => (
          <div key={r.layer} className="mt8">
            <div className="sb"><span>{r.layer}</span><span className="mono">{r.n} 条</span></div>
            <div className="hbar"><i className="bg-c" style={{ "--w": (r.n * 100) / max }} /></div>
          </div>
        ))}
        {layerNote && <div className="sub mt8" data-testid="dom-conclusion"><b>结论：</b>{layerNote}</div>}
      </section>
    </div>
  );
}

// #2004（60-v10 kdom）：域详情关键数——条目、控制项 · 检查点、用到的产品、本域未补缺口（缺口只给能看缺口页的角色）
function DomainKpis({ d, gaps }) {
  return (
    <div className="kpis" aria-label="本域关键数">
      <div className="pnl pad"><div className="kpi-v">{d.items}</div><div className="sub">条目</div></div>
      <div className="pnl pad"><div className="kpi-v">{d.controls.length} · {d.checkpoints}</div><div className="sub">控制项 · 检查点</div></div>
      <div className="pnl pad"><div className="kpi-v">{d.products.length}</div><div className="sub">用到的产品{d.products.length ? ` · ${d.products.join(" · ")}` : ""}</div></div>
      {gaps !== undefined && <div className="pnl pad"><div className="kpi-v">{gaps ? gaps.length : "—"}</div>
        <div className="sub">未补缺口{gaps?.length ? ` · 卡在人身上 ${gaps.filter((g) => g.who).length}` : ""}</div></div>}
    </div>
  );
}

// #2004（60-v10 kdom 缺口表）：本域未补缺口，状态与“缺口与补齐”同源（同一缺口板接口），编号链进缺口与补齐该格；
// 2036 A-31：列 缺口｜层｜状态｜怎么来的｜卡在；状态 / 怎么来的 / 卡在 取缺口板的 state、how、wait + who，后端没给的写“—”
const gapNo = (id) => `G-${String(id).padStart(3, "0")}`;
function DomainGaps({ gaps, dkey }) {
  if (gaps === undefined) return null;
  return (
    <section className="pnl pad" aria-label="本域缺口">
      <div className="sb wrap"><h3 className="cap">缺口</h3><span className="sub">本域未补 · 状态与“缺口与补齐”同源 · 每条写明怎么来的</span></div>
      {gaps === null && <div className="sub">缺口暂时取不到，<RelLink to="/kb/gaps">去缺口与补齐</RelLink></div>}
      {gaps && !gaps.length && <EmptyState title="本域没有未补缺口">新缺口由健康总览重算或项目起草时自动产生。</EmptyState>}
      {gaps?.length > 0 && (
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>缺口</th><th>层</th><th>状态</th><th>怎么来的</th><th>卡在</th></tr></thead>
            <tbody>
              {gaps.map((g) => (
                <tr key={g.id}>
                  <td><Link to={`/kb/gaps?cell=${encodeURIComponent(g.cell || `:${dkey}`)}`}>{gapNo(g.id)}</Link> {g.need}{g.what?.length ? <span className="sub mono"> {g.what.join(" ")}</span> : null}</td>
                  <td>{g.layer || "—"}</td>
                  <td>{g.state ? <span className={`u-chip ${CTRL_STATE[g.state] || "c-n"}`}>{g.state}</span> : "—"}</td>
                  <td className="sub">{g.how || g.fix || "—"}</td>
                  <td>{g.who ? `${g.wait ? `${g.wait} · ` : ""}${g.who}` : "Agent"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

// 2036 A-31-4：域详情的动作入口（60-v10 kdom 待办条：我来投料、补经验、看差异、看缺口）；按角色可见页放，不给没有落点的按钮
function DomainActions({ dkey }) {
  const { user } = useAuth();
  const gaps = canSee(user, "gaps");
  const cell = `/kb/gaps?cell=${encodeURIComponent(`:${dkey}`)}`;
  return (
    <div className="row g6 wrap" aria-label="本域动作">
      {canSee(user, "intake") && <Link className="u-btn sm" to="/kb/intake">我来投料</Link>}
      {gaps && <Link className="u-btn sm" to={cell}>补经验</Link>}
      {gaps && <Link className="u-btn sm" to="/my-tasks">看差异</Link>}
      <Link className="u-btn sm" to={gaps ? cell : healthLink("ontology", "", dkey)}>看缺口</Link>
    </div>
  );
}

// 2036 A-29 / A-31：条目列表。取 GET /api/kb/items（只读，后端最多 500 条，已按 can_view 过滤）；
// 后端没给的字段（来源 source、被引用 citations、归档候选 archive_candidate、已换版 superseded）先写“—”，字段由 #2005 补
function useItemList(off) {
  const [items, setItems] = useState(undefined);
  useEffect(() => {
    let live = true;
    if (off) return undefined;
    Promise.resolve().then(() => api.kbItemList()).then((r) => live && setItems(Array.isArray(r) ? r : [])).catch(() => live && setItems(null));
    return () => { live = false; };
  }, [off]);
  return items;
}
const entryState = (it) => (it.retired ? "已归档" : it.superseded || it.state === "已换版" ? "已换版" : it.archive_candidate ? "归档候选"
  : !it.current || it.state === "待认可" ? "待认可" : "已发布");
const ENTRY_CHIP = { 已发布: "c-g", 待认可: "c-a", 归档候选: "c-n", 已换版: "c-n", 已归档: "c-n" };
const ENTRY_FILTERS = [["all", "全部", (e) => e.st !== "已归档"], ["wait", "待认可", (e) => e.st === "待认可"], ["pub", "已发布", (e) => e.st === "已发布"],
  ["ref", "行业参考", (e) => e.it.layer === REF], ["arch", "归档候选", (e) => e.st === "归档候选"], ["old", "已换版", (e) => e.st === "已换版"]];
const PAGE_ROWS = 50;
const itemTitle = (it) => it.title || it.current?.title || "—";

function EntryList({ items, domNames }) {
  const { user } = useAuth();
  const href = useHref();
  const [params, setParams] = useSearchParams();
  const admin = hasRole(user, "knowledge_admin");
  const gaps = canSee(user, "gaps");
  const fkey = params.get("f") || "all", q = params.get("q") || "", page = Math.max(1, +params.get("p") || 1);
  const set = (next) => setParams((cur) => { const n = new URLSearchParams(cur); for (const [k, v] of Object.entries(next)) { if (v) n.set(k, v); else n.delete(k); } return n; }, { replace: true });
  const all = (items || []).map((it) => ({ it, st: entryState(it) }));
  const filter = ENTRY_FILTERS.find((f) => f[0] === fkey) || ENTRY_FILTERS[0];
  const rows = all.filter(filter[2]).filter((e) => !q || `${e.it.doc_id}${itemTitle(e.it)}${domNames[e.it.domain] || e.it.domain}`.includes(q));
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_ROWS)), cur = Math.min(page, pages);
  const shown = rows.slice((cur - 1) * PAGE_ROWS, cur * PAGE_ROWS);
  const sel = useSelection(admin ? shown.map((e) => e.it.doc_id) : []);
  return (
    <section className="pnl pad" aria-label="条目列表区">
      <div className="sb wrap"><h3 className="cap">条目</h3><span className="sub">点行进详情 · 筛选与页码写入地址</span></div>
      <div className="row g6 wrap" aria-label="筛选">
        {ENTRY_FILTERS.map(([k, label, f]) => (
          <button key={k} type="button" className={`u-btn sm${filter[0] === k ? " pri" : ""}`} aria-pressed={filter[0] === k}
            onClick={() => set({ f: k === "all" ? "" : k, p: "" })}>{label} {all.filter(f).length}</button>
        ))}
        <input className="inp sm" type="search" aria-label="搜索条目" placeholder="搜索编号、标题、域" value={q} onChange={(e) => set({ q: e.target.value.trim(), p: "" })} />
        <span className="sub">{rows.length} 条</span>
      </div>
      <div className="row g6 wrap mt8" aria-label="知识动作">
        {gaps && <Link className="u-btn sm" to="/kb/gaps">认可</Link>}
        {gaps && <Link className="u-btn sm" to={canSee(user, "kbBatches") ? "/kb/batches" : "/my-tasks"}>抽检</Link>}
        {gaps && <Link className="u-btn sm" to="/my-tasks">裁决</Link>}
        {canSee(user, "intake") && <Link className="u-btn sm" to="/kb/intake">补这个</Link>}
      </div>
      {admin && <ItemBatch sel={sel} always />}
      <div className="tbl-wrap">
        <table className="tbl" aria-label="条目列表">
          <thead><tr>{admin && <th className="pick"><PickAll sel={sel} label="全选条目" /></th>}<th>条目</th><th>标题</th><th>域</th><th>层</th><th>来源</th><th>被引用</th><th>状态</th></tr></thead>
          <tbody>
            {shown.map(({ it, st }) => (
              <tr key={it.doc_id}>{admin && <td className="pick"><PickOne sel={sel} k={it.doc_id} label={`选择条目 ${it.doc_id}`} /></td>}
                <td className="mono"><Link to={href({ item: it.doc_id })}>{it.doc_id}</Link></td><td>{itemTitle(it)}</td>
                <td>{domNames[it.domain] || it.domain || "—"}</td><td>{it.layer || "—"}</td><td>{it.source || it.knowledge_kind || "—"}</td>
                <td className="mono">{it.citations ?? "—"}</td>
                <td><span className={`u-chip ${ENTRY_CHIP[st] || "c-n"}`}>{st === "待认可" ? "待认可 · 计勉强" : st}</span></td></tr>
            ))}
          </tbody>
        </table>
      </div>
      {items === undefined && <div className="sub" role="status">条目列表加载中 …</div>}
      {items === null && <div className="sub" role="status">条目列表暂时取不到，稍后刷新。</div>}
      {items && !shown.length && <div className="sub" role="status">没有符合条件的条目。</div>}
      <div className="row g6 wrap mt8">
        <span className="sub">第 {rows.length ? (cur - 1) * PAGE_ROWS + 1 : 0}–{Math.min(cur * PAGE_ROWS, rows.length)} 条 / 共 {rows.length} 条</span>
        <button type="button" className="u-btn sm" disabled={cur <= 1} onClick={() => set({ p: cur - 1 > 1 ? String(cur - 1) : "" })}>上一页</button>
        <button type="button" className="u-btn sm" disabled={cur >= pages} onClick={() => set({ p: String(cur + 1) })}>下一页</button>
      </div>
    </section>
  );
}

// 2036 A-31-3（60-v10 kdom 条目表）：本域条目 = 挂在本域控制项上的条目；列 条目｜标题｜层｜来源 / 认可｜有效期｜引用
function DomainItems({ items, d, dkey }) {
  const href = useHref();
  const ids = new Set(d.controls.map((c) => c.id));
  const rows = (items || []).filter((it) => !it.retired && (it.control_ids || []).some((c) => ids.has(c)));
  return (
    <section className="pnl pad" aria-label="本域条目">
      <div className="sb wrap"><h3 className="cap">条目</h3><span className="sub">{d.name} · {rows.length} 条 · 点行进详情</span></div>
      <div className="tbl-wrap">
        <table className="tbl">
          <thead><tr><th>条目</th><th>标题</th><th>层</th><th>来源 / 认可</th><th>有效期</th><th>引用</th></tr></thead>
          <tbody>
            {rows.map((it) => (
              <tr key={it.doc_id}><td className="mono"><Link to={href({ domain: dkey, item: it.doc_id })}>{it.doc_id}</Link></td><td>{itemTitle(it)}</td>
                <td>{it.layer || "—"}</td><td>{it.source || it.knowledge_kind || "—"}</td><td className="mono">{it.current?.review_date || "—"}</td>
                <td className="mono">{it.citations ?? "—"}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      {items === null && <div className="sub" role="status">条目列表暂时取不到，稍后刷新。</div>}
      {items && !rows.length && <div className="sub" role="status">本域控制项下还没有条目。</div>}
    </section>
  );
}

function useDomainGaps(dkey) {
  const { user } = useAuth() || {};   // 产品页（?page=product）先于登录态渲染时 useAuth 可能为空
  const can = canSee(user, "gaps");
  const [gaps, setGaps] = useState(undefined);
  useEffect(() => {
    let live = true;
    setGaps(undefined);
    if (can && dkey) Promise.resolve().then(() => api.kbGapBoard()).then((b) => live && setGaps(domainGaps(b?.rows, dkey))).catch(() => live && setGaps(null));
    return () => { live = false; };
  }, [can, dkey]);
  return gaps;
}

const CTRL_STATE = { 可写: "c-g", 勉强: "c-a", 不能写: "c-r" };
function DomainView({ d, dkey, onControl }) {
  const href = useHref();
  return (
    <section className="pnl pad" aria-label="控制项">
      <div className="sb wrap"><h3 className="cap">控制项</h3>
        <span className="sub">{d.controls.length} · {d.checkpoints} 控制项 · 检查点 · {d.items} 条目 · 用到的产品 {d.products.join(" · ") || "—"} · 每项：各层条数、对应标准条款、近 90 天引用</span></div>
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>编号</th><th>控制项</th><th>依据</th><th>方法</th><th>实践</th><th>样例</th><th>对应条款</th><th>引用</th><th>状态</th></tr></thead>
        <tbody>
          {d.controls.map((c) => (
            <tr key={c.id} onClick={() => onControl(c.id)} tabIndex={0} onKeyDown={onEnter(() => onControl(c.id))} className="rowsel">
              <td className="mono">{c.id}</td>
              <td><Link to={href({ domain: dkey, control: c.id })} onClick={stop}>{c.name}</Link>
                <div className="sub">产品 {c.products.join(" ") || "—"} · 参考 {c.cells[REF] ?? 0}</div></td>
              {COLS.slice(0, 4).map((l) => <td key={l}>{c.cells[l] ?? 0}</td>)}
              <td className="mono">{["MLPS", "ISO", "CSF"].map((k) => c.clauses[k]?.[0]).filter(Boolean).join(" · ") || "—"}</td>
              <td className="mono">{c.citations}</td>
              <td>{c.state ? <span className={`u-chip ${CTRL_STATE[c.state] || "c-n"}`}>{c.state}</span> : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      {d.controls.length > 0 && !d.controls.some((c) => c.state) && <div className="sub">本域控制项尚无产品槽位落到，状态显示“—”（口径同健康总览）。</div>}
    </section>
  );
}

// 六期 #1704（演示 v10 KC.list 批量条 batch()）：知识管理员勾选条目批量确认 / 退回（必填一句理由）/ 归档 / 转派；
// 后端逐条按单条规则办（确认 = 合规审核通过，归档只归 180 天零引用候选），办不了的列出原因
const BATCH_OPS = { confirm: "确认", return: "退回", archive: "归档", reassign: "转派" };

function ItemBatch({ sel, always = false }) {
  const [mode, setMode] = useState("");
  const [people, setPeople] = useState([]);
  const [to, setTo] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const run = async (action, extra = {}) => {
    if (!(await confirmBig(sel.count, BATCH_OPS[action]))) return;
    setBusy(true);
    setMsg("");
    try {
      const r = await api.kbItemsBatch([...sel.picked], action, extra);
      setMsg({ verb: `批量${BATCH_OPS[action]}`, ok: r.done.length, fail: (r.skipped || []).map((x) => `${x.doc_id} ${x.reason}`) });
      sel.clear();
      setMode("");
      setReason("");
    } catch (e) {
      setMsg(e.message || "提交失败");
    } finally {
      setBusy(false);
    }
  };
  const open = (m) => {
    setMode(m);
    if (m === "reassign") api.kbGapAssignees().then((d) => { setPeople(d.people || []); setTo(d.people?.[0]?.username || ""); }).catch(() => setPeople([]));
  };
  if (always && !sel.count && !msg) {   // v10 批量条常驻，没选条目时按钮置灰
    return (
      <div className="batch-bar row g8 wrap" role="region" aria-label="批量操作">
        <b>已选 0 项</b>
        {Object.values(BATCH_OPS).map((b) => <button key={b} type="button" className="u-btn sm" disabled>{b}</button>)}
      </div>
    );
  }
  return (
    <BatchBar sel={sel} msg={msg}>
      {!mode ? <>
        <button type="button" className="u-btn sm" disabled={busy} onClick={() => run("confirm")}>确认</button>
        <button type="button" className="u-btn sm" disabled={busy} onClick={() => open("return")}>退回</button>
        <button type="button" className="u-btn sm" disabled={busy} onClick={() => run("archive")}>归档</button>
        <button type="button" className="u-btn sm" disabled={busy} onClick={() => open("reassign")}>转派</button>
      </> : (
        <span className="row g6 wrap" aria-label={mode === "reassign" ? "批量转派" : "批量退回"}>
          {mode === "reassign" && (
            <select className="inp sm" aria-label="转给" value={to} onChange={(e) => setTo(e.target.value)}>
              {people.map((p) => <option key={p.username} value={p.username}>{p.name} · {p.roles.join("、")}</option>)}
            </select>
          )}
          <input className="inp sm" aria-label="一句理由" maxLength={200} placeholder={mode === "return" ? "一句理由（必填）" : "一句理由"}
            value={reason} onChange={(e) => setReason(e.target.value)} />
          <button type="button" className="u-btn sm pri" disabled={busy || (mode === "return" ? !reason.trim() : !to)}
            onClick={() => run(mode, { ...(mode === "reassign" ? { to } : {}), reason: reason.trim() })}>{BATCH_OPS[mode]}</button>
          <button type="button" className="u-btn sm ghost" onClick={() => setMode("")}>取消</button>
        </span>
      )}
    </BatchBar>
  );
}

function ControlView({ c, dkey }) {
  const href = useHref();
  const { user } = useAuth();
  const admin = hasRole(user, "knowledge_admin");
  const sel = useSelection(admin ? c.items.map((x) => x.doc_id) : []);
  return (
    <section className="pnl pad" aria-label="检查点与条目">
      <div className="cap">{c.id} {c.name} › 检查点 {c.checkpoints.length} · 条目 {c.total}（到条目标题为止，正文进条目详情）</div>
      <ul className="lst">{c.checkpoints.map((p) => <li key={p.id}><span className="mono">{p.id}</span> {p.objective}</li>)}</ul>
      {admin && <ItemBatch sel={sel} />}
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr>{admin && <th className="pick"><PickAll sel={sel} label="全选条目" /></th>}<th>条目</th><th>标题</th><th>层</th><th>来源级别</th><th>版本</th><th>复审日</th><th>引用</th></tr></thead>
        <tbody>
          {c.items.map((x) => (
            <tr key={x.doc_id}>{admin && <td className="pick"><PickOne sel={sel} k={x.doc_id} label={`选择条目 ${x.doc_id}`} /></td>}
              <td className="mono"><Link to={href({ domain: dkey, control: c.id, item: x.doc_id })}>{x.doc_id}</Link></td>
              <td><Link to={href({ domain: dkey, control: c.id, item: x.doc_id })}>{x.title}</Link></td><td>{x.layer}</td><td>{x.level}</td><td>v{x.version}</td><td>{x.review_date || "—"}</td><td className="mono">{x.citations}</td></tr>
          ))}
        </tbody>
      </table>
      </div>
      {!c.items.length && <EmptyState title="该控制项还没有挂条目">到健康总览看这一格能不能写。</EmptyState>}
    </section>
  );
}

// issue 1837（附录 F.2，AC-kpano-04）：库里还没有条目时的“看示例（BANK-A）”——纯前端静态虚拟数据，只读、不调后端、不进计数
const SAMPLE_PANO = [["治理与战略", [6, 4, 2, 1]], ["安全监测与运营", [9, 7, 3, 2]], ["数据安全", [5, 3, 0, 0]]];
function SamplePano() {
  return (
    <div className="tbl-wrap">
      <table className="tbl" aria-label="示例知识矩阵">
        <thead><tr><th>控制域</th>{["依据", "方法", "实践", "样例"].map((l) => <th key={l}>{l}</th>)}</tr></thead>
        <tbody>{SAMPLE_PANO.map(([d, ns]) => <tr key={d}><td>{d}</td>{ns.map((n, i) => <td key={i} className="mono">{n}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

// issue 1837（总成 6.1 v3.5，AC-kpano-09）：条目状态色（后端按对账口径给），征求意见稿另标灰色“参考”
const ITEM_STATE = { 现行: "c-g", 已换版: "c-a", 已废止: "c-r", 待认可: "c-a", 即将生效: "c-c", 待复查: "c-a", 已下线: "c-n" };

// #1432：条目详情（GET /api/kb/items/{编号} + 现行版本），后端按 can_view 过滤，看不到的 404
function ItemView({ doc }) {
  const [it, setIt] = useState(null);
  const [v, setV] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    setIt(null); setV(null); setErr(null);
    api.kbItem(doc).then((x) => { setIt(x); if (x.current) return api.kbVersion(x.current.id).then(setV); return null; }).catch(setErr);
  }, [doc]);
  if (!it) return <Loading inline={!err} error={err} />;
  return (
    <section className="pnl pad" aria-label="条目详情">
      <div className="row wrap">
        <span className="mono">{it.doc_id}</span><b>{it.title || v?.title}</b>
        {it.current && <span className="sub">v{it.current.version}{it.current.review_date ? ` · 复审日 ${it.current.review_date}` : ""}</span>}
        {it.state && <span className={`u-chip ${ITEM_STATE[it.state] || "c-n"}`} aria-label="条目状态">{it.state}</span>}
        {it.reference && <span className="u-chip c-n" title="征求意见稿只作参考，不作现行依据">参考</span>}
        <span className="sub" aria-label="被引用次数">被引用 {it.citations ?? 0} 次</span>
        <button type="button" className="u-btn sm" onClick={() => askAdvisor(`${it.doc_id} ${it.title || ""}：`)}>问顾问这一条</button>
      </div>
      <div className="sub">{[it.layer, it.domain, (it.products?.length ? it.products : [it.product]).join(" · "), it.doc_type, it.stage].filter(Boolean).join(" · ")}
        {it.control_ids?.length > 0 && <> · 控制项 <span className="mono">{it.control_ids.join(" ")}</span></>}</div>
      {it.retired && <div className="sub" role="note">该条目已下线。</div>}
      {v && (
        <>
          {v.ref_document && <div className="sub">出处：{v.ref_document}{v.ref_version ? ` ${v.ref_version}` : ""}{v.ref_code ? ` · ${v.ref_code}` : ""}</div>}
          {v.summary && <p>{v.summary}</p>}
          <div className="body pre">{v.body}</div>
          {v.applicability && <div className="sub">适用：{v.applicability}</div>}
        </>
      )}
      {!it.current && <EmptyState title="该条目还没有发布的版本">发布后这里显示正文；回控制项看同组条目。</EmptyState>}
      <Relations doc={it.doc_id} />
    </section>
  );
}

export default function KbPanorama() {
  const [params, setParams] = useSearchParams();
  const href = useHref();
  // A187：视图、产品、行业、地区、现状/对照日期都记在地址里，刷新和复制链接还原同一状态；切页签 push，改筛选 replace
  const mode = params.get("mode") === "asof" ? "asof" : "now";
  const asOf = params.get("as_of") || "";
  const view = params.get("view") === "product" ? "product" : "ontology";
  const product = params.get("product") || "";
  const industry = params.get("industry") || "";
  const region = params.get("region") || "";
  const setP = (next, replace = false) => setParams((cur) => {
    const n = new URLSearchParams(cur);
    for (const [k, v] of Object.entries(next)) { if (v) n.set(k, v); else n.delete(k); }
    return n;
  }, { replace });
  const setMode = (m) => setP({ mode: m === "asof" ? m : "" });
  const setAsOf = (v) => setP({ as_of: v }, true);
  const setView = (v, p = "") => setP({ view: v === "product" ? v : "", product: p });
  const setIndustry = (v) => setP({ industry: v }, true);
  const setRegion = (v) => setP({ region: v }, true);
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [reload, setReload] = useState(0);   // issue 1835 AC-kpano-03：主接口出错可重试
  const [domain, setDomain] = useState(null);
  const [control, setControl] = useState(null);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState(null);
  const dkey = params.get("domain"), cid = params.get("control"), doc = params.get("item");
  const query = { view, product, industry, region, asOf: mode === "asof" ? asOf : "" };
  const qs = panoramaQuery(query);
  const dgaps = useDomainGaps(cid || doc ? null : dkey);

  const productPage = view === "product" && product && params.get("page") === "product";   // #1751 产品页（总成 6.6）
  const items = useItemList(productPage);
  useEffect(() => { if (!productPage) api.kbPanorama(qs).then(setData).catch(setError); }, [qs, productPage, reload]);
  useEffect(() => {
    setDomain(null);
    if (dkey) api.kbPanoramaDomain(dkey, qs).then(setDomain).catch(setError);
  }, [dkey, qs]);
  useEffect(() => {
    setControl(null);
    if (cid) api.kbPanoramaControl(cid).then(setControl).catch(setError);
  }, [cid]);

  if (productPage) return <KbProduct code={product} />;
  // #1821（总成 6.0 第 7 条）：两阶段——标题与“待你处理”（KbPending 自己取数）先出，全景数据到了再出筛选、关键数和图表
  // 2036 A-29-2：现状 / 对照某日是切换项（u-seg），对照后显示日期；A-31-1：域详情标题是“序号 域名”
  const mkHead = (title, extra) => (
    <>
      <PageHeader cap="知识中心 · 有什么" title={title} desc="库里有什么、按什么组织、覆盖到哪些标准；能不能写看健康总览。">
        {extra}
        <div className="u-seg" role="group" aria-label="现状或对照某日">
          {[["now", "现状"], ["asof", asOf ? `对照 ${asOf}` : "对照某日"]].map(([k, label]) => (
            <button key={k} type="button" aria-pressed={mode === k} className={mode === k ? "on" : undefined} onClick={() => setMode(k)}>{label}</button>
          ))}
        </div>
        {mode === "asof" && <input className="inp" type="date" aria-label="对照日期" value={asOf} onChange={(e) => setAsOf(e.target.value)} />}
      </PageHeader>
      <KbPending page="panorama" />
    </>
  );
  const head = mkHead("知识全景");
  const retry = () => { setError(null); setReload((n) => n + 1); };
  if (!data) return <>{head}<Loading error={error} inline what={error ? "知识全景" : ""} onRetry={retry} /></>;
  const go = (next) => setP({ domain: "", control: "", item: "", ...next });   // 下钻 push，保留视图与筛选
  const level = doc ? 3 : cid ? 2 : dkey ? 1 : 0;
  const t = data.totals;
  const domNames = Object.fromEntries(data.domains.map((d) => [d.key, d.name]));
  const firstProduct = data.options.products[0]?.code;
  const dIdx = data.domains.findIndex((d) => d.key === dkey);
  const domTitle = level === 1 && domain ? `${dIdx >= 0 ? `${String(dIdx + 1).padStart(2, "0")} ` : ""}${domain.name}` : "";
  const head2 = mkHead(domTitle || "知识全景", level === 0 && firstProduct
    ? <RelLink to={`?view=product&product=${encodeURIComponent(firstProduct)}&page=product`}>产品</RelLink> : null);
  const find = (e) => {
    e.preventDefault();
    if (q.trim()) api.kbPanoramaFind(q.trim()).then((r) => setHits(r.hits)).catch(setError);
  };

  return (
    <>
      {head2}

      <div className="row wrap">
        <div className="u-tabs" role="tablist" aria-label="视图">
          <button type="button" role="tab" aria-selected={view === "ontology"} className={view === "ontology" ? "on" : undefined} onClick={() => setView("ontology")}>统一本体</button>
          {data.options.products.map((p) => (
            <button key={p.code} type="button" role="tab" title={p.name} aria-selected={view === "product" && product === p.code}
              className={view === "product" && product === p.code ? "on" : undefined} onClick={() => setView("product", p.code)}>{p.code}</button>
          ))}
        </div>
        {view === "product" && product && <RelLink to={`?view=product&product=${encodeURIComponent(product)}&page=product`}>{product} 产品页</RelLink>}
        <form onSubmit={find} className="row g4">
          <input className="inp" type="search" aria-label="反查" placeholder="找控制项、条目编号或标准条款（如 8.1.4.1）" value={q} onChange={(e) => setQ(e.target.value)} />
          <button type="submit" className="u-btn">反查</button>
        </form>
        <select className="inp" aria-label="行业" value={industry} onChange={(e) => setIndustry(e.target.value)}>
          <option value="">行业 全部</option>{data.options.industries.map((x) => <option key={x}>{x}</option>)}
        </select>
        <select className="inp" aria-label="地区" value={region} onChange={(e) => setRegion(e.target.value)}>
          <option value="">地区 全部</option>{Object.entries(data.options.regions).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>

      {hits && (
        <section className="pnl pad" aria-label="反查结果">
          <div className="cap">反查“{q}”：{hits.length} 处</div>
          <ul className="lst">
            {hits.map((h) => (
              <li key={`${h.kind}-${h.control}`}><Link className="u-btn" to={href({ domain: h.domain, control: h.control })}>{h.control} {h.name}</Link> <span className="sub">{h.label}</span></li>
            ))}
          </ul>
          <button type="button" className="u-btn sm" onClick={() => askAdvisor(q.trim())}>在顾问对话里问“{q.trim()}”</button>
        </section>
      )}

      <div className="kpis">
        <div className="pnl pad"><div className="kpi-v">{t.items}</div><div className="sub">条目{data.as_of ? `（截至 ${data.as_of}）` : ""}</div></div>
        <div className="pnl pad"><div className="kpi-v">{t.controls} · {t.checkpoints}</div><div className="sub">控制项 · 检查点</div></div>
        <div className="pnl pad"><div className="kpi-v">{t.mounted_rate}%</div><div className="sub">已挂到本体{t.unmounted != null && <> · <RelLink to="/kb/gaps?kind=pool">未挂 {t.unmounted}</RelLink></>}</div></div>
        <div className="pnl pad"><div className="kpi-v">+{t.new_30d}</div><div className="sub">近 30 天新增</div></div>
        <div className="pnl pad"><div className="sub">{Object.entries(t.levels).map(([k, v]) => `${k} ${v}%`).join(" · ")}</div><div className="sub">来源级别</div></div>
      </div>

      {!t.items && level === 0 && (
        <EmptyState title="知识库里还没有条目" action={<SampleEntry what="知识全景"><SamplePano /></SampleEntry>}>
          这页看知识覆盖到哪：先在投料箱上传资料或导入公开依据，入库后按控制域 × 知识层计数。
        </EmptyState>
      )}

      {level > 0 && (
        <nav className="row sub" aria-label="下钻路径">
          <button type="button" className="u-btn" onClick={() => go({})}>知识全景</button>
          {dkey && <> › <button type="button" className="u-btn" onClick={() => go({ domain: dkey })}>{domain?.name || dkey}</button></>}
          {cid && <> › {doc ? <Link className="u-btn" to={href({ domain: dkey, control: cid })}>{cid}</Link> : <span className="mono">{cid}</span>}</>}
          {doc && <> › <span className="mono">{doc}</span></>}
          <span>（{STEP[level]}）</span>
        </nav>
      )}

      <div className="grid-side g12">
        <div className="col g12">
          {level === 0 && <Matrix data={data} qs={qs} />}
          {level === 0 && data.capabilities && <CapMatrix caps={data.capabilities} layers={data.layers} product={product} />}
          {level === 0 && <EntryList items={items} domNames={domNames} />}
          {level === 1 && domain && <DomainKpis d={domain} gaps={dgaps} />}
          {level === 1 && domain && <DomainActions dkey={dkey} />}
          {level === 1 && domain && <DomainCharts d={domain} dkey={dkey} layers={data.layers}
            hq={{ ...(view === "product" && product ? { product } : {}), ...(industry ? { industry } : {}), ...(region ? { region } : {}) }} />}
          {level === 1 && domain && <DomainView d={domain} dkey={dkey} onControl={(c) => go({ domain: dkey, control: c })} />}
          {level === 1 && domain && <DomainItems items={items} d={domain} dkey={dkey} />}
          {level === 1 && domain && <DomainGaps gaps={dgaps} dkey={dkey} />}
          {level === 2 && control && <ControlView c={control} dkey={dkey} />}
          {level === 3 && <ItemView doc={doc} />}
        </div>
        <Side data={data} />
      </div>
    </>
  );
}
