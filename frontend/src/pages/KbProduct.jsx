// 六期 #1751：知识中心 › 产品页（总成 6.6；60-v10 kprod）。从知识全景产品视图进（地址 ?view=product&product=SOC&page=product），
// 不加左栏项。四层：页头指标 → 三层继承 | 黄金样例 → 工作区六个页签（每行标出自哪一层）。只读；唯一动作是知识管理员的
// “待审基线候选 N → 版本与审批”（后端只给知识管理员这个字段，其他角色不显示）。
import { useEffect, useState } from "react";
import KbPending from "../components/KbPending.jsx";
import { Link, useSearchParams } from "react-router";
import RelLink from "../components/RelLink.jsx";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";

const TABS = [["scope", "范围"], ["roles", "分工"], ["questions", "问卷"], ["observe", "观察"], ["docs", "资料"], ["outputs", "交付件结构"]];
const Layer = ({ v }) => <span className="u-chip o">{v}</span>;
const COLS = {
  scope: [["域", (r) => r.domain || "—"],
    ["控制项", (r) => <>{r.control ? <><span className="mono">{r.control}</span> {r.name}</> : r.name}{r.required ? "" : <span className="sub"> · 非必选</span>}</>],
    ["检查点", (r) => r.checkpoints ?? "—"]],
  // #2453 v10 kprod：分工按控制项，默认主责 / 默认印证 / 适合方式；#2445 本体扩展属性优先，没写的标“推算”（按访谈角色关注推）
  roles: [["控制项", (r) => <><span className="mono">{r.control}</span> {r.name}</>], ["默认主责", (r) => (r.lead ? <>{r.lead}{r.source === "推算" && <span className="sub"> · 推算</span>}</> : "—")],
    ["默认印证", (r) => (r.witness?.length ? r.witness.join("、") : "—")], ["适合方式", (r) => (r.ways?.length ? r.ways.join(" · ") : "—")]],
  // #2430（v10 kprod）：槽位 · 检查点 · 闭合选项（题库封闭题选项，键序即级序，按 1、2、3…编号）· 状态
  questions: [["槽位", (r) => <span className="mono">{r.checkpoint}</span>], ["检查点", (r) => r.objective || "—"],
    ["闭合选项（1～5 级 · 由评分标准生成）", (r) => (r.options?.length ? r.options.map((o, i) => `${i + 1} ${o}`).join(" / ") : "—")],
    ["状态", (r) => <span className="u-chip">{SLOT[r.status]?.(r) ?? r.status}</span>]],
  // #2441 对齐 60-v10 kprod：观察 = 编号 / 观察项 / 两行提示（题库没写提示时标“提示待补”）；资料 = 资料 / 对应检查点（配置没写时“待配置”）
  observe: [["编号", (r) => <span className="mono">{r.qid}</span>], ["观察项", (r) => r.item || "—"],
    ["两行提示", (r) => (r.tips?.length ? r.tips.map((t) => <div key={t} className="sub">{t}</div>) : <span className="u-chip c-a">提示待补</span>)]],
  docs: [["资料", (r) => <><span className="mono">{r.id}</span> {r.name}{r.required ? "" : <span className="sub"> · 非必需</span>}</>],
    ["对应检查点", (r) => (r.checkpoints?.length ? <span className="mono">{r.checkpoints.join(" · ")}</span> : <span className="u-chip c-a">待配置</span>)]],
  outputs: [["交付件", (r) => <><span className="mono">{r.code}</span> {r.title}</>], ["章节来源", (r) => r.source || "—"],
    ["审阅级", (r) => r.review || "—"]],
};
// 问卷槽三态（#2442 v10 kprod）：“待审候选”只给知识管理员（张数 = 待审基线候选卡里指向该检查点或其控制项的张数）
const SLOT = { 题库: (r) => `题库 ${r.questions} 题`, 空槽: () => "空槽 · 项目里由 Agent 补题", 待审候选: (r) => `待审候选 · ${r.candidates} 张` };
const EMPTY = { observe: "题库里还没有现场观察题（获取渠道“现场”）。" };

