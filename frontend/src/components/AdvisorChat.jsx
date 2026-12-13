// 五期 A63 顾问对话 v2（docs/交付链人机分工与页面.md 第八节，示意 24）：抽屉与全屏共用的对话区。
// 不选 Agent：新对话只带当前页，平台路由；会改变东西的回复下带“要你确认才落地”卡，确认后进归属地，对话不直接改交付件。
// 公司知识问答（无项目）见 KbAsk：只用公司知识库，答案附依据原文卡（编号、版本、出处）。
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api, sendMessage } from "../api.js";
import { FeedbackKeys, useKbFeedback } from "./KbFeedback.jsx";
import { delivName } from "../delivNames.js";   // 六期 #920：界面只写中文名

const fromServer = (m) => (m.role === "user" ? { role: "user", content: m.content }
  : { role: "ai", id: m.id, content: m.content, interrupted: m.status && m.status !== "ok", references: m.references || [] });

// 依据原文卡：条目编号、版本、出处；项目对话里可标“有用 / 过时 / 不对”（三期 B29）
export function SourceCards({ refs, code, messageId }) {
  const fb = useKbFeedback(code, code && messageId && refs?.length ? { message_id: messageId } : null);
  if (!refs || refs.length === 0) return null;
  return (
    <details className="refs" aria-label="依据原文卡" style={{ display: "block" }}>
      <summary className="sub">依据 {refs.length} 条（点开看原文出处）</summary>
      {refs.map((r) => (
        <div key={r.doc_id} className="row" style={{ gap: 6, flexWrap: "wrap", marginTop: 4 }}>
          <span className="ref" title={r.heading || r.title}>
            <span className="mono">{r.doc_id}</span>{r.version ? ` v${r.version}` : ""} {r.title}{r.heading ? ` · ${r.heading}` : ""}
          </span>
          {r.citation && <span className="sub">出处：{r.citation}</span>}
          {code && messageId && <FeedbackKeys docId={r.doc_id} fb={fb} />}
        </div>
      ))}
    </details>
  );
}

// 严格档（needs_summary）：对话原文不保存，顾问填去标识摘要（占位符）后才能落地
export function LandingCard({ x, onDecide, busy }) {
  const [summary, setSummary] = useState("");
  if (x.kind === "progress") {
    return <div className="land"><Link to={x.link} className="btn sm">{x.label}</Link></div>;
  }
  const where = x.deliverable ? `${delivName(x.deliverable)}${x.section ? ` 第 ${x.section} 章` : ""} · ` : "";
  return (
    <div className="land pnl pad mt6" aria-label="落地卡">
      <div className="sub" style={{ color: x.status === "pending" ? "var(--amber)" : "var(--tx3)" }}>
        {x.status === "landed" ? "✓ 已落地" : x.status === "dismissed" ? "不用" : "要你确认才落地"}
      </div>
      <div>{x.kind_name}：{where}{x.needs_summary ? "（严格档：对话原文不保存）" : (x.text || "").slice(0, 60)}</div>
      {x.dest && <div className="sub">{x.dest}</div>}
      {x.status === "pending" && x.needs_summary && (
        <label className="sub" style={{ display: "block", marginTop: 4 }}>去标识摘要（用【客户】【系统A】等占位符，不写真名、IP、原话）
          <textarea rows={2} value={summary} onChange={(e) => setSummary(e.target.value)} style={{ width: "100%" }} />
        </label>
      )}
      {x.status === "pending" && (
        <div className="row" style={{ gap: 6, marginTop: 4 }}>
          <button type="button" className="btnp sm" disabled={busy || (x.needs_summary && !summary.trim())}
            onClick={() => onDecide(x, "confirm", x.needs_summary ? summary.trim() : undefined)}>确认</button>
          <button type="button" className="btn sm" disabled={busy} onClick={() => onDecide(x, "dismiss")}>不用</button>
        </div>
      )}
    </div>
  );
}

