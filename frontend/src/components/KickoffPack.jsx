// 六期 A102 续：启动包会前版（示意 36 ③）。左：四件清单 + “请您确认”A～G（平台预填建议值与来源；同一张清单是 PPT 确认页、
// 也是会后回流页）；右栏只放待你处理的：存疑、与黄金样例差异（B61 有数据才显示）、未过的质量门。内部评审签字（D1 已签署）后一键导出。
// issue 1528 第 7 条：换成工作台外壳，页签按 v7 启动材料（待确认事项 / 资料清单 / 范围与计划确认单 / 授权与告知书 / 启动会 PPT / 预判问答）；导出编辑 = 导出全部，定稿去启动包签字。
// 接口：GET /api/projects/{code}/kickoff-pack（#828）。#1231（54-v4 m1）：两页签“材料 / 预判问答”，去旧页头；预判问答 Agent 起草（slides-qa kickoff）。建议值会上逐项确认，会后在启动会回流页点“确认 / 改为… / 待定”（A103）。
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "../api.js";
import { Loading, ProjectLoading } from "./common.jsx";
import { Drawer, PageHeader, StatusChip } from "./kit.jsx";
import ImportPanel from "./ImportPanel.jsx";
import { delivTo } from "../cockpit/navTree.js";
import { SlidesQa, WbEntry } from "./SlidesPage.jsx";
import Workbench from "./Workbench.jsx";
import { benchTabs } from "../bench/benches.js";
import { useFinal } from "../bench/useFinal.js";
import { ReadyBar } from "./StepHero.jsx";

const MISSING = "待补";
// issue 1335 / 1342：在哪确认（产品基线默认，会前可改并落库；开会时会后项自动记“待定”进离线确认表，启动会开了以后只读）
const WHERE = { on: ["会上", "ok"], after: ["会后", "warn"] };
const FORMAT = { pptx: "PPT", docx: "Word", xlsx: "Excel" };
const SINGLE = new Set(["confirm_sheet", "notice"]);
// issue 1361（54-v4 f-m1-pre）：默认只看与基线不同的项——非产品基线 / 档位规则来源、会后确认、待补；“显示全部”展开
const BASE = new Set(["产品基线", "档位规则"]);
const differs = (r) => !BASE.has(r.source) || r.where === "after" || (r.default_where && r.where !== r.default_where);
// issue 1361（54-v4 f-m1-ws）：模板结构与逐页取数来源（写法随黄金样例更新，版式由公司模板管）
const TEMPLATE = [
  ["1", "封面 · 项目名、日期、双方", "自动填"], ["2", "项目背景与目标", "取合同要点卡 + 售前纪要"],
  ["3-4", "范围与交付件", "取合同要点卡"], ["5-7", "工作方法与 5 场客户会", "按档位生成"],
  ["8-9", "调研安排与访谈日程", "取主计划"], ["10-14", "请您确认（A～G）", "取请您确认清单"],
  ["15-16", "数据保护承诺、下一步", "固定文本"],
];   // 后端可单件下载的两件；PPT 在 D1 工作台导出，资料清单 Excel 走 A107 接口（issue 2518）

// issue 2034（60-v10 p59-kickoff-pack）：确认事项分布图——A～G 每类一根条，会上定（绿）/ 会后定（琥珀），数据即本页清单
const PS = 12;   // 待确认事项每页 12 项（上一页 / 下一页）
export function ConfirmChart({ rows }) {
  const cats = [];
  rows.forEach((r) => {
    const c = cats.find((x) => x.k === r.category) || (cats.push({ k: r.category, name: r.category_name, on: 0, after: 0 }), cats.at(-1));
    c[r.where === "after" ? "after" : "on"] += 1;
  });
  const max = Math.max(1, ...cats.map((c) => c.on + c.after));
  const W = 360, rowH = 20, X0 = 96, len = W - X0 - 30;
  return (
    <svg width={W} height={cats.length * rowH + 4} viewBox={`0 0 ${W} ${cats.length * rowH + 4}`} role="img" aria-label={`确认事项分布 · ${rows.length} 项`}>
      {cats.map((c, i) => {
        const y = i * rowH + 2, a = (c.on / max) * len, b = (c.after / max) * len;
        return (
          <g key={c.k}>
            <text x="0" y={y + 13} fontSize="11" fill="var(--tx2)">{c.k} {c.name}</text>
            <rect x={X0} y={y + 3} width={a} height="12" rx="2" fill="var(--ok)"><title>{`会上定 ${c.on}`}</title></rect>
            <rect x={X0 + a} y={y + 3} width={b} height="12" rx="2" fill="var(--amber)"><title>{`会后定 ${c.after}`}</title></rect>
            <text x={X0 + a + b + 4} y={y + 13} fontSize="11" fill="var(--tx2)">{c.on + c.after}</text>
          </g>
        );
      })}
    </svg>
  );
}

