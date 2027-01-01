// issue 1528（A229；总成 v3.2 5.4、5.11 第 4 条；工序 v2 4.3、第八节 Workbench / ReviewPane / Pager；v7 data-act mine / export / import / final / reopen / stale*）。
// 工作台公共外壳：页签按依赖顺序、一页签一份文件；三栏 目录 / 编辑区 / 审阅·依据·版本；编辑区四形态（文档、幻灯结构化、表格、日历）。
// 页头四按钮：只看待我处理（地址 ?mine=1，与 NodeHeader 同一开关）、导出编辑、导入刷新（没单独接时打开页头“导入”同一个抽屉，issue 1532）、定稿（定稿链从团队表取）。
// 上游段落带来源色带，点开“这段来自”可回跳；改它时问是否同时写回项目全景。“需更新”琥珀小点：看变了什么、让 Agent 重写或忽略。
// 定稿按审阅分级（issue 1606，总成 v3.5 2.10、2.11 第 7 条）：level 签 / 审 / 看 / 免，免级不渲染定稿按钮；onFinal(chain, level)。
// 纯外壳：数据与动作都由各工作台传入（onExport / onImport / onFinal / onReopen / onRewrite / onIgnore / onEdit），外壳不直接调接口。
import { useState } from "react";
import { useSearchParams } from "react-router";
import { finalCheck, FORMS, mineOnly, paginate, REOPEN, reopenChoices, selfCheckWhy, signChain, tabMarks, TIERS } from "../bench/workbench.js";
import ImportPanel from "./ImportPanel.jsx";
import { Drawer } from "./kit.jsx";
import RelLink from "./RelLink.jsx";
import { AgentButton } from "./ModelDown.jsx";

function Modal({ title, children, onClose, actions = [] }) {
  return (
    <dialog open className="confirm-dlg pnl pad wb-dlg" aria-label={title} onCancel={(e) => { e.preventDefault(); onClose(); }}>
      <h2 className="h2">{title}</h2>
      {children}
      <div className="row je">
        <button type="button" className="u-btn" onClick={onClose}>{actions.length ? "取消" : "关闭"}</button>
        {actions.map((a) => (
          <button key={a.text} type="button" className={`u-btn${a.pri ? " pri" : ""}`} disabled={a.disabled} onClick={a.run}>{a.text}</button>
        ))}
      </div>
    </dialog>
  );
}

function Para({ it, ro, onSrc, onStale, onRewrite, onIgnore, onEdit }) {
  const [edit, setEdit] = useState(null);
  const cls = ["wb-p", it.src ? "wb-src" : "", it.stale ? "wb-stale" : "", it.mine ? "wb-mine" : ""].filter(Boolean).join(" ");
  if (it.kind === "h") return <h3 className="h2" id={`wb-${it.id}`}>{it.text}</h3>;
  return (
    <div className={cls} id={`wb-${it.id}`} data-item={it.id}>
      {edit === null ? <span>{it.text}</span> : (
        <textarea className="inp" rows={3} aria-label="改这一段" value={edit} onChange={(e) => setEdit(e.target.value)} />
      )}
      <span className="row wrap">
        {it.src && <button type="button" className="u-btn sm ghost wb-srcl" onClick={() => onSrc(it)}>来自 {it.src.label}</button>}
        {!ro && edit === null && <button type="button" className="u-btn sm ghost" onClick={() => setEdit(it.text)}>改</button>}
        {edit !== null && <>
          <button type="button" className="u-btn sm" onClick={() => setEdit(null)}>取消</button>
          <button type="button" className="u-btn sm pri" disabled={!edit.trim() || edit === it.text} onClick={() => { onEdit(it, edit.trim()); setEdit(null); }}>保存</button>
        </>}
      </span>
      {it.stale && (
        <div className="row wb-stl" role="group" aria-label="需更新">
          <i className="l-st" aria-hidden="true" />需更新 · <button type="button" className="u-btn sm ghost" onClick={() => onStale(it)}>看变了什么</button>
          {!ro && <>
            <AgentButton className="u-btn sm" onClick={() => onRewrite(it)}>让 Agent 重写这一段</AgentButton>
            <button type="button" className="u-btn sm ghost" onClick={() => onIgnore(it)}>忽略</button>
          </>}
        </div>
      )}
    </div>
  );
}

