// 六期 A246（issue 1603；总成 v3.5 5.14.2 与“动作表 · 方案材料”；演示 v10 方案材料 › 评审 PPT）：评审 PPT 工作台。
// 放在工作台外壳（A229 Workbench）的“评审 PPT”页签里：外壳左栏目录 = 幻灯目录，中间 = 本组件（缩略条 + 可改预览），
// 右栏 = 当前页的来源（依据）与批注（useReviewDeck 给外壳的 toc / review）。
// 幻灯由程序从取舍决策卡、目标方案、路线图汇总（后端 review_deck.py，与导出 PPT 同一份数据）；前三份未就绪显示“等前置”并列缺哪份。
// 版式锁定公司母版、审阅级“审”；改字记新版本，改过的页上游再变标“需更新”：用上游 / 忽略。
import { useState } from "react";
import { api } from "../api.js";
import { LoadFail, Loading } from "./common.jsx";
import { StatusChip } from "./kit.jsx";

function Canvas({ s, master }) {
  return (
    <div className="paper slide" aria-label={`第 ${s.no} 页预览`}>
      <h3 className="h2">{s.title}</h3>
      {s.table ? (
        <div className="tbl-wrap">
          <table className="u-tbl">
            <thead><tr>{s.table[0].map((c, i) => <th key={i}>{c}</th>)}</tr></thead>
            <tbody>{s.table.slice(1).map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>)}</tbody>
          </table>
        </div>
      ) : <ul>{s.points.map((p, i) => <li key={i}>{p}</li>)}</ul>}
      <div className="row sub" aria-label="母版"><span>{master} · 版式锁定</span><span>密级：内部</span><span>第 {s.no} 页</span></div>
    </div>
  );
}

function EditForm({ s, onSave, onCancel }) {
  const [title, setTitle] = useState(s.title);
  const [points, setPoints] = useState(s.points.join("\n"));
  const [notes, setNotes] = useState(s.notes || "");
  const lines = points.split("\n").map((x) => x.trim()).filter(Boolean);
  const ok = title.trim() && (s.table || lines.length);
  return (
    <div className="col g8" aria-label="改这一页">
      <label className="col"><span className="sub">标题</span><input className="inp" aria-label="标题" value={title} onChange={(e) => setTitle(e.target.value)} /></label>
      {!s.table && (
        <label className="col"><span className="sub">要点（一行一条）</span>
          <textarea className="inp" rows={6} aria-label="要点" value={points} onChange={(e) => setPoints(e.target.value)} /></label>
      )}
      {s.table && <div className="sub">表格页的数据来自路线图，改数据去“整改建议路线图”页签；这里只改标题和备注。</div>}
      <label className="col"><span className="sub">演讲备注</span>
        <textarea className="inp" rows={2} aria-label="演讲备注" value={notes} onChange={(e) => setNotes(e.target.value)} /></label>
      <div className="row">
        <button type="button" className="u-btn sm" onClick={onCancel}>取消</button>
        <button type="button" className="u-btn sm pri" disabled={!ok} onClick={() => onSave({ title: title.trim(), points: s.table ? [] : lines, notes: notes.trim() })}>保存（新版本）</button>
      </div>
    </div>
  );
}

export default function ReviewDeck({ code, deck }) {
  const { v, error, load, sel, setCur, msg, run } = deck;
  const [edit, setEdit] = useState(false);
  const [note, setNote] = useState("");
  if (error && !v) return <LoadFail what="评审 PPT" onRetry={load} />;   // issue 1811：错误态给重试（F.9）
  if (!v) return <Loading />;
  if (v.status === "wait") {
    return (
      <section className="pnl pad" aria-label="评审 PPT · 等前置">
        <div className="sb"><h3 className="h2">等前置</h3><StatusChip tone="warn">缺 {v.ready.filter((r) => !r.ok).length} 份</StatusChip></div>
        <ul className="lst">{v.ready.map((r) => (
          <li key={r.key}><StatusChip tone={r.ok ? "ok" : "warn"}>{r.ok ? "已就绪" : "缺"}</StatusChip> {r.name}</li>
        ))}</ul>
        <div className="sub">取舍决策卡、目标方案、路线图都就绪后自动出草稿：内容从这三份汇总，版式锁定公司母版。</div>
      </section>
    );
  }
  const s = sel;
  const save = async (body) => { if (await run(() => api.reviewSlideEdit(code, s.key, { ...body, version: s.version }), `第 ${s.no} 页已存为新版本`)) setEdit(false); };
  const addNote = async () => { if (await run(() => api.reviewSlideComment(code, s.key, note.trim()), "批注已加")) setNote(""); };
  return (
    <section className="col g8" aria-label="评审 PPT 工作台">
      <div className="row wrap">
        <StatusChip tone="ok">草稿已出</StatusChip>
        <StatusChip tone="warn">审阅级 {v.level}</StatusChip>
        <span className="sub">{v.master}（版式锁定）</span>
        {v.stale > 0 && <StatusChip tone="warn">{v.stale} 页需更新</StatusChip>}
      </div>
      <div className="row wrap" role="tablist" aria-label="幻灯缩略">
        {v.slides.map((x) => (
          <button key={x.key} type="button" role="tab" aria-selected={x.key === s.key} className={`u-btn sm${x.key === s.key ? " on" : ""}`}
            onClick={() => { setCur(x.key); setEdit(false); }}>
            {x.no} {x.title}{x.stale && <i className="l-st" role="img" aria-label="需更新" />}
          </button>
        ))}
      </div>
      {msg && <div className="sub" role="status">{msg}</div>}
      {s.stale && (
        <div className="pnl pad wb-stale" role="group" aria-label="需更新">
          <div className="wb-stl"><i className="l-st" aria-hidden="true" /> 需更新 · 上游已变，这一页是你改过的版本</div>
          <div className="sub">上游现在是：{s.upstream.title} — {s.upstream.points.join("；") || "（表格页）"}</div>
          <div className="row">
            <button type="button" className="u-btn sm" onClick={() => run(() => api.reviewSlideStale(code, s.key, "use_source"), "已换成上游内容")}>用上游</button>
            <button type="button" className="u-btn sm ghost" onClick={() => run(() => api.reviewSlideStale(code, s.key, "ignore"), "已忽略，保留你改的")}>忽略</button>
          </div>
        </div>
      )}
      {edit ? <EditForm key={`${s.key}-${s.version}`} s={s} onSave={save} onCancel={() => setEdit(false)} /> : (
        <>
          <Canvas s={s} master={v.master} />
          {s.notes && <div className="sub">演讲备注：{s.notes}</div>}
          <div className="row">
            <button type="button" className="u-btn sm" onClick={() => setEdit(true)}>改这一页文字</button>
            <span className="sub">来自：{s.src.map((x) => x.label).join("、") || "固定文本"}{s.edited ? " · 人工改过" : ""}</span>
          </div>
        </>
      )}
      <div className="row" aria-label="加批注">
        <input className="inp" aria-label="批注" placeholder={`给第 ${s.no} 页加批注`} value={note} onChange={(e) => setNote(e.target.value)} />
        <button type="button" className="u-btn sm" disabled={!note.trim()} onClick={addNote}>加批注</button>
      </div>
      <div className="sub">复杂排版走页头“导出编辑”；本材料为差距分析与整改建议，不构成测评或认证结论。</div>
    </section>
  );
}
