// 六期 A102 续：启动包会前版（示意 36 ③）。左：四件清单 + “请您确认”A～G（平台预填建议值与来源；同一张清单是 PPT 确认页、
// 也是会后回流页）；右栏只放待你处理的：存疑、与黄金样例差异（B61 有数据才显示）、未过的质量门。内部评审签字（D1 已签署）后一键导出。
// 接口：GET /api/projects/{code}/kickoff-pack（#828）。#1231（54-v4 m1）：两页签“材料 / 预判问答”，去旧页头；预判问答 Agent 起草（slides-qa kickoff）。建议值会上逐项确认，会后在启动会回流页点“确认 / 改为… / 待定”（A103）。
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { Loading } from "./common.jsx";
import { StatusChip } from "./kit.jsx";
import { delivTo } from "../cockpit/navTree.js";
import { SlidesQa, TABS } from "./SlidesPage.jsx";

const MISSING = "待补";
// issue 1335 / 1342：在哪确认（产品基线默认，会前可改并落库；开会时会后项自动记“待定”进离线确认表，启动会开了以后只读）
const WHERE = { on: ["会上", "ok"], after: ["会后", "warn"] };
const FORMAT = { pptx: "PPT", docx: "Word", xlsx: "Excel" };
const SINGLE = new Set(["confirm_sheet", "notice"]);   // 后端可单件下载的两件；PPT 在 D1 页预览导出，资料清单随 A107 版式接入

export default function KickoffPack({ code }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState("mat");
  useEffect(() => {
    api.kickoffPack(code).then(setD).catch((e) => setError(e.message || "加载失败"));
  }, [code]);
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

  return (
    <section className="desk" aria-label="启动会材料">
      <div className="tabs" role="tablist" aria-label="启动会材料页签">
        {TABS.map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{label}</button>
        ))}
      </div>
      {tab === "qa" && <SlidesQa code={code} stage="kickoff" title="启动会材料" />}
      {tab === "mat" && <>
      <div className="row">
        <span className="sub">四件会前材料与“请您确认”清单；内部评审签字后会上投屏讲，会后留档才导出（自动登记）</span>
        <button type="button" className="btnp" disabled={!d.export?.ready || busy}
          onClick={() => run(() => api.kickoffPackExport(code))}>导出全部（PPT + Word + Excel）</button>
      </div>
      {!d.export?.ready && d.export?.note && <div className="sub" role="status">{d.export.note}（<Link to={d1}>去启动包签字</Link>）</div>}
      {msg && <div className="note-amber" role="alert">{msg}</div>}

      <div className="grid-main">
        <div className="desk">
          <section className="pnl pad" aria-label="四件清单">
            <h2 className="h2">四件清单</h2>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))", gap: 10 }}>
              {d.items.map((it) => (
                <div key={it.key} className="pnl pad" aria-label={it.name}>
                  <div className="sb"><b>{it.name}</b><StatusChip tone="info">{FORMAT[it.format] || it.format}</StatusChip></div>
                  <div className="sub">{it.note}</div>
                  {it.key === "ppt" && <Link className="sub" to={d1}>在启动包预览 ›</Link>}
                  {SINGLE.has(it.key) && (
                    <button type="button" className="btn sm" disabled={busy}
                      onClick={() => run(() => api.kickoffPackFile(code, it.key))}>下载</button>
                  )}
                </div>
              ))}
            </div>
          </section>

          <section className="pnl pad" aria-label="请您确认清单">
            <h2 className="h2">请您确认清单</h2>
            <div className="sub">平台预填建议值；这张清单就是启动会 PPT 的确认页，会后在回流页逐项确认或改写。{d.where_locked ? "启动会已开，会上 / 会后按开会时生成。" : "“在哪确认”可在会前改，会后项开会时自动进离线确认表。"}会上确认 {d.confirm.filter((r) => r.where !== "after").length} · 会后确认 {d.confirm.filter((r) => r.where === "after").length}</div>
            <div className="tbl-wrap">
            <table className="tbl">
              <thead><tr><th>类别</th><th>确认事项</th><th>建议值</th><th>在哪确认</th><th>来源</th></tr></thead>
              <tbody>
                {d.confirm.map((r) => (
                  <tr key={r.key}>
                    <td>{r.category} {r.category_name}</td>
                    <td>{r.label}</td>
                    <td>{r.suggested || "—"}</td>
                    <td>
                      <StatusChip tone={WHERE[r.where || "on"][1]}>{WHERE[r.where || "on"][0]}</StatusChip>
                      {!d.where_locked && <button type="button" className="btn sm" disabled={busy} aria-label={`${r.label}改到${r.where === "after" ? "会上" : "会后"}`} onClick={() => flip(r)}>改</button>}
                      {r.why && <div className="sub">{r.why}</div>}
                      {r.default_where && r.where !== r.default_where && <div className="sub">已改（基线默认{WHERE[r.default_where][0]}）</div>}
                    </td>
                    <td>{r.source === MISSING ? <StatusChip tone="warn">待补</StatusChip> : <span className="sub">{r.source}</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          </section>
        </div>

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
      </div>
      </>}
    </section>
  );
}