function Editor({ tab, rows, ro, handlers }) {
  if (tab.form === "table") {
    const cols = tab.columns || ["事项"];
    return (
      <div className="tbl-wrap">
        <table className="u-tbl" aria-label={tab.name}>
          <thead><tr>{cols.map((c) => <th key={c}>{c}</th>)}<th>来源</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.id} data-item={r.id} className={[r.stale ? "wb-stale" : "", r.mine ? "wb-mine" : ""].join(" ").trim() || undefined}>
              {(r.cells || [r.text]).map((c, i) => <td key={i}>{c}</td>)}
              <td>{r.src ? <button type="button" className="u-btn sm ghost" onClick={() => handlers.onSrc(r)}>来自 {r.src.label}</button> : "—"}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    );
  }
  if (tab.form === "slides") {
    return (
      <ol className="col g8" aria-label="幻灯结构化编辑">
        {rows.map((s) => (
          <li key={s.id} data-item={s.id} className={s.stale ? "wb-stale" : undefined}>
            <b>{s.text}</b>
            {s.points?.length > 0 && <ul>{s.points.map((p) => <li key={p}>{p}</li>)}</ul>}
            {s.notes && <div className="sub">演讲备注：{s.notes}</div>}
          </li>
        ))}
        <li className="sub">版式由公司母版定；复杂排版走“导出编辑”再“导入刷新”。</li>
      </ol>
    );
  }
  if (tab.form === "calendar") {
    return (
      <ul className="lst wb-cal" aria-label="日历">
        {rows.map((r) => <li key={r.id} data-item={r.id} className={r.stale ? "wb-stale" : undefined}><b>{r.date}</b> {r.text}</li>)}
      </ul>
    );
  }
  return rows.map((it) => <Para key={it.id} it={it} ro={ro} {...handlers} />);
}

// 超 20 条：分页或“逐条过”（第几项 / 共几项，上一项 / 下一项）
function Pager({ items, children }) {
  const [page, setPage] = useState(0);
  const [one, setOne] = useState(null);
  const pg = paginate(items, page);
  if (!pg.paged) return children(items);
  if (one !== null) {
    const i = Math.min(one, items.length - 1);
    return (
      <>
        <div className="row" aria-label="逐条过">
          <span>第 {i + 1} 项 / 共 {items.length} 项</span>
          <button type="button" className="u-btn sm" disabled={i === 0} onClick={() => setOne(i - 1)}>上一项</button>
          <button type="button" className="u-btn sm" disabled={i >= items.length - 1} onClick={() => setOne(i + 1)}>下一项</button>
          <button type="button" className="u-btn sm ghost" onClick={() => setOne(null)}>看全部</button>
        </div>
        {children([items[i]])}
      </>
    );
  }
  return (
    <>
      <div className="row" aria-label="分页">
        <span>第 {pg.page + 1} 页 / 共 {pg.pages} 页 · 共 {pg.total} 项</span>
        <button type="button" className="u-btn sm" disabled={pg.page === 0} onClick={() => setPage(pg.page - 1)}>上一页</button>
        <button type="button" className="u-btn sm" disabled={pg.page >= pg.pages - 1} onClick={() => setPage(pg.page + 1)}>下一页</button>
        <button type="button" className="u-btn sm" onClick={() => setOne(pg.page * 20)}>逐条过</button>
      </div>
      {children(pg.rows)}
    </>
  );
}