// 三层继承（60-v10 kprod 的步骤图）：公司格式骨架 → 产品基线（本页）→ 行业包叠加 → 项目裁剪；节点说明是固定口径文字，不是数据
const LAYERS3 = [["公司格式骨架", "模板库 · 版式与章节"], ["产品基线", "本页 · 范围、分工、选题"], ["行业包叠加", "行业监管口径"], ["项目裁剪", "全景范围 · 变更"]];
function Inherit() {
  const w = 150, gap = 13;
  return (
    <svg viewBox="0 0 640 100" width="100%" role="img" aria-label="三层继承：公司格式骨架、产品基线、行业包叠加、项目裁剪">
      {LAYERS3.map(([name, note], i) => {
        const x = i * (w + gap), mine = i === 1;
        return (
          <g key={name}>
            <rect x={x} y="14" width={w} height="64" rx="8" fill={mine ? "var(--s3)" : "var(--s2)"} stroke={mine ? "var(--cyan)" : "var(--ln)"} />
            <text x={x + w / 2} y="40" textAnchor="middle" fill="var(--tx)" fontSize="13" fontWeight="700">{name}</text>
            <text x={x + w / 2} y="60" textAnchor="middle" fill="var(--tx3)" fontSize="10">{note}</text>
            {i < LAYERS3.length - 1 && <path d={`M${x + w} 46 h${gap}`} stroke="var(--tx3)" strokeWidth="1.5" />}
          </g>
        );
      })}
    </svg>
  );
}

// 产品切换项：名称取知识全景接口的产品选项；取不到只放当前产品
function useProductOptions(code, name) {
  const [opts, setOpts] = useState(null);
  useEffect(() => {
    let live = true;
    Promise.resolve().then(() => api.kbPanorama("view=ontology")).then((d) => live && setOpts(d?.options?.products || null)).catch(() => {});   // 可忽略：取不到产品列表时只放当前产品
    return () => { live = false; };
  }, []);
  const list = opts?.length ? opts : [{ code, name }];
  return list.map((p) => ({ code: p.code, label: p.name?.startsWith(p.code) ? p.name : `${p.code} ${p.name}` }));
}

