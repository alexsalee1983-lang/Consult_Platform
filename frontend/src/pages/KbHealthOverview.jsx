import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { useKbMeta } from "../components/kb.jsx";
import { DIM_KEYS, DIM_LABELS, blockTexts, cellKey, cellState, cellTitle, missingLabel, parseCellKey, rateTone } from "../kbHealthDims.js";

// 六期 A64（知识中心整体架构定稿 v3.2 4.1、4.2、12.1）：知识健康主视图顶部——各产品近期可写率 +
// 产品 × 12 个统一控制域热力格（格内最差一维分数，⛔不能写角标），点格子看缺什么，三维折叠在后。
// 只放结果和人要补的缺口，Agent 与后台过程不上图；分数只说明知识够不够支撑差距分析与整改建议。
const TONE = { green: "ok", orange: "amber", red: "crim" };

function firstBlocked(d) {
  for (const [p, row] of Object.entries(d.cells)) {
    for (const dom of d.domains) if (cellState(row[dom.key]).kind === "blocked") return [p, dom.key];
  }
  return null;
}

function Detail({ product, domain, cell }) {
  const st = cellState(cell);
  const head = <div className="row" style={{ flexWrap: "wrap" }}><b>{product} × {domain}</b>
    <span className={`legend ${st.cls}`}>{st.label}{st.kind !== "na" ? ` · ${cell.score}` : ""}</span></div>;
  if (st.kind === "na") return <>{head}<div className="sub">这个产品视图不涉及这个控制域，不计分。</div></>;
  const reasons = blockTexts(cell);
  const miss = cell.required_missing || [];
  return (
    <>
      {head}
      {reasons.map((t) => <div key={t} className="sub" style={{ color: "var(--crim)" }}>{t}</div>)}
      {miss.length > 0 ? (
        <div>
          <div className="cap">缺什么（必填 {cell.required_missing_count}）</div>
          <ul className="lst" aria-label="缺什么">
            {miss.map((m) => { const x = missingLabel(m); return <li key={m}><span className="mono">{x.control}</span> {x.what}</li>; })}
          </ul>
          {cell.required_missing_count > miss.length && <div className="sub">只列前 {miss.length} 项</div>}
        </div>
      ) : st.kind === "green" ? <div className="sub">三维都达标，没有缺的。</div>
        : <div className="sub">必填不缺；看下面三维哪一维偏低。</div>}
      <details open={st.kind !== "green"}>
        <summary className="sub">三维（最差：{DIM_LABELS[cell.worst]} {cell.score}，格内显示 {cell.score}）</summary>
        <div aria-label="三维" style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 6 }}>
          {DIM_KEYS.map((k) => (
            <div key={k}>
              <span className="dim-n">{DIM_LABELS[k]} {cell.dims[k]}</span>
              <div className="hbar"><i style={{ width: `${cell.dims[k]}%`, background: `var(--${TONE[cell.dim_colors?.[k]] || "tx3"})` }} /></div>
            </div>
          ))}
          <div className="sub">本格含 {cell.controls} 个控制项</div>
        </div>
      </details>
    </>
  );
}

export default function KbHealthOverview() {
  const meta = useKbMeta();
  const [params, setParams] = useSearchParams();
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { api.kbHealthDims().then(setD).catch(setError); }, []);
  if (!d) return <Loading error={error} />;

  const name = (p) => meta?.products?.[p] || "";
  const full = (p) => (name(p).startsWith(p) ? name(p) : `${p} ${name(p)}`.trim());
  const products = Object.keys(d.cells);
  const domName = Object.fromEntries(d.domains.map((x) => [x.key, x.name]));
  const want = parseCellKey(params.get("cell"));
  const sel = want && d.cells[want[0]] && domName[want[1]] ? want : firstBlocked(d);
  const pick = (p, k) => { const next = new URLSearchParams(params); next.set("cell", cellKey(p, k)); setParams(next, { replace: true }); };

  return (
    <>
      <div className="kpis" aria-label="近期可写率">
        {d.writable.map((w) => (
          <div key={w.product} className="pnl pad" style={{ gap: 4 }}>
            <div className="cap">{full(w.product)}</div>
            <div className="kpi-v" style={rateTone(w.rate) ? { color: `var(--${rateTone(w.rate)})` } : undefined}>{w.rate === null ? "—" : `${w.rate}%`}</div>
            <div className="sub">近期可写率 · {w.writable}/{w.chapters} 章
              {w.basis === "all" ? <> · <span style={{ color: "var(--cyan)" }}>无近期项目，按全量</span></> : ` · 近期项目 ${w.recent_projects} 个`}</div>
          </div>
        ))}
      </div>
      <section className="pnl pad" aria-label="热力图说明">
        <span className="row sub" style={{ gap: 10, flexWrap: "wrap" }}>
          <span className="legend hc-g">够写（三维都达标）</span>
          <span className="legend hc-o">能写，有短板（必填有缺最高到此色）</span>
          <span className="legend hc-r">能写但把握不大</span>
          <span className="legend hc-r hc-x">⛔不能写 · 依据作废，或近期项目要用的必填缺</span>
          <span className="legend hc-n">不需要</span>
          <span>格内数字 = 最差一维得分（0～100）</span>
        </span>
        <div className="hm-wrap">
          <div style={{ overflowX: "auto" }}>
            <table className="hm" aria-label="知识健康热力图">
              <thead><tr><th />{d.domains.map((x) => <th key={x.key}>{x.name}</th>)}</tr></thead>
              <tbody>
                {products.map((p) => (
                  <tr key={p}>
                    <th className="hm-p">{p}<div className="sub">{name(p)}</div></th>
                    {d.domains.map((x) => {
                      const cell = d.cells[p][x.key];
                      const st = cellState(cell);
                      if (st.kind === "na") return <td key={x.key}><div className="hc hc-n">不需要</div></td>;
                      const on = sel && sel[0] === p && sel[1] === x.key;
                      return (
                        <td key={x.key}>
                          <button type="button" className={`hc ${st.cls}${on ? " sel" : ""}`} aria-pressed={on}
                            aria-label={`${p} × ${x.name}`} title={cellTitle(p, x.name, cell)} onClick={() => pick(p, x.key)}>
                            {st.kind === "blocked" && <span className="hc-stop">⛔不能写</span>}{cell.score}
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <aside className="pnl pad" aria-label="格子详情" style={{ background: "var(--s2)" }}>
            {sel ? <Detail product={sel[0]} domain={domName[sel[1]]} cell={d.cells[sel[0]][sel[1]]} />
              : <div className="sub">点格子看三维和缺什么。</div>}
          </aside>
        </div>
        <div className="sub">行 = 产品视图，列 = 统一控制域；三维（够不够、新不新、靠不靠谱）最差一维定颜色。
          规则版本 <span className="mono">{d.rules_version}</span> · 控制项本体 <span className="mono">{d.ontology_version}</span> · 近期项目指 {d.recent_days} 天内立项或在办。
          知识健康只说明知识够不够支撑差距分析与整改建议。</div>
        {d.errors.length > 0 && (
          <ul className="lst">{d.errors.map((e) => <li key={e.product} className="err">{e.product} 产品视图配置有误：{e.error}</li>)}</ul>
        )}
      </section>
    </>
  );
}