export function ReviewPane({ tab, chain, hints, onBatchPass, basisExtra = null }) {
  const rv = tab.review || {};
  return (
    <aside className="col g8" aria-label="审阅 · 依据 · 版本">
      {hints?.length > 0 && (
        <section aria-label="口径提示"><h4>口径提示</h4><ul className="lst">{hints.map((h) => <li key={h}>{h}</li>)}</ul></section>
      )}
      <section aria-label="评论与批注">
        <h4>评论与批注</h4>
        {rv.comments?.length ? <ul className="lst">{rv.comments.map((c, i) => <li key={i}><b>{c.who}</b> {c.text}</li>)}</ul> : <div className="sub">暂无</div>}
        {onBatchPass && <button type="button" className="u-btn sm" onClick={onBatchPass}>按审级批量通过</button>}
      </section>
      <section aria-label="依据">
        <h4>依据</h4>
        {rv.basis?.length ? rv.basis.map((b) => <div key={b.label}>{b.to ? <RelLink to={b.to}>{b.label}</RelLink> : b.label}</div>) : !basisExtra && <div className="sub">—</div>}
        {basisExtra}
      </section>
      <section aria-label="版本">
        <h4>版本</h4>
        {rv.versions?.length ? rv.versions.map((v) => <div key={v.v}><span>{v.v}</span> <span className="sub">{v.note}</span></div>) : <div className="sub">—</div>}
      </section>
      <section aria-label="评审签署链">
        <h4>评审签署链</h4>
        <ol className="lst">{chain.steps.map((s) => <li key={s.role} className={s.missing ? "err" : undefined}>{s.role} · {s.who}{s.concurrent ? "（项目经理兼任）" : ""}</li>)}</ol>
      </section>
      <div className="sub">改了来自上游的段落，定稿前会提示“写回项目全景”。</div>
    </aside>
  );
}