export default function KbProduct({ code }) {
  const [, setParams] = useSearchParams();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [tab, setTab] = useState("scope");
  const [reload, setReload] = useState(0);   // #1869 AC-kprod-03：主接口出错可重试
  const products = useProductOptions(code, "");
  useEffect(() => { setData(null); setError(null); api.kbProduct(code).then(setData).catch(setError); }, [code, reload]);
  // 没有这个产品（404）不给重试，直接说明；其他错误给“产品页：这部分没取到 · 重试”
  if (!data && error?.status === 404) return <EmptyState title="没有这个产品">{error.message || "产品目录里没有这个产品代号。"}</EmptyState>;
  if (!data) return <Loading error={error} what="产品页" onRetry={error ? () => setReload((n) => n + 1) : undefined} />;
  const { coverage: cov, baseline: b } = data;
  const rows = data.tabs[tab];
  const cols = COLS[tab];
  return (
    <>
      <PageHeader cap="知识中心 · 产品基线" title="产品" desc={`${data.code} ${data.name} · 产品基线：范围、分工、选题；维护人知识管理员，升版走版本与审批。`}>
        <div className="u-seg" role="group" aria-label="切换产品">
          {products.map((p) => (
            <button key={p.code} type="button" aria-pressed={p.code === data.code} className={p.code === data.code ? "on" : undefined}
              onClick={() => setParams((cur) => { const n = new URLSearchParams(cur); n.set("product", p.code); return n; })}>{p.label}</button>
          ))}
        </div>
        <Link className="lnk" to={`/kb/panorama?view=product&product=${encodeURIComponent(data.code)}`}>← 知识全景</Link>
      </PageHeader>
      {/* issue 2617（v10.2 kprod）：状态条 → 待你处理 → 进展汇总（四指标、三层继承 | 黄金样例）→ 工作区（六个页签通栏）；负责人 01-02 不设“视角”行 */}
      <div className="row g8 wrap sub mb8" aria-label="状态条"><span>{data.code} 基线 {b.version}{b.expert_review === "pending" ? " · 待专家复核（后补清单，不挡使用）" : ""}</span></div>
      <KbPending page="product" />
      <div className="cap">进展汇总 · 只读</div>
      <div className="kpis" aria-label="产品指标">
        <div className="pnl pad"><div className="kpi-v">{cov.rate}%</div><div className="sub">题库覆盖率 · 有槽位题的检查点 {cov.covered} / {cov.total}</div></div>
        <div className="pnl pad"><div className="kpi-v">{b.version}</div>
          <div className="sub">基线版本{b.expert_review === "pending" ? " · 待专家复核" : ""}{b.pack ? ` · 模板包 ${b.pack.version}（${b.pack.date} 生效）` : ""}</div></div>
        <div className="pnl pad"><div className="kpi-v">{data.in_use}</div><div className="sub">在用项目{data.in_use_codes?.length ? ` · ${data.in_use_codes.join("、")}` : ""}</div></div>
        {data.candidates != null && (
          <div className="pnl pad"><div className="kpi-v">{data.candidates}</div>
            <div className="sub">待审基线候选 {data.candidates} · 同类改动 ≥2 个项目或专家标记 · <RelLink to="/settings/rules?tab=ver">去版本与审批</RelLink>
              {" "}<Link className="u-btn sm" to="/settings/rules?tab=ver">看差异</Link></div></div>
        )}
      </div>
      <div className="ch-pair c-2-1">
        <section className="pnl pad" aria-label="三层继承">
          <h3 className="cap">三层继承</h3>
          <div className="sub">不用每个产品从头做：产品基线是“规则和选题”，文件 = 格式骨架 + 内容</div>
          <Inherit />
          <div className="sub">起步由 Agent 按本体与产品说明起草基线，产品专家只审差异（上线后补认可）；结项时程序比对终稿与基线，同类改动在 2～3 个项目出现或专家标记 → 基线新版候选，走版本与审批生效。</div>
        </section>
        <section className="pnl pad" aria-label="黄金样例">
          <div className="sb wrap"><h3 className="cap">黄金样例</h3><span className="sub">只作参照，与模板分开</span></div>
          {data.samples.length ? (
            <div className="tbl-wrap">
              <table className="tbl">
                <thead><tr><th>样例</th><th>来源</th><th>用途</th></tr></thead>
                <tbody>{data.samples.map((s) => <tr key={s.key}><td>{s.title}</td><td>{s.source || "—"}</td><td>{s.purpose || "—"}</td></tr>)}</tbody>
              </table>
            </div>
          ) : <EmptyState title="还没有黄金样例">由知识管理员随产品模板包登记（kind: sample）。</EmptyState>}
          <div className="sub">样例不参与生成；模板改版不影响样例。</div>
        </section>
      </div>
      <div className="cap">工作区</div>
      <section className="pnl pad" aria-label="页签">
        <div className="u-tabs" role="tablist" aria-label="产品页签">
          {TABS.map(([k, label]) => (
            <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "on" : undefined} onClick={() => setTab(k)}>{label}</button>
          ))}
        </div>
        {rows.length ? (
          <div className="tbl-wrap">
            <table className="tbl" aria-label={TABS.find(([k]) => k === tab)[1]}>
            <thead><tr>{cols.map(([h]) => <th key={h}>{h}</th>)}<th>层</th></tr></thead>
            <tbody>{rows.map((r, i) => <tr key={i}>{cols.map(([h, f]) => <td key={h}>{f(r)}</td>)}<td><Layer v={r.layer} /></td></tr>)}</tbody>
          </table></div>
        ) : <EmptyState title="暂无">{EMPTY[tab] || "产品配置里还没有这一项。"}</EmptyState>}
        {tab === "roles" && data.roles_note && <div className="sub">{data.roles_note}</div>}
        {tab === "outputs" && <div className="sub">产出口径统一为差距分析、符合性初判、整改建议。</div>}
      </section>
    </>
  );
}