// 这次对话要落地的（全屏右栏、抽屉底部）
export function LandingList({ items, onDecide, busy }) {
  const real = items.filter((x) => x.id);
  return (
    <section aria-label="这次对话要落地的">
      <div className="cap">这次对话要落地的</div>
      {real.length === 0
        ? <div className="sub">对话本身不是交付件；要留下来的东西，确认后进它该去的地方：定制项、交付件改稿建议、项目材料。</div>
        : real.map((x) => <LandingCard key={x.id} x={x} onDecide={onDecide} busy={busy} />)}
    </section>
  );
}

function Composer({ onSend, sending, placeholder, draft = "" }) {
  const [text, setText] = useState(draft);   // #1432：带入的问题先填进来，不自动发送
  useEffect(() => { if (draft) setText(draft); }, [draft]);
  const go = () => { const t = text.trim(); if (t && !sending) { setText(""); onSend(t); } };
  return (
    <form className="composer" onSubmit={(e) => { e.preventDefault(); go(); }}>
      <label style={{ flex: 1, display: "flex", minWidth: 0 }}>
        <span style={{ position: "absolute", width: 1, height: 1, overflow: "hidden", clip: "rect(0 0 0 0)" }}>提问</span>
        <textarea rows={2} value={text} placeholder={placeholder} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); go(); } }} />
      </label>
      <button className="btnp" type="submit" disabled={sending || !text.trim()}>发送</button>
    </form>
  );
}

function Bubble({ m, code, children }) {
  if (m.role === "user") return <div style={{ alignSelf: "flex-end" }} className="msg-user">{m.content}</div>;
  if (m.role === "blocked") return <div className="blocked">已拦截：{m.content}（没有发给大模型，也没有保存）</div>;
  if (m.role === "error") return <div className="err">请求失败：{m.content}</div>;
  return (
    <div className="msg-ai">
      <div className="body pre">{m.content}{m.streaming ? "……" : ""}</div>
      {m.interrupted && <div className="sub">输出中断，内容不完整</div>}
      <SourceCards refs={m.references} code={code} messageId={m.id} />
      {children}
    </div>
  );
}

function blockedText(e) {
  return e.status === 422 && e.detail?.summary ? e.detail.summary : null;
}

