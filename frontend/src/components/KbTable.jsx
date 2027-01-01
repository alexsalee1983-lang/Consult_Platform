// 六期 #2163（总成 6.0 第 6 条 / 走查 C4、F.5 批量条）：知识中心公用列表组件。
// 缺口、条目、例外清单、归档候选、待挂载池（低置信标签）共用：筛选 / 搜索 / 页码写进地址（2.4，刷新或分享不丢）、
// 关键词走本地索引（kbList.js，300 行 ≤100ms）、每页 50 行、批量条（选中 ≥1 行出现，动作去向按 6.10，超过 50 条二次确认，
// 结果“成功 N · 失败 N（查看）”）。各页只给列、行和批量按钮。
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api.js";
import { buildIndex, KB_PAGE, pageOf, readList, searchIndex, writeList } from "../kbList.js";
import { BatchBar, confirmBig, PickAll, PickOne, useSelection } from "./ListTools.jsx";

// rows：已取到的全部行；text：可搜文本；filters：[[编号, 名称, 判定]]（可无）；prefix：同页多表时区分地址参数
export function useKbList({ rows, text, filters = null, defaultFilter = "", prefix = "" }) {
  const [params, setParams] = useSearchParams();
  const st = readList(params, prefix, defaultFilter || filters?.[0]?.[0] || "");
  const flt = filters ? filters.find((x) => x[0] === st.f) || filters[0] : null;
  const all = rows || [];
  const base = flt ? all.filter(flt[2]) : all;
  const matched = text ? searchIndex(buildIndex(base, text), st.q) : base;
  const pg = pageOf(matched, st.p);
  const dflt = defaultFilter || filters?.[0]?.[0] || "";
  const set = (next, replace) => setParams((cur) => writeList(cur, prefix, next, dflt), { replace });
  return {
    ...pg,
    q: st.q,
    f: flt?.[0] || "",
    filters: filters ? filters.map(([id, label, fn]) => ({ id, label, n: all.filter(fn).length })) : null,
    matched,
    setQ: (v) => set({ q: v }, true),          // 敲字 replace，不堆历史
    setF: (v) => set({ f: v }, false),         // 切筛选、翻页 push（A187）
    setPage: (n) => set({ p: n }, false),
  };
}

// #2566（总成 v3.7 6.1、附录 H.2）：服务端分页版——筛选、搜索、页码仍写进地址，取数交给 load({ f, q, offset, limit })，
// 接口回 { items, offset, total }；旧接口回数组时按“本页满 50 条就还有下一页”降级。筛选芯片只给当前筛选的条数（总数来自服务端）
export function useKbServerList({ load, filters = null, defaultFilter = "", prefix = "", off = false }) {
  const [params, setParams] = useSearchParams();
  const dflt = defaultFilter || filters?.[0]?.[0] || "";
  const st = readList(params, prefix, dflt);
  const f = filters ? (filters.find((x) => x[0] === st.f) || filters[0])[0] : "";
  const want = Math.max(1, Math.floor(Number(st.p)) || 1);
  const [res, setRes] = useState(undefined);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (off) return undefined;
    let live = true;
    setRes(undefined);
    const offset = (want - 1) * KB_PAGE;
    const t = setTimeout(() => {
      Promise.resolve().then(() => load({ f, q: st.q, offset, limit: KB_PAGE })).then((r) => {
        if (!live) return;
        const rows = Array.isArray(r) ? r : r?.items || [];
        const total = Array.isArray(r) ? offset + rows.length + (rows.length === KB_PAGE ? 1 : 0) : Number(r?.total) || 0;
        setRes({ rows, total, offset });
      }).catch(() => live && setRes(null));
    }, st.q ? 250 : 0);   // 敲字停 250ms 再取，不逐字请求
    return () => { live = false; clearTimeout(t); };
  }, [f, st.q, want, off, tick]); // eslint-disable-line react-hooks/exhaustive-deps
  const rows = res?.rows || [];
  const total = res ? res.total : 0;
  const pages = Math.max(1, Math.ceil(total / KB_PAGE));
  const from = rows.length ? (res.offset || 0) + 1 : 0;
  const set = (next, replace) => setParams((cur) => writeList(cur, prefix, next, dflt), { replace });
  return {
    rows, matched: rows, total, pages, page: want, from, to: from ? from + rows.length - 1 : 0, state: res,
    q: st.q, f,
    filters: filters ? filters.map(([id, label]) => ({ id, label, n: id === f && res ? total : null })) : null,
    setQ: (v) => set({ q: v }, true),
    setF: (v) => set({ f: v }, false),
    setPage: (n) => set({ p: n }, false),
    reload: () => setTick((n) => n + 1),
  };
}

