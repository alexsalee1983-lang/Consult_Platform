// 写稿助手 v1（三期 A15②）：交付件编辑页侧栏。问 / 改切换、快 / 深两档、生成中可停止；
// 自动上下文 = 编辑中的正文（未保存的也算）+ 选中的文字，由后端补交付件和章节标题、项目卡、知识库检索。
// “插入”把回复原样放到光标处或替换选区（来源标注保留），之后照常保存为新版本、过签署门禁；助手不直接写交付件。
// 四期 A16① 选中即改：“改”且有选区时锁定该区间，回复后显示词级前后对比，接受 = 替换原区间（可回退）、放弃 = 正文不动；
// 原区间文字被改动过就拒绝替换；改写去掉的来源标注单独提醒。
// 四期 A16③ 三个一键工作流：补来源、口径检查（选区或整章，前后对比 + 接受 / 回退）、管理层摘要（插入光标处）；
// 要求框可空（填了算补充要求），程序核对结果（无来源论断数、资质边界用语）随结果显示。
// 四期 A35②（第七节 2）：选中一段用一句话提要求，“几种改法”给 2～3 种改法，每种显示删增字数，一键选用 = 替换原区间（可回退）。
import { useEffect, useMemo, useRef, useState } from "react";
import { assistSection } from "../api.js";
import { WebRefs, splitRefs } from "./RefGroups.jsx";   // 六期 issue 2499：网络参考单列，不算进来源统计
import { WORKFLOWS, findingsLine, sourcesLine, workflowTarget } from "../editor/assist.js";
import { diffStats, lostRefs, wordDiff } from "../editor/selectEdit.js";

const MODES = [["ask", "问"], ["edit", "改"], ["options", "几种改法"]];
const SPEEDS = [["fast", "快速"], ["deep", "细致"]];

function Seg({ items, value, onChange, label, disabled }) {
  return (
    <div className="row assist-seg" role="radiogroup" aria-label={label}>
      {items.map(([k, name]) => (
        <button key={k} type="button" role="radio" aria-checked={value === k} className={`u-btn sm${value === k ? " on" : ""}`}
          disabled={disabled} onClick={() => onChange(k)}>{name}</button>
      ))}
    </div>
  );
}

function DiffView({ segs }) {
  return (
    <div className="mono assist-diff" aria-label="前后对比">
      {segs.map((g, i) => (g.op === "=" ? <span key={i}>{g.t}</span>
        : g.op === "-" ? <del key={i}>{g.t}</del> : <ins key={i}>{g.t}</ins>))}
    </div>
  );
}

