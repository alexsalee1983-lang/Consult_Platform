// 五期 A22：写稿助手 v3——评审意见挂原文。写稿页侧栏按段显示本章的异构评审、专家驳回、客户批注（加全文意见），
// 逐条采纳 / 不采纳（不采纳写理由）；处理结果平台记下并进改稿特征（规则见 app/project/comments.py）。
// 六期 issue 1231（54-v4 MD.cmt）：客户批注另可“部分采纳”（写采纳哪部分）；source="client" 时为“批注合并”视图，
// 不分章、全部客户批注按章挂卡，导入批注后在交付件页逐条处理。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";

const TONE = { review: "c-n", expert: "c-a", client: "c-r", offline: "c-a" };   // offline：#1090 C11 离线删引用
const STATUS = { adopted: "已采纳", declined: "不采纳", partial: "部分采纳" };
const ASK = {   // 需要写说明的两种处理：[按钮, 输入框提示, 确认按钮, 已处理时说明的前缀]
  decline: ["不采纳", "不采纳的理由（必填）", "确认不采纳", "理由"],
  partial: ["部分采纳", "采纳哪部分、怎么改（必填，进修订稿）", "确认部分采纳", "采纳范围"],
};

function byChapter(items) {   // 批注合并：按章挂卡，全文的排最后
  const out = [];
  for (const it of [...items].sort((a, b) => (a.seq ?? 1e9) - (b.seq ?? 1e9))) {
    const key = it.seq === null ? "all" : `s${it.seq}`;
    let g = out.find((x) => x.key === key);
    if (!g) out.push((g = { key, label: it.seq === null ? "全文" : `第 ${it.seq} 章`, items: [] }));
    g.items.push(it);
  }
  return out;
}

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
  const [asking, setAsking] = useState("");          // "" | "decline" | "partial"
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const go = async (decision) => {
    setBusy(true);
    setError("");
    try {
      await onDispose(it.key, decision, decision === "adopt" ? "" : reason.trim());
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="kb-hit" aria-label={`意见 ${it.key}`}>
      <div className="sb">
        <span><span className={`u-chip ${TONE[it.source] || "c-n"}`}>{it.source_name}</span>
          {it.severity && <span className="sub"> {it.severity}</span>}</span>
        {it.status !== "open" && <span className="sub">{STATUS[it.status]}</span>}
      </div>
      <div>{it.text}</div>
      {it.by && <div className="sub">{it.by}</div>}
      {it.status !== "open" && it.status !== "adopted" && it.reason && <div className="sub">{ASK[it.status === "declined" ? "decline" : "partial"][3]}：{it.reason}</div>}
      {it.status === "open" && !asking && (
        <div className="row">
          <button className="u-btn sm" disabled={busy} onClick={() => go("adopt")}>采纳</button>
          {it.source === "client" && <button className="u-btn sm" disabled={busy} onClick={() => setAsking("partial")}>部分采纳</button>}
          <button className="u-btn sm" disabled={busy} onClick={() => setAsking("decline")}>不采纳</button>
        </div>
      )}
      {it.status === "open" && asking && (
        <div className="row">
          <input aria-label={ASK[asking][1].replace(/（.*）/, "")} className="inp" maxLength={500} value={reason} placeholder={ASK[asking][1]} onChange={(e) => setReason(e.target.value)} />
          <button className="u-btn sm" disabled={busy || !reason.trim()} onClick={() => go(asking)}>{ASK[asking][2]}</button>
          <button className="u-btn sm" disabled={busy} onClick={() => setAsking("")}>取消</button>
        </div>
      )}
      {error && <div className="err" role="alert">{error}</div>}
    </div>
  );
}

export default function CommentsPanel({ code, dcode, seq, source = "", refresh = 0 }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    setError("");
    try {
      setData(await api.comments(code, dcode));
    } catch (e) {
      setError(e.message);
    }
  }, [code, dcode, refresh]);   // eslint-disable-line react-hooks/exhaustive-deps -- refresh：导入批注后重读
  useEffect(() => { setData(null); load(); }, [load]);

  const dispose = async (key, decision, reason) => {
    const row = await api.disposeComment(code, dcode, key, decision, reason);
    setData((d) => ({ ...d, items: d.items.map((x) => (x.key === key ? row : x)) }));
  };
  const merge = source === "client";
  const gs = !data ? [] : merge ? byChapter(data.items.filter((x) => x.source === "client")) : groups(data.items, seq);
  const open = gs.reduce((n, g) => n + g.items.filter((x) => x.status === "open").length, 0);
  const title = merge ? "批注合并" : "评审意见";
  if (merge && data && !gs.length) return null;
  return (
    <section className="pnl pad kb-side" aria-label={title}>
      <div className="sb"><h3 className="h2 fs3">{title}</h3>
        {data && <span className="sub">{merge ? (open ? `客户批注待处理 ${open} 条：逐条采纳 / 部分采纳 / 不采纳` : "客户批注已全部处理")
          : open ? `本章待处理 ${open} 条` : "本章没有待处理意见"}</span>}</div>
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