// 项目里的对话：conv 为 null 时发第一条再建（只带当前页，平台路由 Agent）
export default function AdvisorChat({ code, page, convId, onConv, full = false, height = "55vh", draft = "" }) {
  const [conv, setConv] = useState(null);
  const [messages, setMessages] = useState([]);
  const [landings, setLandings] = useState([]);
  const [sending, setSending] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const scrollerRef = useRef(null);
  const ownRef = useRef(null);       // 本组件刚建的对话：父组件回传 convId 时不重新加载（否则会清掉正在输出的回复）

  useEffect(() => {
    if (convId && convId === ownRef.current) return undefined;
    ownRef.current = null;
    setConv(null); setMessages([]); setLandings([]); setError("");
    if (!convId) return undefined;
    let alive = true;
    api.conversation(convId).then((d) => {
      if (!alive) return;
      setConv(d); setMessages(d.messages.map(fromServer)); setLandings(d.landings || []);
    }).catch((e) => alive && setError(e.message));
    return () => { alive = false; };
  }, [code, convId]);
  useEffect(() => { const el = scrollerRef.current; if (el) el.scrollTop = el.scrollHeight; }, [messages]);

  async function decide(x, decision, summary) {
    setBusy(true); setError("");
    try {
      const r = await api.decideLanding(x.conversation_id, x.id, decision, summary);
      setLandings((ls) => ls.map((y) => (y.id === r.id ? r : y)));
    } catch (e) {
      setError(e.detail?.summary || e.message);
    } finally {
      setBusy(false);
    }
  }

  async function send(content) {
    setError(""); setSending(true);
    let current = conv, started = false;
    const patchLast = (fn) => setMessages((m) => [...m.slice(0, -1), fn(m[m.length - 1])]);
    try {
      if (!current) { current = await api.createConversation(code, page); ownRef.current = current.id; setConv(current); onConv?.(current); }
      setMessages((m) => [...m, { role: "user", content }]);
      const done = await sendMessage(current.id, content, (delta) => {
        if (!started) { started = true; setMessages((m) => [...m, { role: "ai", content: delta, streaming: true }]); }
        else patchLast((last) => ({ ...last, content: last.content + delta }));
      }, undefined, page);
      const ls = (done.landings || []).map((x, i) => ({ ...x, key: x.id ?? `go-${done.message_id}-${i}` }));
      if (started) patchLast((last) => ({ ...last, id: done.message_id, streaming: false, references: done.references || [], landings: ls }));
      setLandings((old) => [...old, ...ls.filter((x) => x.id)]);
    } catch (e) {
      if (started) patchLast((last) => ({ ...last, streaming: false, interrupted: true }));
      const b = blockedText(e);
      if (b) setMessages((m) => [...m.slice(0, -1), { role: "blocked", content: b }]);
      else setMessages((m) => [...m, { role: "error", content: e.message }]);
    } finally {
      setSending(false);
    }
  }

  const byMsg = (id) => landings.filter((x) => x.message_id === id);
  const chat = (
    <>
      <div ref={scrollerRef} style={{ display: "flex", flexDirection: "column", gap: 10, maxHeight: height, overflowY: "auto" }}>
        {messages.length === 0 && <div className="sub">问依据、问做法、办小事、查项目卡在哪。发送前先过机密级检测，命中即拦截、不发给模型、不保存；回复均为草稿，对话不直接改交付件。</div>}
        {messages.map((m, i) => (
          <Bubble key={i} m={m} code={code}>
            {(m.landings || byMsg(m.id)).map((x) => {
              const live = x.id ? landings.find((y) => y.id === x.id) || x : x;
              return <LandingCard key={x.key ?? x.id} x={live} onDecide={decide} busy={busy} />;
            })}
          </Bubble>
        ))}
        {sending && messages[messages.length - 1]?.role === "user" && <div className="sub">正在思考……</div>}
        {error && <div className="err" role="alert">{error}</div>}
      </div>
      <Composer onSend={send} sending={sending} draft={draft} placeholder="问这一页的事（Enter 发送，Shift+Enter 换行）" />
    </>
  );
  const list = <LandingList items={landings} onDecide={decide} busy={busy} />;
  if (!full) return <>{chat}<div className="mt10">{list}</div></>;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0,1fr) 300px", gap: 16 }}>
      <div>{chat}</div>
      <aside className="pnl pad">{list}</aside>
    </div>
  );
}

// 公司知识问答：不带任何项目资料，问答只留在本页
export function KbAsk({ height = "55vh", draft = "" }) {
  const [items, setItems] = useState([]);
  const [sending, setSending] = useState(false);
  async function ask(q) {
    setSending(true);
    const history = items.filter((m) => m.role === "user" || m.role === "ai").slice(-6)
      .map((m) => ({ role: m.role === "user" ? "user" : "assistant", content: m.content }));
    setItems((x) => [...x, { role: "user", content: q }]);
    try {
      const r = await api.kbAsk(q, history);
      setItems((x) => [...x, { role: "ai", content: r.answer, references: r.references }]);
    } catch (e) {
      const b = blockedText(e);
      setItems((x) => (b ? [...x.slice(0, -1), { role: "blocked", content: b }] : [...x, { role: "error", content: e.message }]));
    } finally {
      setSending(false);
    }
  }
  return (
    <>
      <div className="sub" role="status">公司知识问答：只用公司知识库，不带任何项目资料</div>
      <div style={{ display: "flex", flexDirection: "column", gap: 10, maxHeight: height, overflowY: "auto" }}>
        {items.length === 0 && <div className="sub">问公司做法、法规标准条款、方法模板。答案附依据原文卡（条目编号、版本、出处）。</div>}
        {items.map((m, i) => <Bubble key={i} m={m} code={null} />)}
        {sending && <div className="sub">正在检索公司知识库……</div>}
      </div>
      <Composer onSend={ask} sending={sending} draft={draft} placeholder="问公司知识（Enter 发送）" />
    </>
  );
}