// 批量退回 / 转派的一句理由与转给谁（缺口、条目共用）；退回理由必填
export function BatchForm({ mode, busy, onSubmit, onCancel }) {
  const [people, setPeople] = useState([]);
  const [to, setTo] = useState("");
  const [reason, setReason] = useState("");
  useEffect(() => {
    if (mode !== "reassign") return;
    api.kbGapAssignees().then((d) => { setPeople(d.people || []); setTo(d.people?.[0]?.username || ""); }).catch(() => setPeople([]));
  }, [mode]);
  const ok = mode === "return" ? !!reason.trim() : !!to;
  return (
    <span className="row g6 wrap" aria-label={mode === "reassign" ? "批量转派" : "批量退回"}>
      {mode === "reassign" && (
        <select className="inp sm" aria-label="转给" value={to} onChange={(e) => setTo(e.target.value)}>
          {people.map((p) => <option key={p.username} value={p.username}>{p.name} · {p.roles.join("、")}</option>)}
        </select>
      )}
      <input className="inp sm" aria-label="一句理由" maxLength={200} placeholder={mode === "return" ? "一句理由（必填）" : "一句理由"}
        value={reason} onChange={(e) => setReason(e.target.value)} />
      <button type="button" className="u-btn sm pri" disabled={busy || !ok}
        onClick={() => onSubmit({ ...(mode === "reassign" ? { to } : {}), reason: reason.trim() })}>{mode === "reassign" ? "转派" : "退回"}</button>
      <button type="button" className="u-btn sm ghost" onClick={onCancel}>取消</button>
    </span>
  );
}

// 批量执行：二次确认（>50）→ 调接口 → 结果进批量条 → 清选择 → 通知页面重取。
// fn 返回 { ok: 条数, fail: [说明] } 或一句话
export function useBatchRun(sel, onDone) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const run = async (verb, n, fn) => {
    if (!(await confirmBig(n, verb))) return false;
    setBusy(true);
    setMsg("");
    try {
      const r = await fn();
      setMsg(typeof r === "string" ? r : { verb, ok: r.ok, fail: r.fail || [] });
      sel.clear();
      onDone?.();
      return true;
    } catch (e) {
      setMsg(e.message || "提交失败");
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { busy, msg, run, setMsg };
}

/*
  list：useKbList() 的结果；label：表的 aria-label；head：表头单元格；row(r, pick)：一行（pick 为勾选格，不可批量时为 null）
  rowKey(r)：行键；pickable(r)：可勾选（不给即不出勾选列）；actions：批量条按钮名（没选时置灰常驻，v10；选中 ≥1 才出“批量操作”条，F.5）；
  batch({ ids, rows, run, busy })：选中后批量条里的按钮；search：{ label, placeholder }（不给不出搜索框）
*/
export default function KbTable({
  list, label, head, row, rowKey, pickable = null, actions = [], batch = null, search = null, unit = "条",
  tools = null, empty = null, onDone = null, pickAllLabel = "全选当前筛选结果", pickLabel = (r) => `选择 ${rowKey(r)}`,
}) {
  const keys = pickable ? list.matched.filter(pickable).map(rowKey) : [];
  const sel = useSelection(keys);
  const b = useBatchRun(sel, onDone);
  const picking = !!pickable;
  const byKey = new Map(list.matched.map((r) => [rowKey(r), r]));
  const ids = [...sel.picked];
  return (
    <>
      {(list.filters || search || tools) && (
        <div className="row g6 wrap mb8" aria-label="列表筛选">
          {list.filters?.map((x) => (
            <button key={x.id} type="button" className={`u-btn sm${list.f === x.id ? " on" : ""}`} aria-pressed={list.f === x.id}
              onClick={() => list.setF(x.id)}>{x.n == null ? x.label : `${x.label} ${x.n}`}</button>
          ))}
          {search && <input className="inp sm" type="search" aria-label={search.label} placeholder={search.placeholder}
            value={list.q} onChange={(e) => list.setQ(e.target.value)} />}
          {tools}
        </div>
      )}
      {picking && batch && (sel.count > 0 || b.msg ? (
        <BatchBar sel={sel} msg={b.msg}>{sel.count > 0 && batch({ ids, rows: ids.map((k) => byKey.get(k)), run: b.run, busy: b.busy })}</BatchBar>
      ) : (
        <div className="row g6 wrap mb8" aria-label="批量条">
          <b>已选 0 项</b><span className="sub">勾选后可批量处理</span>
          {actions.map((t) => <button key={t} type="button" className="u-btn sm" disabled title="先勾选要处理的行">{t}</button>)}
        </div>
      ))}
      <div className="tbl-wrap">
        <table className="tbl" aria-label={label}>
          <thead><tr>{picking && <th className="pick"><PickAll sel={sel} label={pickAllLabel} /></th>}{head}</tr></thead>
          <tbody>
            {list.rows.map((r) => row(r, picking
              ? <td className="pick">{pickable(r) && <PickOne sel={sel} k={rowKey(r)} label={pickLabel(r)} />}</td> : null))}
          </tbody>
        </table>
      </div>
      {!list.rows.length && empty}
      <div className="row g6 mt6" aria-label="分页">
          <button type="button" className="u-btn sm" disabled={list.page <= 1} onClick={() => list.setPage(list.page - 1)}>上一页</button>
          <span className="sub">第 {list.page} / {list.pages} 页 · 共 {list.total} {unit}{list.total ? `（第 ${list.from}–${list.to} ${unit}）` : ""}</span>
          <button type="button" className="u-btn sm" disabled={list.page >= list.pages} onClick={() => list.setPage(list.page + 1)}>下一页</button>
      </div>
    </>
  );
}