export default function KickoffPack({ code }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const fin = useFinal(code, "D1");          // issue 1606：定稿按审阅分级
  const [busy, setBusy] = useState(false);
  const [members, setMembers] = useState([]);
  const navigate = useNavigate();
  const [all, setAll] = useState(false);
  const [pg, setPg] = useState(0);
  const [sign, setSign] = useState(false);       // issue 2034：登记签回（同一个导入面板，签回件按隐藏编号登记凭证）
  const [res, setRes] = useState({});            // issue 2034：会上结果（启动会各项的确认结果，按事项键取）
  useEffect(() => {
    let live = true;
    Promise.resolve().then(() => api.meetings(code))
      .then((r) => (r?.items || []).filter((x) => x.kind === "kickoff").sort((a, b) => b.id - a.id)[0])
      .then((k) => (k ? api.meeting(code, k.id) : null))
      .then((m) => { if (live && m?.items) setRes(Object.fromEntries(m.items.filter((i) => i.key).map((i) => [i.key, i]))); })
      .catch(() => {});   // 可忽略：取不到启动会只是“会上结果”列显示“会前”，不影响清单
    return () => { live = false; };
  }, [code]);
  useEffect(() => {
    api.kickoffPack(code).then(setD).catch((e) => setError(e?.status === 404 ? e : (e.message || "加载失败")));
    api.members(code).then((m) => setMembers(Array.isArray(m) ? m : [])).catch(() => setMembers([]));
  }, [code]);
  if (!d && error?.status === 404) return <ProjectLoading code={code} error={error} />;   // issue 1952：统一 404 出口
  if (!d) return <Loading error={error} />;

  const flip = async (r) => {
    setBusy(true);
    setMsg("");
    try { setD(await api.kickoffPackWhere(code, r.key, r.where === "after" ? "on" : "after")); }
    catch (e) { setMsg(e.message || "保存失败"); } finally { setBusy(false); }
  };

  const run = async (fn) => {
    setBusy(true);
    setMsg("");
    try { await fn(); } catch (e) { setMsg(e.message || "导出失败"); } finally { setBusy(false); }
  };
  const { doubts = [], golden = [], gates = [] } = d.rail || {};
  const failed = gates.filter((g) => !g.ok);
  const d1 = delivTo(code, "D1");
  const diff = d.confirm.filter(differs);
  const shown = all ? d.confirm : diff;
  const page = Math.min(pg, Math.max(0, Math.ceil(shown.length / PS) - 1));
  const result = (r) => {
    const x = res[r.key];
    if (!x) return <span className="sub">会前</span>;
    if (!x.result) return <span className="sub">未点</span>;
    return <>{x.result_name || x.result}{x.result === "change" && x.value && `：${x.value}`}</>;
  };

  // 一页签一份文件：旧页面的四件卡、模板、请您确认清单与“待你处理”各搬进对应页签
  const card = (k) => {
    const it = d.items.find((x) => x.key === k);
    if (!it) return <div className="sub">等前置：这份材料还没生成</div>;
    return (
          <section className="pnl pad" aria-label={it.name}>
            <div className="sb"><b>{it.name}</b><StatusChip tone="info">{FORMAT[it.format] || it.format}</StatusChip></div>
            <div className="sub">{it.note}</div>
            {it.key === "ppt" && <Link className="sub" to={d1}>在启动包预览 ›</Link>}
            {it.key === "materials" && ( /* issue 2518：资料清单 Excel 复用 A107 交给客户的资料清单导出（同一版式） */
              <button type="button" className="u-btn sm" disabled={busy}
                onClick={() => run(() => api.clientMaterialsXlsx(code))}>导出 Excel</button>
            )}
            {SINGLE.has(it.key) && (
              <button type="button" className="u-btn sm" disabled={busy}
                onClick={() => run(() => api.kickoffPackFile(code, it.key))}>下载</button>
            )}
          </section>
    );
  };
  const render = (k) => {
    if (k === "confirm") return (
      <>{/* issue 2583：同演示 v10.2，待你处理排在清单下方，不另起并排栅格 */}
          <section className="pad" aria-label="请您确认清单">{/* issue 2583：演示 v10.2 清单表直接在工作台里，不套面板卡片 */}
            <div className="sb">
              <h2 className="h2">{all ? `请您确认清单 · 全部 ${d.confirm.length} 项` : `与基线不同的 ${diff.length} 项`}</h2>
              <button type="button" className="u-btn sm" onClick={() => { setAll(!all); setPg(0); }}>{all ? `只看与基线不同的 ${diff.length} 项` : `显示全部 ${d.confirm.length} 项`}</button>
            </div>
            <div className="sub">平台预填建议值；这张清单就是启动会 PPT 的确认页，会后在回流页逐项确认或改写。与基线不同含会后确认项、改过在哪确认的项与待补项。{d.where_locked ? "启动会已开，会上 / 会后按开会时生成。" : "“在哪确认”可在会前改，会后项开会时自动进离线确认表。"}A～G 共 {d.confirm.length} 项 · 会上确认 {d.confirm.filter((r) => r.where !== "after").length} · 会后确认 {d.confirm.filter((r) => r.where === "after").length}</div>
            <div className="tbl-wrap">
            <table className="tbl">
              <thead><tr><th>类</th><th>事项</th><th>建议答案</th><th>定于</th><th>会上结果</th></tr></thead>{/* issue 2583：列同演示 v10.2，来源并进建议答案格 */}
              <tbody>
                {shown.slice(page * PS, page * PS + PS).map((r) => (
                  <tr key={r.key}>
                    <td>{r.category} {r.category_name}</td>
                    <td>{r.label}</td>
                    <td>{r.suggested || "—"}
                      {r.source === MISSING ? <> <StatusChip tone="warn">待补</StatusChip></> : r.source && <div className="sub">来源：{r.source}</div>}</td>
                    <td>
                      <StatusChip tone={WHERE[r.where || "on"][1]}>{WHERE[r.where || "on"][0]}</StatusChip>
                      {!d.where_locked && <button type="button" className="u-btn sm" disabled={busy} aria-label={`${r.label}改到${r.where === "after" ? "会上" : "会后"}`} onClick={() => flip(r)}>改</button>}
                      {r.why && <div className="sub">{r.why}</div>}
                      {r.default_where && r.where !== r.default_where && <div className="sub">已改（基线默认{WHERE[r.default_where][0]}）</div>}
                    </td>
                    <td>{result(r)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
            {shown.length > 0 && (
              <div className="row g8 mt6 sub" aria-label="清单分页">第 {page * PS + 1}–{Math.min(shown.length, page * PS + PS)} 项 / 共 {shown.length} 项
                <button type="button" className="u-btn sm" disabled={!page} onClick={() => setPg(page - 1)}>上一页</button>
                <button type="button" className="u-btn sm" disabled={(page + 1) * PS >= shown.length} onClick={() => setPg(page + 1)}>下一页</button>
              </div>
            )}
          </section>
        <aside className="pnl pad" aria-label="待你处理">
          <div className="cap">只放待你处理</div>
          {doubts.length > 0 && (
            <div>
              <div className="row"><StatusChip tone="warn">存疑 {doubts.length}</StatusChip></div>
              <ul className="lst">{doubts.map((x) => <li key={x.key}>{x.category} · {x.label}：会前补上或会上请客户确认</li>)}</ul>
            </div>
          )}
          {golden.length > 0 && (
            <div>
              <div className="row"><StatusChip tone="warn">与黄金样例差异 {golden.length}</StatusChip></div>
              <ul className="lst">{golden.map((x, i) => <li key={x.key || i}>{x.text || x.label}</li>)}</ul>
            </div>
          )}
          <div>
            <div className="row">
              <StatusChip tone={failed.length ? "danger" : "ok"}>质量门 {gates.length - failed.length}/{gates.length}</StatusChip>
            </div>
            {failed.length > 0 && <ul className="lst">{failed.map((g) => <li key={g.key}>未过：{g.name}</li>)}</ul>}
          </div>
          {!doubts.length && !golden.length && !failed.length && <div className="sub">没有待你处理的事项</div>}
        </aside>
      </>
    );
    if (k === "qa") return <SlidesQa code={code} stage="kickoff" title="启动会材料" />;
    if (k === "ppt") return <>
      {card("ppt")}
          <section className="pnl pad" aria-label="模板">
            <div className="sb"><h2 className="h2">模板</h2><StatusChip tone="info">来自黄金样例</StatusChip></div>
            <div className="sub">写法随黄金样例更新；版式由公司模板管；本项目改动只改本项目稿，结项时可提名为新样例。</div>
            <details className="exp">
              <summary>预览模板结构</summary>
              <div className="tbl-wrap">
                <table className="tbl">
                  <thead><tr><th>页</th><th>模板结构</th><th>本项目</th></tr></thead>
                  <tbody>{TEMPLATE.map(([pg, t, src]) => <tr key={pg}><td>{pg}</td><td>{t}</td><td className="sub">{src}</td></tr>)}</tbody>
                </table>
              </div>
            </details>
          </section>
      <WbEntry code={code} dcode="D1" what="启动会材料" />
    </>;
    return card(k);
  };

  return (
    <section className="desk" aria-label="启动会材料">
      <PageHeader title="材料" />
      {!d.export?.ready && d.export?.note && <div className="sub" role="status">{d.export.note}（<Link to={d1}>去启动包签字</Link>）</div>}
      {msg && <div className="note-amber" role="alert">{msg}</div>}
      <ReadyBar d={d} tabs={benchTabs("kick")} />{/* issue 2008：材料就绪条（60-v10 p59-kickoff-pack） */}
      <div className="pnl hero mb8" aria-label="确认事项分布">
        <ConfirmChart rows={d.confirm} />
        <div>
          <div className="cap">确认事项分布 · 会上定 {d.confirm.filter((r) => r.where !== "after").length} · 会后定 {d.confirm.filter((r) => r.where === "after").length}</div>
          <div className="sub mt6">确认单、授权书客户签回后在这里登记签回，满足关口 ①。</div>
          <div className="row g8 mt8">
            <button type="button" className="u-btn sm" onClick={() => setSign(true)}>登记签回</button>
            {d.export?.ready && <button type="button" className="u-btn sm" disabled title="启动包已签署定稿；要改先点“重开”">定稿</button>}
          </div>
        </div>
      </div>
      {sign && <Drawer title="登记签回" onClose={() => setSign(false)}><ImportPanel code={code} /></Drawer>}
      <Workbench title="启动材料" tabs={benchTabs("kick", render)} state={d.export?.ready ? "done" : "drafting"} reopen="version"
        members={members} drafter="Agent" changeTo={`/project/${code}/change`}
        guide={{ text: "会前：过一遍待确认事项（默认只看与基线不同的项），存疑会前补上；内部评审签字后会上投屏讲，会后留档才导出（自动登记）：用“导出编辑”导出全部（PPT + Word + Excel），会后在回流页逐项确认。" }}
        onExport={d.export?.ready && !busy ? () => run(() => api.kickoffPackExport(code)) : undefined}
        level={fin.level} pending={fin.pending} sections={fin.sections} bulkPassable={fin.bulkPassable} onPass={fin.onPass} selfCheck={fin.selfCheck}
        onBatchPass={fin.bulkPassable ? fin.onBatchPass : undefined} projectCode={code}
        onFinal={() => run(async () => { await fin.finalize(); navigate(d1); })} />
    </section>
  );
}
