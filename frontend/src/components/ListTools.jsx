// 六期 A200（issue 1444）：列表页工具条——保存视图、密度切换；批量操作的选择框与批量条。纯函数在 listTools.js。
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { useAuth } from "../auth.jsx";
import {
  applyView, BIG_BATCH, DENSITIES, loadDensity, loadViews, pickState, removeView, saveDensity, rangeKeys, saveView, toggleKey, VIEW_NAME_MAX, viewQuery,
} from "../listTools.js";
import { isTyping } from "../hotkeys.js";
import { askConfirm } from "./ConfirmDialog.jsx";

export function applyDensity(d) {
  if (typeof document !== "undefined") document.documentElement.dataset.density = d;
}

export function DensityToggle({ label = "列表密度" }) {
  const [d, setD] = useState(loadDensity);
  useEffect(() => { applyDensity(d); }, [d]);
  return (
    <div className="u-seg" role="group" aria-label={label}>
      {DENSITIES.map(([k, label]) => (
        <button key={k} type="button" className={d === k ? "on" : undefined} aria-pressed={d === k}
          onClick={() => setD(saveDensity(k))}>{label}</button>
      ))}
    </div>
  );
}

// page：页面标识；keys：本页写在地址里的筛选参数。视图只存本人浏览器，按账号分开。
export function SavedViews({ page, keys }) {
  const user = useAuth()?.user;
  const scope = `${user?.username || "anon"}.${page}`;
  const [params, setParams] = useSearchParams();
  const [views, setViews] = useState(() => loadViews(scope));
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  useEffect(() => { setViews(loadViews(scope)); }, [scope]);
  const cur = viewQuery(params, keys);
  const active = views.find((v) => v.q === cur)?.name || "";
  const pick = (n) => {
    const v = views.find((x) => x.name === n);
    setParams(applyView(params, keys, v ? v.q : ""));   // 切视图算换页面状态，push（A187 约定）
  };
  const save = (e) => {
    e.preventDefault();
    if (!name.trim()) return;
    setViews(saveView(scope, name, cur));
    setNaming(false);
    setName("");
  };
  return (
    <div className="row g6 wrap" aria-label="保存视图">
      <span className="sub">视图</span>
      <select className="sm" aria-label="已存视图" value={active} onChange={(e) => pick(e.target.value)}>
        <option value="">{cur && !active ? "当前筛选（未保存）" : "默认（不筛选）"}</option>
        {views.map((v) => <option key={v.name} value={v.name}>{v.name}</option>)}
      </select>
      {naming ? (
        <form className="row g6" onSubmit={save}>
          <input className="inp sm" aria-label="视图名称" maxLength={VIEW_NAME_MAX} placeholder="给这组筛选起个名" autoFocus
            value={name} onChange={(e) => setName(e.target.value)} />
          <button type="submit" className="u-btn sm pri" disabled={!name.trim()}>保存</button>
          <button type="button" className="u-btn sm ghost" onClick={() => setNaming(false)}>取消</button>
        </form>
      ) : (
        <button type="button" className="u-btn sm" disabled={!cur || !!active} title={cur ? "把当前筛选存成视图，只存在本机浏览器" : "先选筛选条件"}
          onClick={() => setNaming(true)}>保存当前视图</button>
      )}
      {active && <button type="button" className="u-btn sm ghost" onClick={() => setViews(removeView(scope, active))}>删除视图</button>}
    </div>
  );
}

// 列表页顶部工具条：视图 + 密度
export function ListBar({ page, keys, children }) {
  return (
    <div className="row g10 wrap list-bar" aria-label="列表工具">
      <SavedViews page={page} keys={keys} />
      <span className="f1" />
      {children}
      <DensityToggle />
    </div>
  );
}

// 选择：keys 是当前可选行的键（即当前筛选结果）；不在 keys 里的已选项自动不算
// issue 1762（总成 F.5 批量条）：Shift+点击区间选（从上一次点的那行到这一行，都设成这一行的新状态）；
// 不在输入框时 Ctrl/⌘+A 选中当前筛选结果。
export function useSelection(keys) {
  const [picked, setPicked] = useState(() => new Set());
  const anchor = useRef(null);
  const keysRef = useRef(keys);
  keysRef.current = keys;
  const live = new Set(keys.filter((k) => picked.has(k)));
  const any = keys.length > 0;
  useEffect(() => {
    if (!any) return undefined;
    const onKey = (e) => {
      if (!(e.ctrlKey || e.metaKey) || String(e.key).toLowerCase() !== "a" || e.defaultPrevented || isTyping(e.target)) return;
      e.preventDefault();
      setPicked(new Set(keysRef.current));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [any]);
  return {
    picked: live,
    count: live.size,
    total: keys.length,
    state: pickState(live, keys),
    toggle: (k, shift = false) => {
      const from = shift && anchor.current !== null ? keys.indexOf(anchor.current) : -1;
      const to = keys.indexOf(k);
      anchor.current = k;
      setPicked((p) => (from < 0 || to < 0 ? toggleKey(p, k) : rangeKeys(p, keys, from, to, !p.has(k))));
    },
    setAll: (on) => setPicked(on ? new Set(keys) : new Set()),
    clear: () => setPicked(new Set()),
  };
}

export function PickAll({ sel, label = "全选本页" }) {
  return (
    <input type="checkbox" aria-label={label} checked={sel.state === "all"} disabled={!sel.total}
      ref={(el) => { if (el) el.indeterminate = sel.state === "some"; }}
      onChange={(e) => sel.setAll(e.target.checked)} />
  );
}

export function PickOne({ sel, k, label }) {
  return <input type="checkbox" aria-label={label} checked={sel.picked.has(k)} title="Shift+点击区间选"
    onChange={(e) => sel.toggle(k, !!e.nativeEvent?.shiftKey)} />;
}

// 超过 BIG_BATCH 条二次确认：标题问句，主按钮写动作名（F.9）
export async function confirmBig(n, action) {
  if (n <= BIG_BATCH) return true;
  return !!(await askConfirm({ title: `对 ${n} 项执行“${action}”？`, risk: `一次处理超过 ${BIG_BATCH} 项，请确认范围无误。`, okText: action }));
}

// msg：一句话，或 batchResult() 给的 { verb, ok, fail: [说明] }——显示“成功 N · 失败 N（查看）”
export function BatchMsg({ msg }) {
  if (!msg) return null;
  if (typeof msg === "string") return <span className="sub" role="status">{msg}</span>;
  return (
    <span className="sub row g6" role="status">
      <span>{msg.verb}：成功 {msg.ok} · 失败 {msg.fail.length}</span>
      {msg.fail.length > 0 && (
        <details className="batch-fail">
          <summary>查看</summary>
          <ul aria-label="失败明细">{msg.fail.map((f, i) => <li key={i}>{f}</li>)}</ul>
        </details>
      )}
    </span>
  );
}

export function BatchBar({ sel, msg, children }) {
  if (!sel.count && !msg) return null;
  return (
    <div className="batch-bar row g8 wrap" role="region" aria-label="批量操作">
      {sel.count > 0 && <>
        <b>已选 {sel.count} 项</b>
        <span className="sub" aria-hidden="true">·</span>
        {children}
        <span className="sub" aria-hidden="true">·</span>
        <button type="button" className="u-btn sm ghost" onClick={sel.clear}>取消选择</button>
      </>}
      <BatchMsg msg={msg} />
    </div>
  );
}
