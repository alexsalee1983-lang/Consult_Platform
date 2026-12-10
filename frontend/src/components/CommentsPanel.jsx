// 五期 A22：写稿助手 v3——评审意见挂原文。写稿页侧栏按段显示本章的异构评审、专家驳回、客户批注（加全文意见），
// 逐条采纳 / 不采纳（不采纳写理由）；处理结果平台记下并进改稿特征（规则见 app/project/comments.py）。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";

const TONE = { review: "c-n", expert: "c-a", client: "c-r", offline: "c-a" };   // offline：#1090 C11 离线删引用
const STATUS = { adopted: "已采纳", declined: "不采纳" };

function groups(items, seq) {
  const out = [];
  const add = (key, label, it) => {
    let g = out.find((x) => x.key === key);
    if (!g) out.push((g = { key, label, items: [] }));
    g.items.push(it);
  };
  for (const it of items) {
    if (it.seq === seq) {
      if (it.para === null) add("sec", "本章（未定位到段）", it);
      else add(`p${it.para}`, `第 ${it.para + 1} 段：${it.para_excerpt}…`, it);
    } else if (it.seq === null) add("all", "全文", it);
  }
  return out;
}

function Item({ it, onDispose }) {
  const [reason, setReason] = useState("");
  const [declining, setDeclining] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const go = async (decision) => {
    setBusy(true);
    setError("");
    try {
      await onDispose(it.key, decision, decision === "decline" ? reason.trim() : "");
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="kb-hit" aria-label={`意见 ${it.key}`}>
      <div className="sb">
        <span><span className={`chip ${TONE[it.source] || "c-n"}`}>{it.source_name}</span>
          {it.severity && <span className="sub"> {it.severity}</span>}</span>
        {it.status !== "open" && <span className="sub">{STATUS[it.status]}</span>}
      </div>
      <div>{it.text}</div>
      {it.by && <div className="sub">{it.by}</div>}
      {it.status === "declined" && it.reason && <div className="sub">理由：{it.reason}</div>}
      {it.status === "open" && !declining && (
        <div className="row">
          <button className="btn sm" disabled={busy} onClick={() => go("adopt")}>采纳</button>
          <button className="btn sm" disabled={busy} onClick={() => setDeclining(true)}>不采纳</button>
        </div>
      )}
      {it.status === "open" && declining && (
        <div className="row">
          <input aria-label="不采纳的理由" className="inp" maxLength={500} value={reason} placeholder="不采纳的理由（必填）" onChange={(e) => setReason(e.target.value)} />
          <button className="btn sm" disabled={busy || !reason.trim()} onClick={() => go("decline")}>确认不采纳</button>
          <button className="btn sm" disabled={busy} onClick={() => setDeclining(false)}>取消</button>
        </div>
      )}
      {error && <div className="err" role="alert">{error}</div>}
    </div>
  );
}

export default function CommentsPanel({ code, dcode, seq }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    setError("");
    try {
      setData(await api.comments(code, dcode));
    } catch (e) {
      setError(e.message);
    }
  }, [code, dcode]);
  useEffect(() => { setData(null); load(); }, [load]);

  const dispose = async (key, decision, reason) => {
    const row = await api.disposeComment(code, dcode, key, decision, reason);
    setData((d) => ({ ...d, items: d.items.map((x) => (x.key === key ? row : x)) }));
  };
  const gs = data ? groups(data.items, seq) : [];
  const open = gs.reduce((n, g) => n + g.items.filter((x) => x.status === "open").length, 0);
  return (
    <section className="pnl pad kb-side" aria-label="评审意见">
      <div className="sb"><h3 className="h2 fs3">评审意见</h3>
        {data && <span className="sub">{open ? `本章待处理 ${open} 条` : "本章没有待处理意见"}</span>}</div>
      {error && <div className="err" role="alert">{error}</div>}
      {data && gs.length === 0 && <div className="sub">本章没有评审意见、专家驳回或客户批注</div>}
      {gs.map((g) => (
        <div key={g.key} className="kb-side" aria-label={g.label}>
          <div className="cap">{g.label}</div>
          {g.items.map((it) => <Item key={it.key} it={it} onDispose={dispose} />)}
        </div>
      ))}
    </section>
  );
}