export default function AssistPanel({ code, dcode, seq, getContext, getRange, onInsert, onReplace, request }) {
  const [mode, setMode] = useState("ask");
  const [speed, setSpeed] = useState("fast");
  const [prompt, setPrompt] = useState("");
  const [reply, setReply] = useState("");
  const [done, setDone] = useState(null);
  const [error, setError] = useState("");
  const [running, setRunning] = useState(false);
  const [stopped, setStopped] = useState(false);
  const [target, setTarget] = useState(null);   // 改写锁定的区间 {from, to, text}
  const [applied, setApplied] = useState(null); // 已接受：{from, to, original, text}，用于回退
  const ctrl = useRef(null);
  const promptRef = useRef(null);

  // 编辑器选区浮层“让助手改”：切到“改”、锁定区间、光标进要求框
  useEffect(() => {
    if (!request || running) return;
    setMode((m) => (m === "options" ? m : "edit"));
    setTarget({ from: request.from, to: request.to, text: request.text });
    if (request.prompt) setPrompt(request.prompt);   // 总成 6.8 A3：“知识有更新 · 重写本章”带要求进来
    setReply("");
    setDone(null);
    setApplied(null);
    setError("");
    promptRef.current?.focus();
  }, [request]); // eslint-disable-line react-hooks/exhaustive-deps

  async function send(wf) {
    const m = wf || mode;
    let r = target || getRange() || { from: 0, to: 0, text: "" };
    let selection = r.text || "";
    if (wf) {
      setMode(wf);
      r = workflowTarget(wf, target || getRange(), getContext() || "");
      selection = wf === "summary" ? (getRange()?.text || "") : (r?.text || "");
      setTarget(r);
    } else setTarget((m === "edit" || m === "options") && selection ? r : null);
    setApplied(null);
    const c = new AbortController();
    ctrl.current = c;
    setReply("");
    setDone(null);
    setError("");
    setStopped(false);
    setRunning(true);
    try {
      const d = await assistSection(code, dcode, seq, { mode: m, speed, prompt, context: getContext(), selection },
        (t) => setReply((r) => r + t), c.signal);
      setDone(d);
      setReply(d.text);
    } catch (e) {
      if (e.name === "AbortError") setStopped(true);
      else setError(e.message);
    } finally {
      setRunning(false);
      ctrl.current = null;
    }
  }

  function stop() {
    ctrl.current?.abort();
  }

  const canInsert = !running && reply.trim() !== "";
  const compare = Boolean(["edit", "cite", "check"].includes(mode) && target && done && !stopped);
  const segs = useMemo(() => (compare ? wordDiff(target.text, reply) : null), [compare, target, reply]);
  const stats = segs && diffStats(segs);
  const lost = compare ? lostRefs(target.text, reply) : [];

  const choices = mode === "options" && done && !stopped && target ? (done.options || []) : [];

  function accept(text = reply) {
    if (onReplace(target, text)) {
      setApplied({ from: target.from, to: target.from + text.length, original: target.text, text });
      setTarget(null);
      setReply("");
      setDone(null);
    } else setError("原文这段已经改动过，没有替换。请重新选中再改。");
  }
  function revert() {
    if (onReplace({ from: applied.from, to: applied.to, text: applied.text }, applied.original)) setApplied(null);
    else setError("替换后的文字又改动过，无法自动回退，请用 Ctrl+Z 撤销。");
  }
  function discard() {
    setTarget(null);
    setReply("");
    setDone(null);
  }
  return (
    <aside className="pnl assist" aria-label="写稿助手">
      <div className="sb">
        <b>写稿助手</b>
        <span className="sub">{mode === "ask" ? "问本章、问做法" : mode === "options" ? "选中一段，给 2～3 种改法一键选用" : "按要求改写选中文字或本章"}</span>
      </div>
      {target && !done && <div className="sub">将改写选中的 {[...target.text].length} 字（在正文里选中文字可点“让助手改”）</div>}
      <div className="row g12">
        <Seg items={MODES} value={mode} onChange={setMode} label="问或改" disabled={running} />
        <Seg items={SPEEDS} value={speed} onChange={setSpeed} label="快慢档" disabled={running} />
      </div>
      <textarea aria-label="给写稿助手的要求" ref={promptRef} className="inp" rows={4} maxLength={2000} value={prompt} disabled={running}
        placeholder={mode === "ask" ? "例如：夜间值守的差距怎么写更有依据？" : mode === "options" ? "例如：说得更直接一些" : "例如：改得更简洁，保留来源标注"}
        onChange={(e) => setPrompt(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && prompt.trim() && !running) send(); }} />
      <div className="row">
        {running
          ? <button className="u-btn" onClick={stop}>停止</button>
          : <button className="u-btn pri" disabled={!prompt.trim() || (mode === "options" && !(target || getRange())?.text)}
            onClick={() => send()}>{mode === "ask" ? "提问" : mode === "options" ? "给几种改法" : "改写"}</button>}
        <span className="sub">{speed === "fast" ? "快速（轻量模型）：先出结果" : "细致（推理模型）：更慢更细"}</span>
      </div>
      <div className="row" role="group" aria-label="一键工作流">
        {WORKFLOWS.map(([k, name]) => (
          <button key={k} type="button" className="u-btn sm" disabled={running} onClick={() => send(k)}>{name}</button>
        ))}
      </div>
      <div className="sub">一键工作流对选中文字或本章生效，要求框可空（填了算补充要求）。</div>
      {error && <div className="err" role="alert">{error}</div>}
      {mode === "options" && !target && !running && <div className="sub">先在正文里选中一段，再说一句要求。</div>}
      {choices.length > 0 && (
        <ol className="assist-out" aria-label="几种改法">
          {choices.map((t, i) => {
            const st = diffStats(wordDiff(target.text, t));
            const gone = lostRefs(target.text, t);
            return (
              <li key={i}>
                <div className="mono assist-text">{t}</div>
                <div className="row">
                  <button className="u-btn sm" onClick={() => accept(t)}>选用改法 {i + 1}</button>
                  <span className="sub">删 {st.removed} 字 · 增 {st.added} 字</span>
                  {gone.length > 0 && <span className="assist-bad">去掉了来源标注：{gone.join("、")}</span>}
                </div>
              </li>
            );
          })}
        </ol>
      )}
      {(reply || running) && !choices.length && (
        <div className="assist-out" aria-live="polite">
          {segs ? <DiffView segs={segs} /> : <div className="mono assist-text">{reply || "生成中…"}</div>}
          {stats && <div className="sub">删 {stats.removed} 字 · 增 {stats.added} 字（红删绿增）</div>}
          {lost.length > 0 && <div className="assist-bad">改写去掉了来源标注：{lost.join("、")}，接受前请确认。</div>}
          {stopped && <div className="sub">已停止，以上为停止前的部分。</div>}
          {done && <div className={done.sources?.unresolved?.length ? "assist-bad" : "sub"}>{sourcesLine(done.sources)}</div>}
          {done && <WebRefs refs={splitRefs([], done.web_refs).web} />}
          {done?.findings && <div className={done.findings.qualification?.length ? "assist-bad" : "sub"}>{findingsLine(done.findings)}</div>}
          {done?.demo && <div className="sub">演示模式：未接入模型，以上为示例文字。</div>}
          {segs ? (
            <div className="row">
              <button className="u-btn pri" disabled={!canInsert} onClick={accept}>接受改写</button>
              <button className="u-btn sm" onClick={discard}>放弃</button>
              <span className="sub">接受后保存为新版本，签署前照样过质量门禁。</span>
            </div>
          ) : (
            <div className="row">
              <button className="u-btn sm" disabled={!canInsert} onClick={() => onInsert(mode === "summary" ? `\n\n${reply.trim()}\n\n` : reply)}>
                {mode === "edit" ? "替换选区 / 插入光标处" : mode === "summary" ? "作为新段落插入光标处" : "插入光标处"}
              </button>
              <span className="sub">插入后保存为新版本，签署前照样过质量门禁。</span>
            </div>
          )}
        </div>
      )}
      {applied && (
        <div className="row">
          <span className="sub">已替换选中的文字。</span>
          <button className="u-btn sm" onClick={revert}>回退这次改写</button>
        </div>
      )}
    </aside>
  );
}
