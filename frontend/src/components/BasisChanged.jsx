// 六期 A134（X10）：标准换版前端。依据换版 / 条目下线由后端 kb_impact 算进各章 knowledge_updates：
// - 未签署：工作台顶部“依据已换版”条，列受影响章节、点击跳到该章；改写该章后后端不再返回，条自动消失。
// - 已签署：勘误卡只提示、不改已签内容；要改正文走“签署依据”的更正版草稿（修订清单）。
// 不显示内部编号（条目编号只在勘误页里给顾问核对）。
import { useState } from "react";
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
    <section className="pnl pad" aria-label="依据已换版" style={{ borderColor: "var(--amber)" }}>
      <div className="row" style={{ flexWrap: "wrap" }}>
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

export function ErrataCard({ code, dcode, sections, revision, onPick }) {
  const rows = errataSections(sections);
  const [page, setPage] = useState(null);
  const [error, setError] = useState("");
  if (!rows.length) return null;
  async function open() {
    setError("");
    try {
      setPage(await api.errata(code, dcode));
    } catch (e) {
      setError(e.message);
    }
  }
  return (
    <section className="pnl pad" aria-label="勘误卡" style={{ borderColor: "var(--amber)" }}>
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
