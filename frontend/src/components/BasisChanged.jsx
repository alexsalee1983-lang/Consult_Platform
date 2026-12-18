// 六期 A134（X10）：标准换版前端。依据换版 / 条目下线由后端 kb_impact 算进各章 knowledge_updates：
// - 未签署：工作台顶部“依据已换版”条，列受影响章节、点击跳到该章；改写该章后后端不再返回，条自动消失。
// - 已签署：勘误卡只提示、不改已签内容；要改正文走“签署依据”的更正版草稿（修订清单）。
// 不显示内部编号（条目编号只在勘误页里给顾问核对）。
import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";

const BASIS = "basis";
const ERRATA = new Set(["basis", "retired"]);

// 章节里命中某类变化的：[{ seq, title, n }]
function pick(sections, hit) {
  return (sections || []).map((s) => ({ seq: s.seq, title: s.title, n: (s.knowledge_updates || []).filter((u) => hit(u.change)).length }))
    .filter((x) => x.n > 0);
}
export const basisSections = (sections) => pick(sections, (c) => c === BASIS);
export const errataSections = (sections) => pick(sections, (c) => ERRATA.has(c));

export function BasisChangedBar({ sections, onPick }) {
  const rows = basisSections(sections);
  if (!rows.length) return null;
  return (
    <section className="pnl pad bd-a" aria-label="依据已换版">
      <div className="row wrap">
        <span className="u-chip c-a">依据已换版</span>
        <span className="sub">{rows.length} 章引用的依据已换新版，按新版核对表述：</span>
        {rows.map((r) => (
          <button key={r.seq} type="button" className="u-btn sm" onClick={() => onPick(r.seq)}>第 {r.seq} 章 {r.title}</button>
        ))}
      </div>
      <div className="sub mt6">保鲜当天发现、只通知本项目；改写该章后这条自动消失。</div>
    </section>
  );
}

export function ErrataCard({ code, dcode, sections, revision, onPick, autoOpen = false }) {
  const rows = errataSections(sections);
  const [page, setPage] = useState(null);
  const [error, setError] = useState("");
  const opened = useRef(false);
  const has = rows.length > 0;
  async function open() {
    setError("");
    try {
      setPage(await api.errata(code, dcode));
    } catch (e) {
      setError(e.message);
    }
  }
  // 质量事件“引用已废止依据”带 errata=1 进来：直接展开勘误页（只一次）
  useEffect(() => {
    if (!autoOpen || !has || opened.current) return;
    opened.current = true;
    open();
  }, [autoOpen, has]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!has) return null;
  return (
    <section className="pnl pad bd-a" aria-label="勘误卡">
      <div className="sb"><span className="cap">勘误卡</span><span className="u-chip c-a">只提示 · 不改已签内容</span></div>
      <div className="sub">已签署版本 v{revision} 保留不改。以下章节引用的知识有变化，判断是否需要勘误：</div>
      <ul className="lst">
        {rows.map((r) => (
          <li key={r.seq} className="row">
            <button type="button" className="u-btn sm" onClick={() => onPick(r.seq)}>第 {r.seq} 章 {r.title}</button>
            <span className="sub">{r.n} 处依据变化</span>
          </li>
        ))}
      </ul>
      <div className="row mt6">
        <button type="button" className="u-btn sm" onClick={open}>看勘误页</button>
        <span className="sub">要出更正版：展开“更多资料 · 签署依据”生成更正版草稿，只改受影响段落，走修订清单。</span>
      </div>
      {error && <div className="err" role="alert">{error}</div>}
      {page && (
        <ul className="lst" aria-label="勘误页">
          {page.items.map((i) => <li key={`${i.section}-${i.ref}`} className="sub">第 {i.section} 章 {i.title}：{i.change}，请复核后向客户说明</li>)}
          {page.items.length === 0 && <li className="sub">目前没有需要勘误的引用</li>}
        </ul>
      )}
    </section>
  );
}

// ---- 总成 6.7 项目侧（#1586）：在办未签章节头“依据已换版 · 看勘误”角标点开的勘误卡 ----
// 旧条款 → 新条款、受影响段落；每段两个按钮“按新版重写本段”（写稿助手锁定本段）/“保留并注明”（本段末加注、存新版本）。

export const chapterBasis = (sections, seq) =>
  ((sections || []).find((s) => s.seq === seq)?.knowledge_updates || []).filter((u) => u.change === BASIS);

// 正文按空行分段，返回提到该依据（编号或旧条款）的段：[{ from, to, text }]
export function affectedParagraphs(body, row) {
  const keys = [row.ref, row.doc_id, row.old].filter(Boolean);
  const out = [];
  const re = /\n\s*\n/g;
  let at = 0;
  for (;;) {
    const m = re.exec(body || "");
    const end = m ? m.index : (body || "").length;
    const text = (body || "").slice(at, end);
    if (text.trim() && keys.some((k) => text.includes(k))) out.push({ from: at, to: end, text });
    if (!m) break;
    at = m.index + m[0].length;
  }
  return out;
}

export const clauseText = (row) => `${row.old || row.ref}${row.new ? ` → ${row.new}` : " → 已变化"}`;
export const keepNote = (row) => `（注：所引依据 ${clauseText(row)}，经核对本段表述仍适用。）`;
export const rewritePrompt = (row) =>
  `本段所引依据已换版（${clauseText(row)}），请按新版改写本段，保留来源标注，不臆造事实。`;

// 保留并注明：受影响段末尾加注（没定位到段落时加在全章末尾）
export function withKeepNote(body, para, row) {
  const at = para ? para.to : (body || "").length;
  return `${body.slice(0, at).replace(/\s+$/, "")}${keepNote(row)}${body.slice(at)}`;
}

export function BasisErrataCard({ rows, body, busy, onRewrite, onKeep, onClose }) {
  return (
    <section className="pnl pad bd-a mt6" aria-label="依据换版勘误卡">
      <div className="sb"><span className="cap">勘误卡 · 依据已换版</span>
        <button type="button" className="u-btn sm" onClick={onClose}>收起</button></div>
      {rows.map((r) => {
        const paras = affectedParagraphs(body, r);
        const targets = paras.length ? paras : [null];
        return (
          <div key={r.doc_id} className="mt6">
            <div className="row wrap"><span className="u-chip c-a">旧条款</span><span className="mono">{r.old || r.ref}</span>
              <span className="sub">→</span><span className="u-chip c-g">新条款</span><span className="mono">{r.new || "已变化，见知识库现行版本"}</span></div>
            <ul className="lst">
              {targets.map((p, i) => (
                <li key={p ? p.from : `all-${i}`} className="col g8">
                  <span className="sub">受影响段落：{p ? (p.text.length > 120 ? `${p.text.slice(0, 120)}…` : p.text) : "正文未直接写该依据，影响本章整体"}</span>
                  <div className="row">
                    <button type="button" className="u-btn sm" disabled={busy} onClick={() => onRewrite(p, r)}>{p ? "按新版重写本段" : "按新版重写本章"}</button>
                    <button type="button" className="u-btn sm" disabled={busy} onClick={() => onKeep(p, r)}>保留并注明</button>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
      <div className="sub mt6">已外发、已签的版本不动；处理后本章存新版本，这条自动消失。</div>
    </section>
  );
}