export default function Workbench({
  title, tabs = [], state = "drafting", reopen = "version", baseline = false, guide = null,
  members = [], depth = "standard", drafter = "", changeTo = "", at = "", level = "sign", pending = 0, projectCode = "", sections = [], bulkPassable = 0, onPass, selfCheck = null,
  onExport, onImport, onFinal, onReopen, onRewrite, onIgnore, onEdit, hints, onBatchPass, basisExtra = null,
}) {
  const [cur, setCur] = useState(() => Math.max(0, tabs.findIndex((t) => t.key === at)));   // at：初始页签（老链接 ?tab= 直达）
  const [seenAt, setSeenAt] = useState(at);   // issue 1797：页内链接改了 ?tab=（如发放渠道 → 日程），跟着切页签
  if (at !== seenAt) { setSeenAt(at); setCur(Math.max(0, tabs.findIndex((t) => t.key === at))); }
  const [dlg, setDlg] = useState(null);
  const [q, setQ] = useSearchParams();
  const mine = q.get("mine") === "1";
  const tab = tabs[Math.min(cur, tabs.length - 1)];
  if (!tab) return null;
  const done = state === "done";
  const ro = done && reopen !== "always";
  const chain = signChain(members, { depth, drafter });
  const items = mine ? mineOnly(tab.items) : (tab.items || []);
  const close = () => setDlg(null);
  const toggleMine = () => {
    const n = new URLSearchParams(q);
    if (mine) n.delete("mine"); else n.set("mine", "1");
    setQ(n, { replace: true });
  };
  const handlers = {
    onSrc: (it) => setDlg({ kind: "src", it }),
    onStale: (it) => setDlg({ kind: "stale", it }),
    onRewrite: (it) => onRewrite?.(tab, it),
    onIgnore: (it) => onIgnore?.(tab, it),
    onEdit: (it, text) => (it.src ? setDlg({ kind: "writeback", it, text }) : onEdit?.(tab, it, text, false)),
  };
  const choices = reopenChoices(reopen, { baseline });
  const tier = TIERS[level] || TIERS.sign;
  const scWhy = selfCheckWhy(selfCheck);   // issue 2477：定稿前置“草稿通过自检”，置灰并悬停列未过项
  const fin = finalCheck(level, { chain, pending, code: projectCode, typed: dlg?.typed || "", seen: !!dlg?.seen });
  // #1724：审级通过失败（409 等）留在弹框里提示，不关弹框
  const passRun = (fn) => Promise.resolve().then(fn).then(() => setDlg((d) => d && { ...d, err: "" }))
    .catch((e) => setDlg((d) => d && { ...d, err: e?.message || "通过失败" }));
  const [reason, setReason] = [dlg?.reason || "", (r) => setDlg({ ...dlg, reason: r })];

  return (
    <section className="pnl pad" aria-label={`工作台 · ${title || tab.name}`}>
      <div className="sb wrap">
        {/* issue 2583：同演示 v10.2 工作台不另起标题（节点名在页头），title 只作区域名与弹框标题 */}
        <span className="row wrap">
          <button type="button" className="u-btn sm" aria-pressed={mine} onClick={toggleMine}>只看待我处理</button>
          <button type="button" className="u-btn sm" disabled={!onExport} onClick={() => onExport?.(tab)}>导出编辑</button>
          <button type="button" className="u-btn sm" disabled={!onImport && !projectCode} onClick={() => (onImport ? onImport(tab) : setDlg({ kind: "import" }))}>导入刷新</button>
          {done
            ? <button type="button" className="u-btn sm" onClick={() => setDlg({ kind: "reopen" })}>重开</button>
            : level === "exempt"
              ? <span className="u-chip" title={tier.rule}>免级 · 程序产出</span>
              : <button type="button" className="u-btn sm pri" disabled={state === "blocked" || !onFinal || !!scWhy} title={scWhy || undefined} onClick={() => setDlg({ kind: "final", typed: "", seen: false })}>定稿</button>}
        </span>
      </div>
      {guide && (
        <details className="sub wb-guide" open>
          <summary>首次作业指导</summary>
          {guide.text} {guide.to && <RelLink to={guide.to}>查看完整指导</RelLink>}
        </details>
      )}
      <div className="u-tabs" role="tablist" aria-label="文件页签">
        {tabs.map((t, i) => {
          const m = tabMarks(t);
          return (
            <button key={t.key} type="button" role="tab" aria-selected={i === cur} className={i === cur ? "on" : undefined} onClick={() => setCur(i)}
              title={FORMS[t.form] || FORMS.doc}>{/* issue 2034：形态小字挪到 title，页签可见文字只留 v10 页签名 */}
              {t.name}
              {m.stale && <i className="l-st" role="img" aria-label="需更新" />}
              {m.pend > 0 && <span className="u-chip o">{m.pend}</span>}
            </button>
          );
        })}
      </div>
      {ro && <div className="sub">已定稿 · 只读</div>}
      {state === "blocked" && <div className="sub">前置未完成，先看已有内容。</div>}
      {!done && level !== "exempt" && scWhy && <div className="sub">{scWhy}，处理后再定稿。</div>}
      <div className="wb-body">
        <nav className="col g4 sub" aria-label="目录">
          {(tab.toc || (tab.items || []).filter((i) => tab.form !== "doc" && tab.form ? true : i.kind === "h")).map((i) => (
            <div key={i.id} className={i.mine || i.stale ? "wb-tdot" : undefined}>{i.date ? `${i.date} ` : ""}{i.text}</div>
          ))}
        </nav>
        <div className="col g8" aria-label="编辑区">
          {tab.render ? tab.render() : mine && items.length === 0 ? <div className="sub">没有待我处理的；关掉“只看待我处理”可看全文。</div> : (
            <Pager key={`${tab.key}-${mine}`} items={items}>{(rows) => <Editor tab={tab} rows={rows} ro={ro} handlers={handlers} />}</Pager>
          )}
        </div>
        <ReviewPane tab={tab} chain={chain} hints={hints} onBatchPass={onBatchPass} basisExtra={basisExtra} />
      </div>

      {dlg?.kind === "import" && <Drawer title="导入" onClose={close}><ImportPanel code={projectCode} /></Drawer>}
      {dlg?.kind === "src" && (
        <Modal title={`这段来自 ${dlg.it.src.label}`} onClose={close}>
          <p>{dlg.it.src.what || "上游内容带到本文件的段落。"}</p>
          {dlg.it.src.to && <RelLink to={dlg.it.src.to}>去来源看原文</RelLink>}
        </Modal>
      )}
      {dlg?.kind === "stale" && (
        <Modal title="变了什么" onClose={close}>
          <p><b>{dlg.it.stale.what}</b></p>
          {dlg.it.stale.from && <p className="sub">来自：{dlg.it.stale.from}</p>}
          {dlg.it.stale.to && <RelLink to={dlg.it.stale.to}>看上游</RelLink>}
        </Modal>
      )}
      {dlg?.kind === "writeback" && (
        <Modal title={`这段来自 ${dlg.it.src.label}`} onClose={close} actions={[
          { text: "只改本文件（标记偏离上游）", run: () => { onEdit?.(tab, dlg.it, dlg.text, false); close(); } },
          { text: "同时改项目全景（新修订）", pri: true, run: () => { onEdit?.(tab, dlg.it, dlg.text, true); close(); } },
        ]}>
          <p>你改了来自上游的内容，要同时回写项目全景吗？引用它的其他文件会标“需更新”。</p>
        </Modal>
      )}
      {dlg?.kind === "final" && (
        <Modal title={`定稿 · ${title || tab.name}`} onClose={close} actions={[
          { text: "确认定稿", pri: true, disabled: !fin.ok, run: () => { onFinal?.(chain, level); close(); } },
        ]}>
          <div className="row wrap" data-level={level}>
            <span className={`u-chip ${tier.chip}`}>{tier.name}级</span> <span className="sub">{tier.rule}</span>
          </div>
          {level === "sign" && <>
            <p>定稿后只读，进入定稿链：</p>
            <ol className="lst">{chain.steps.map((s) => <li key={s.role} className={s.missing ? "err" : undefined}>{s.role} · {s.who}{s.concurrent ? "（项目经理兼任）" : ""}</li>)}</ol>
            {projectCode && (
              <label className="col"><span className="sub">二次确认</span>
                <input className="inp" aria-label="二次确认" placeholder={`输入项目代号 ${projectCode} 确认`} value={dlg.typed} onChange={(e) => setDlg({ ...dlg, typed: e.target.value })} />
              </label>
            )}
          </>}
          {level === "review" && <p>{pending > 0 ? `还有 ${pending} 段待审核` : "各段已审核通过，确认后即定稿。"}</p>}
          {level === "review" && pending > 0 && <>
            {onPass && sections.some((x) => !x.passed) && (
              <ul className="lst" aria-label="待审核段">{sections.filter((x) => !x.passed).map((x) => (
                <li key={x.seq} className="row wrap">第 {x.seq} 章 {x.title || ""}
                  <button type="button" className="u-btn sm" onClick={() => passRun(() => onPass(x.seq))}>通过</button></li>
              ))}</ul>
            )}
            {onBatchPass && bulkPassable > 0 && (
              <button type="button" className="u-btn sm" onClick={() => passRun(onBatchPass)}>批量通过与基线一致的 {bulkPassable} 段</button>
            )}
            {dlg.err && <p className="err" role="alert">{dlg.err}</p>}
          </>}
          {level === "glance" && (
            <label className="row"><input type="checkbox" aria-label="已阅" checked={dlg.seen} onChange={(e) => setDlg({ ...dlg, seen: e.target.checked })} />已阅，直接定稿（不需签字）</label>
          )}
          {!fin.ok && <p className="err" role="note">{fin.why}</p>}
          <p className="sub">改过来自上游的段落：定稿前会逐条问你是否写回项目全景。</p>
        </Modal>
      )}
      {dlg?.kind === "reopen" && (
        <Modal title={`重开 · ${title || tab.name}`} onClose={close} actions={choices.filter((c) => c !== "always").map((c) => ({
          text: REOPEN[c].name, pri: c === "version", disabled: c === "version" && reason.trim().length < 2,
          run: () => { onReopen?.(c, reason.trim()); close(); },
        }))}>
          <div className="tbl-wrap">
            <table className="u-tbl" aria-label="重开方式">
              <thead><tr><th>方式</th><th>适用</th></tr></thead>
              <tbody>{Object.entries(REOPEN).map(([k, r]) => <tr key={k} className={choices.includes(k) ? undefined : "sub"}><td>{r.name}</td><td>{r.use}</td></tr>)}</tbody>
            </table>
          </div>
          {choices.includes("always") && <p>这份文件一直可改，直接改即留修订。</p>}
          {choices.length === 0 && (
            <p className="err" role="note">{baseline ? "范围基线只能经变更重开。" : "这份文件不可重开。"}{changeTo && <> <RelLink to={changeTo}>去变更登记册</RelLink></>}</p>
          )}
          {choices.includes("version") && (
            <label className="col"><span className="sub">版本重开原因（必填，至少 2 个字）</span>
              <textarea className="inp" rows={2} aria-label="重开原因" value={reason} onChange={(e) => setReason(e.target.value)} />
            </label>
          )}
        </Modal>
      )}
    </section>
  );
}
