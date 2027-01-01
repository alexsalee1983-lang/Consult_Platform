import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { api } from "../api.js";
import { onChange } from "../push.js";
import { BasisChangedBar, BasisErrataCard, ErrataCard, basisSections, chapterBasis, rewritePrompt, withKeepNote } from "../components/BasisChanged.jsx";
import { useAuth } from "../auth.jsx";
import { LoadFail, Loading } from "../components/common.jsx";
import { PageHeader } from "../components/kit.jsx";
import { ImportButton } from "../components/ImportPanel.jsx";   // 六期 A210 统一导入
import AssistPanel from "../components/AssistPanel.jsx";
import KbSidebar from "../components/KbSidebar.jsx";
import CommentsPanel from "../components/CommentsPanel.jsx";
import Assessment from "../components/Assessment.jsx";   // 五期 A74：成熟度图从分析页移到 D4
import ConfirmCard from "../components/ConfirmCard.jsx";
import BasisPanel from "../components/BasisPanel.jsx";
import D2Pack from "../components/D2Pack.jsx";   // 五期 A58
import D3Facts from "../components/D3Facts.jsx";   // 五期 A60
import ClosingReport from "../components/ClosingReport.jsx";   // 六期 #1149 D14
import PlanRoadmap from "../components/PlanRoadmap.jsx";   // 六期 A115
import DocFiles from "../components/DocFiles.jsx";
import DocBody from "../components/DocBody.jsx";
import OutputMarks from "../components/OutputMarks.jsx";   // 六期 A197：Agent 产出统一标识
import Timeline from "../components/Timeline.jsx";
import DraftJobButton from "../components/DraftJob.jsx";   // issue 2476：让 Agent 起草（后台任务进草稿）         // 六期 A197：对象动态时间线
import { sectionMark, tocDot } from "../kbWritable.js";
import { CATEGORIES as INCIDENT_CATEGORIES } from "../qualityIncidents.js";   // 六期 #1308 抽检发现问题的类别
import UpdateBadge from "../components/UpdateBadge.jsx";
import ProjectProfile from "../components/ProjectProfile.jsx";
import StrictBasis from "../components/StrictBasis.jsx";   // 五期 A70
import DeliverableForm, { StartChoices } from "../components/DeliverableForm.jsx";
import { BatchSign, ClientFeedback, RevisePanel } from "../components/DeliverableModes.jsx";
import { ClientAck } from "../components/ClientAck.jsx";
import { RefreshPanel, ReviewList, useReviewList } from "../components/Rework.jsx";
import { FindingTable, SlideEditor } from "../components/ComponentEdit.jsx";
import { modeOf, nowTodos, signConfirm, statusLabel, STRICT_REVIEW_NOTE } from "../delivModes.js";
import { askConfirm } from "../components/ConfirmDialog.jsx";
import { DraftNotice, useDraft } from "../components/useDraft.jsx";   // 六期 A184 本地草稿
import ExportDialog from "../components/ExportDialog.jsx";   // 六期 issue 1231：统一导出框
import { noteAfterInsert, spliceText } from "../editor/assist.js";
import { applyReplace } from "../editor/selectEdit.js";
import { EmptyState } from "../components/kit.jsx";
import { delivName } from "../delivNames.js";   // 六期 #920：界面只写中文名
import { delivTo } from "../cockpit/navTree.js";
import { useDoneBack } from "../components/FromBack.jsx";
import { fromOf } from "../fromBack.js";
import { fmtTime } from "../localDate.js";
import StatutoryHold from "../components/StatutoryHold.jsx";   // issue 1465
import EditingBy, { outlineKey, sectionKey, useEditPresence } from "../components/EditingBy.jsx";   // issue 1868 F.4
import { usePresence } from "../presence.js";

// 总成 6.8 A3：“知识有更新 · 重写本章”给写稿助手的要求
const KB_REWRITE_PROMPT = "本章用到的知识已补齐为可写，请按更新后的知识重写本章，保留来源标注，不臆造事实。";

// A15：编辑器按需加载（旧文本框于六期 A193 下线）
const DocEditor = lazy(() => import("../components/DocEditor.jsx"));

// 交付件页（五期 A55，示意 15～22，docs/交付链人机分工与页面.md 第一节）：只放四样——
// 现在要你做（左，一行一件，做完消失）/ 交付件预览（中，按产品配置的组件分页签）/ 待确认卡（右）/ 一个状态标签（顶栏）。
// 程序核对过程、来源标注、生成方式、评审过程不上页面（进健康看板与审计）。
// 改法分两类（产品配置 deliverables[].edit）：工具类（D2、D3）只读；文稿类（D1、D4～D8）可改稿，人改过的章标“人工定稿”。
// 由产品配置驱动的同一个页面，不为每个 D 写一页；规则都在后端，界面只按接口返回显示和操作。

function fmt(t) {
  return fmtTime(t);
}

export function Toc({ d, seq, onPick, editable, onOutline, form = null, onForm, onContract, docClass = true, kbw = null, pres = null }) {
  const [editing, setEditing] = useState(false);
  useEditPresence(pres, outlineKey, editing);   // F.4：改大纲时登记，别人看到“正在编辑”
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function save() {
    const titles = text.split("\n").map((t) => t.trim()).filter(Boolean);
    setBusy(true);
    setError("");
    try {
      await onOutline(titles);
      setEditing(false);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="pnl pad" aria-label="目录">
      <div className="sb"><span className="cap">目录</span>
        <EditingBy pres={pres} section={outlineKey} />
        {editable && !editing && (
          <span className="row">
            <button className="u-btn sm" onClick={() => { setText(d.sections.map((s) => s.title).join("\n")); setEditing(true); }}>{d.sections.length ? "改大纲" : "写大纲"}</button>
            <StartChoices form={form} onForm={onForm} onContract={onContract} />
          </span>
        )}
      </div>
      {editing ? (
        <>
          <textarea className="inp" rows={8} aria-label="章节标题" value={text} onChange={(e) => setText(e.target.value)} placeholder="每行一个章节标题" />
          <div className="sub">按位置对应：改了标题的章节，正文留在原位置。</div>
          {error && <div className="err" role="alert">{error}</div>}
          <div className="row">
            <button className="u-btn pri" disabled={busy || !text.trim()} onClick={save}>保存大纲</button>
            <button className="u-btn" disabled={busy} onClick={() => setEditing(false)}>取消</button>
          </div>
        </>
      ) : (
        <ul className="toc">
          {d.sections.map((s) => {
            const dot = tocDot(kbw, s.seq);   // 六期 B48①：每章一个知识小点（可写 / 勉强 / 不能写 / 灰 = 需求未定义）
            return (
            <li key={s.seq}>
              <button className={s.seq === seq ? "on" : undefined} onClick={() => onPick(s.seq)}>
                <span className="mono sub">{s.seq}</span>
                {dot && <i role="img" aria-label={dot.title} title={dot.title}
                  className={`toc-dot ${dot.cls}`} />}
                <span className="t">{s.title}</span>
                <EditingBy pres={pres} section={sectionKey(s.seq)} />
                {s.current_version === 0 ? <span className="u-chip c-n">无正文</span>
                  : s.stale ? <span className="u-chip c-a">需更新</span>
                  : s.human_final && docClass ? <span className="u-chip c-n">人工定稿</span> : null}
              </button>
            </li>
            );
          })}
          {d.sections.length === 0 && <li><EmptyState title="还没有大纲">点上方“写大纲”，或按表单、按合同生成。</EmptyState></li>}
        </ul>
      )}
    </section>
  );
}

function Diff({ lines }) {
  const body = lines.filter((l) => !l.startsWith("---") && !l.startsWith("+++"));
  return (
    <div className="mono diff-b" aria-label="版本差异">
      {body.map((l, i) => (
        <div key={i} className={l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : l.startsWith("@@") ? "hunk" : "ctx"}>
          {l.startsWith("@@") ? "· · ·" : l}
        </div>
      ))}
      {body.length === 0 && <div className="ctx">两个版本没有差异</div>}
    </div>
  );
}

// 五期 B30：写稿助手插入的内容随保存带上（后端只用来判定段落来源，不存原文），最多 50 段
export function withInserted(list, snippet) {
  const t = (snippet || "").trim();
  if (!t) return list || [];
  return [...(list || []), t.slice(0, 20000)].slice(-50);
}

export function Section({ code, dcode, seq, editable, onSaved, signed, docClass = true, sections = [], persist = true, openErrata = false, pres = null }) {
  const [s, setS] = useState(null);
  const [error, setError] = useState(null);
  const [version, setVersion] = useState(null);       // null = 当前版本
  const [diff, setDiff] = useState(null);
  const [edit, setEdit] = useState(null);             // {body, note, inserted}
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [askReq, setAskReq] = useState(null);   // A16① 选区浮层“让助手改”
  const editorRef = useRef(null);     // 编辑器：range() / insert()；未加载完时按正文末尾处理
  const bodyRef = useRef("");
  bodyRef.current = edit?.body ?? "";
  // 六期 A184：正文本机暂存（严格保护不落盘），保存成功或取消清除；回来时提示恢复
  const draft = useDraft(`sec:${code}:${dcode}:${seq}`, edit ? edit.body : null,
    edit ? edit.base : s && s.version === s.current_version ? s.body : undefined, persist);

  // 写稿助手（A15②）：取选中文字、插入回复（来源标注原样保留），修改说明记一笔“含写稿助手插入内容”
  function selectionRange() {
    return editorRef.current?.range() || null;
  }
  // A16① 接受 / 回退改写：原区间文字没变才替换
  function replaceReply(range, snippet) {
    let ok;
    if (editorRef.current) ok = editorRef.current.replaceRange(range.from, range.to, range.text, snippet);
    else {
      const r = applyReplace(bodyRef.current, range, snippet);
      ok = r.ok;
      if (ok) setEdit((e) => ({ ...e, body: r.text }));
    }
    if (ok) setEdit((e) => ({ ...e, note: noteAfterInsert(e.note), inserted: withInserted(e.inserted, snippet) }));
    return ok;
  }
  function insertReply(snippet) {
    if (editorRef.current) editorRef.current.insert(snippet);
    else {
      const r = spliceText(bodyRef.current, undefined, undefined, snippet);
      setEdit((e) => ({ ...e, body: r.text }));
    }
    setEdit((e) => ({ ...e, note: noteAfterInsert(e.note), inserted: withInserted(e.inserted, snippet) }));
  }

  const load = useCallback(() => {
    setError(null);
    return api.section(code, dcode, seq, version).then(setS).catch(setError);
  }, [code, dcode, seq, version]);
  useEffect(() => { setDiff(null); load(); }, [load]);
  useEffect(() => { setVersion(null); setEdit(null); }, [seq]);
  // 六期 A90：本章知识四态与勉强的引用（B70 对账）；取不到不影响写稿
  const [kbw, setKbw] = useState(null);
  const curVer = s?.current_version;
  useEffect(() => { api.kbWritable(code, dcode).then(setKbw).catch(() => setKbw(null)); }, [code, dcode, curVer]);

  // A16② @ 引用与 [ 补全：证据列表进编辑态时取一次（项目成员接口），知识按查询词走已有检索接口（用户可见范围），防抖 300ms
  const [evs, setEvs] = useState(null);
  const [kbHits, setKbHits] = useState([]);
  const [kbErr, setKbErr] = useState("");   // issue 1426：知识检索失败单独提示，不当成“没有命中”
  const kbTimer = useRef(null);
  const editing = !!edit;
  useEditPresence(pres, sectionKey(seq), editing);   // F.4：本章编辑期间登记，取消/保存/切章/卸载释放
  useEffect(() => {
    if (editing && evs === null) api.evidences(code).then(setEvs).catch(() => setEvs([]));
  }, [editing, evs, code]);
  useEffect(() => () => clearTimeout(kbTimer.current), []);
  const onMentionQuery = useCallback((kind, q) => {
    clearTimeout(kbTimer.current);
    if (q.length < 2) return;
    kbTimer.current = setTimeout(() => {
      api.kbSearch({ q, limit: 8 }).then((r) => { setKbErr(""); setKbHits(r.items || []); }).catch((e) => setKbErr(`@ 知识检索没取到：${e.message}`));
    }, 300);
  }, []);
  const mentionRefs = useMemo(() => ({ evidences: evs || [], kb: kbHits, sections, currentSeq: seq }), [evs, kbHits, sections, seq]);

  async function compare() {
    try {
      const r = await api.sectionDiff(code, dcode, seq, s.version, s.current_version);
      setDiff(r.diff);
    } catch (e) {
      setError(e);
    }
  }

  async function save() {
    setBusy(true);
    setSaveError("");
    try {
      await api.putSection(code, dcode, seq, edit.body, edit.note.trim(), s.current_version || null, edit.inserted || []);
      draft.clear();
      setEdit(null);
      setVersion(null);
      await load();
      await onSaved();
    } catch (e) {
      setSaveError(e.message);
    } finally {
      setBusy(false);
    }
  }

  // 总成 6.8 A3：知识补齐后让写稿助手按更新后的知识重写本章（进修改态、锁定全章、预填要求，结果由顾问比对后接受）
  function rewriteForKb() {
    setEdit({ body: s.body, note: "知识有更新，按更新后的知识重写", base: s.body });
    setAskReq({ from: 0, to: s.body.length, text: s.body, prompt: KB_REWRITE_PROMPT, at: Date.now() });
  }

  // 总成 6.7 项目侧：依据换版勘误卡——按新版重写本段（写稿助手锁定本段）/ 保留并注明（段末加注、存新版本）
  const [errata, setErrata] = useState(false);
  useEffect(() => { if (openErrata) setErrata(true); }, [openErrata]);   // 质量事件“引用已废止依据”带 errata=1 进来直接打开
  function rewriteForBasis(para, row) {
    const p = para || { from: 0, to: s.body.length, text: s.body };
    setErrata(false);
    setEdit({ body: s.body, note: "依据已换版，按新版重写", base: s.body });
    setAskReq({ from: p.from, to: p.to, text: p.text, prompt: rewritePrompt(row), at: Date.now() });
  }
  async function keepWithNote(para, row) {
    setBusy(true);
    setSaveError("");
    try {
      await api.putSection(code, dcode, seq, withKeepNote(s.body, para, row), "依据已换版，保留并注明", s.current_version || null, []);
      setErrata(false);
      await load();
      await onSaved();
    } catch (e) {
      setSaveError(e.message);
    } finally {
      setBusy(false);
    }
  }

  if (!s) return <Loading error={error} />;
  const isCurrent = s.version === s.current_version;
  const basisRows = editable && !signed && isCurrent && !edit && s.version > 0 ? chapterBasis(sections, s.seq) : [];
  const unresolved = s.sources?.unresolved || [];
  const mark = sectionMark(kbw, s.seq);

  return (
    <section className="pnl doc-pnl" aria-label="章节正文">
      <div className="vhead">
        <div className="sb wrap g8">
          <span className="mono sub">{delivName(dcode)} / 第 {s.seq} 章 / {s.version ? `v${s.version}` : "无正文"}{!isCurrent && "（历史版本）"}</span>
          {s.version > 0 && !s.agent_code && docClass && <span className="u-chip c-g">人工定稿</span>}
          {s.version > 0 && s.agent_code && <OutputMarks marks={s.marks} />}
          <EditingBy pres={pres} section={sectionKey(s.seq)} />
          {mark?.chip && <span className={`u-chip ${mark.chip[0]}`} title={mark.title}>{mark.chip[1]}</span>}
          {mark?.updated && editable && isCurrent && !edit && s.version > 0 && (
            <UpdateBadge label="知识有更新 · 重写本章" title="写本章时知识不能写或勉强，现在已补齐为可写" onClick={rewriteForKb} />
          )}
          {basisRows.length > 0 && (
            <UpdateBadge label="依据已换版 · 看勘误" title="本章所引依据已换版或废止" onClick={() => setErrata((x) => !x)} />
          )}
          <div className="row">
            {s.versions.length > 1 && (
              <select className="sm" aria-label="版本" value={version ?? ""} onChange={(e) => setVersion(e.target.value ? Number(e.target.value) : null)}>
                <option value="">当前版本 v{s.current_version}</option>
                {s.versions.filter((v) => v.version !== s.current_version).map((v) => (
                  <option key={v.version} value={v.version}>v{v.version} · {fmt(v.created_at) || v.author}</option>
                ))}
              </select>
            )}
            {!isCurrent && <button className="u-btn sm" onClick={diff ? () => setDiff(null) : compare}>{diff ? "收起对比" : "与当前版本对比"}</button>}
            {editable && isCurrent && !edit && <button className="u-btn sm" onClick={() => setEdit({ body: s.body, note: "", base: s.body })}>{s.version ? "修改本章" : "写正文"}</button>}
            {editable && !signed && isCurrent && !edit && <DraftJobButton code={code} dcode={dcode} seq={s.seq} onDone={() => { load(); onSaved?.(); }} />}
          </div>
        </div>
        <h2 className="h1">{s.title}</h2>
        {errata && basisRows.length > 0 && (
          <BasisErrataCard rows={basisRows} body={s.body} busy={busy} onRewrite={rewriteForBasis} onKeep={keepWithNote} onClose={() => setErrata(false)} />
        )}
        {errata && saveError && !edit && <div className="err" role="alert">{saveError}</div>}
        {mark?.weakRefs.length > 0 && (
          <div className="sub" aria-label="勉强的引用">勉强的引用：{mark.weakRefs.map((x) => (
            <span key={x.ref} className="u-chip c-a mono mr-2" title={x.why}>{x.ref} · {x.why}</span>
          ))}</div>
        )}
      </div>
      <div className="doc-wrap">
        {error && <div className="err">{error.message}</div>}
        {editable && isCurrent && <DraftNotice draft={draft.pending} what="正文修改"
          onRestore={() => setEdit({ body: draft.pending.value, note: "", base: s.body })} onDiscard={draft.clear} />}
        {diff && <Diff lines={diff} />}
        {edit ? (
          <div className="assist-grid">
          <div className="col g8 mw0">
            <Suspense fallback={<Loading inline what="编辑器" />}>
              <DocEditor ref={editorRef} onAsk={(r) => setAskReq({ ...r, at: Date.now() })} value={edit.body} onChange={(body) => setEdit((e) => ({ ...e, body }))} unresolved={new Set(unresolved)}
                refs={mentionRefs} onMentionQuery={onMentionQuery}
                placeholder="Markdown；@ 引用证据、知识、章节，[ 补全来源编号" />
              {kbErr && <div className="err sub" role="alert">{kbErr}</div>}
            </Suspense>
            <details className="sub">
              <summary>来源标注写法</summary>
              写成 [I-01] [D-12] [O-05] [S-02] [L4-…] [推断]；编辑器里显示为标签，退格整体删除。
            </details>
            <input className="inp" maxLength={500} aria-label="修改说明" value={edit.note} placeholder="修改说明（可选）" onChange={(e) => setEdit({ ...edit, note: e.target.value })} />
            <div className="sub">保存会新建一个版本，旧版本保留。正文先过机密级检测，命中不保存。{signed ? "" : "待签署时修改会退回起草中。"}</div>
            {saveError && <div className="err" role="alert">{saveError}</div>}
            <div className="row">
              <button className="u-btn pri" disabled={busy || !edit.body.trim()} onClick={save}>{busy ? "保存中…" : "保存为新版本"}</button>
              <button className="u-btn" disabled={busy} onClick={() => { draft.clear(); setEdit(null); }}>取消</button>
            </div>
          </div>
          <div className="col g14 mw0">
            <AssistPanel code={code} dcode={dcode} seq={seq} getContext={() => bodyRef.current}
              getRange={selectionRange} onInsert={insertReply} onReplace={replaceReply} request={askReq} />
            <CommentsPanel code={code} dcode={dcode} seq={seq} />
            <KbSidebar code={code} dcode={dcode} seq={seq} onInsert={insertReply} />
          </div>
          </div>
        ) : s.version ? (
          <DocBody body={s.body} unresolved={unresolved} refs={false} paper />
        ) : (
          <EmptyState title="本章还没有正文">点“编辑”自己写，或请写稿助手起草。</EmptyState>
        )}
      </div>
    </section>
  );
}

const MIN_WAIVE_REASON = 10; // 与后端 quality.MIN_WAIVE_REASON 一致

// 项目经理驳回评审 Agent 提出的一条阻断（必须写理由；平台规则的阻断不能驳回）
function Waive({ code, dcode, rid, issue, onDone }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit() {
    setBusy(true);
    setError("");
    try {
      onDone(await api.waive(code, dcode, rid, issue, reason.trim()));
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }
  const short = reason.replace(/\s/g, "").length < MIN_WAIVE_REASON;
  if (!open) return <button className="u-btn sm" onClick={() => setOpen(true)}>驳回</button>;
  return (
    <div className="col g6">
      <textarea className="inp" rows={2} maxLength={2000} aria-label="驳回理由" value={reason} placeholder={`驳回理由（必填，至少 ${MIN_WAIVE_REASON} 字，记入签署记录）`}
        onChange={(e) => setReason(e.target.value)} />
      {error && <div className="err" role="alert">{error}</div>}
      <div className="row">
        <button className="u-btn pri" disabled={busy || short} onClick={submit}>确认驳回</button>
        <button className="u-btn" disabled={busy} onClick={() => setOpen(false)}>取消</button>
      </div>
    </div>
  );
}

// “现在要你做”里点“看阻断问题”才展开：只列没处理的阻断，逐条改或由项目经理写理由驳回（评审过程、计数不上页面）
function BlockingIssues({ code, dcode, r, isManager, onChanged }) {
  const [detail, setDetail] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api.review(code, dcode, r.id).then(setDetail).catch((e) => setError(e.message));
  }, [code, dcode, r.id]);
  if (error) return <div className="err" role="alert">{error}</div>;
  if (!detail) return <Loading />;
  const open = detail.issues.map((x, i) => [x, i]).filter(([x, i]) => x.severity === "阻断" && x.status !== "已驳回"
    && !detail.waivers.some((v) => v.issue === i));
  return (
    <ul className="lst issues" aria-label="阻断问题">
      {open.map(([x, i]) => (
        <li key={i}>
          {x.location && <div className="sub">{x.location}</div>}
          <div>{x.problem}</div>
          {x.suggestion && <div className="sub">建议：{x.suggestion}</div>}
          {x.waivable && isManager && !r.stale && (
            <Waive code={code} dcode={dcode} rid={r.id} issue={i} onDone={(res) => { setDetail(res); onChanged(); }} />
          )}
        </li>
      ))}
      {open.length === 0 && <li className="sub">没有待处理的阻断</li>}
    </ul>
  );
}

const ACT_LABEL = { submit: "提交签署", sign: "签署", "accept-all": "全部按推荐处理", merged: "核对并签署", review: "重新核对", blocking: "看阻断问题",
  "section-review": "看修订痕迹", expert: "审阅", sample: "抽检", regenerate: "重新生成" };

// 五期 A83：复核某章当前版本——看修订痕迹（与上一版的差异；只有第 1 版时看全文），再点“复核通过”
function SectionReview({ code, dcode, seq, version, onChanged }) {
  const [lines, setLines] = useState(null);
  const [body, setBody] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    (version > 1 ? api.sectionDiff(code, dcode, seq, version - 1, version).then((r) => setLines(r.diff))
      : api.section(code, dcode, seq, version).then((r) => setBody(r.body))).catch((e) => setError(e.message));
  }, [code, dcode, seq, version]);
  async function pass() {
    setBusy(true);
    setError("");
    try {
      await api.reviewSection(code, dcode, seq, version);
      await onChanged();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="col g6" aria-label={`复核第 ${seq} 章`}>
      {lines && <Diff lines={lines} />}
      {body !== null && <div className="mono diff-b"><div className="ctx">{body}</div></div>}
      <div className="row"><button className="u-btn pri" disabled={busy || (lines === null && body === null)} onClick={pass}>复核通过</button></div>
      {error && <div className="err" role="alert">{error}</div>}
    </div>
  );
}

// 现在要你做：一行一件，做完消失（行由 delivModes.nowTodos 推出）
function NowTodo({ code, dcode, so, rows, isManager, onChanged }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [returning, setReturning] = useState(false);
  const [comment, setComment] = useState("");
  const [showBlocking, setShowBlocking] = useState(false);
  const [reviewing, setReviewing] = useState(null);
  const [expertOpen, setExpertOpen] = useState(false);
  const [sampleOpen, setSampleOpen] = useState(false);
  const [category, setCategory] = useState("");

  async function act(a, text = "", row = null) {
    if (a === "expert") { setExpertOpen((x) => !x); return; }
    if (a === "sample") { setSampleOpen((x) => !x); return; }
    if (a === "blocking") { setShowBlocking((x) => !x); return; }
    if (a === "section-review") { setReviewing((x) => (x === row.seq ? null : row.seq)); return; }
    const ask = signConfirm(a, delivName(dcode), row?.n || 0);
    if (ask && !(await askConfirm(ask))) return;
    setBusy(true);
    setError("");
    try {
      if (a === "merged") await api.signMerged(code, dcode);
      else if (a === "accept-all") await api.acceptRecommended(code, dcode);
      else if (a === "review") await api.startReview(code, dcode);
      else if (a === "regenerate") await api.regenerateFacts(code);
      else if (a === "expert-approve" || a === "expert-return") await api.expertReview(code, dcode, a.slice(7), text);
      else if (a === "sample-pass" || a === "sample-issue") await api.sampleReview(code, dcode, a.slice(7), text, a === "sample-issue" ? category : "");
      else await api.signoffAction(code, dcode, a, text);
      setComment("");
      setReturning(false);
      setExpertOpen(false);
      setSampleOpen(false);
      setCategory("");
      await onChanged(a);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  const disabled = (a) => busy || (a === "sign" && (!so.gate || !!so.sign_block || !!so.expert_block)) || (a === "submit" && !so.gate)
    || (a === "merged" && !so.merged_ready);

  return (
    <section className="pnl pad" aria-label="现在要你做">
      <span className="cap">现在要你做</span>
      {so.status === "review" && so.submitted_by === "platform" && (
        <div className="note-amber" role="status">已由平台自动提交，等项目经理签署</div>
      )}
      <ul className="lst">
        {rows.map((t, i) => (
          <li key={t.key} className="todo ai-s" style={{ "--i": i }}>
            <span className={`u-chip ${t.wait ? "c-n" : "c-a"}`} aria-hidden="true">{t.wait ? "·" : i + 1}</span>
            <div className="col f1 mw0 g4">
              <span>{t.text}</span>
              {t.hint && <span className="sub">{t.hint}</span>}
              {t.act && (
                <div className="row wrap">
                  <button className={["blocking", "section-review", "accept-all"].includes(t.act) ? "u-btn sm" : "u-btn pri"} disabled={disabled(t.act)} onClick={() => act(t.act, "", t)}>
                    {(t.act === "blocking" && showBlocking) || (t.act === "section-review" && reviewing === t.seq) || (t.act === "expert" && expertOpen) || (t.act === "sample" && sampleOpen) ? "收起" : ACT_LABEL[t.act]}</button>
                  {t.act === "sign" && isManager && !returning && <button className="u-btn sm" disabled={busy} onClick={() => setReturning(true)}>退回修改</button>}
                </div>
              )}
              {t.act === "sign" && returning && (
                <div className="col g6">
                  <textarea className="inp" rows={3} maxLength={2000} aria-label="退回理由" value={comment} placeholder="退回理由（必填）" onChange={(e) => setComment(e.target.value)} />
                  <div className="row">
                    <button className="u-btn pri" disabled={busy || !comment.trim()} onClick={() => act("return", comment.trim())}>确认退回</button>
                    <button className="u-btn" disabled={busy} onClick={() => setReturning(false)}>取消</button>
                  </div>
                </div>
              )}
              {t.act === "expert" && expertOpen && (
                <div className="col g6">
                  {so.review_basis === "summary_cards" && <div className="sub" role="note" aria-label="审阅依据">{STRICT_REVIEW_NOTE}，依据看“更多资料 › 起草依据 · 摘要卡”。</div>}
                  <textarea className="inp" rows={3} maxLength={2000} aria-label="审阅意见" value={comment} placeholder="审阅意见（驳回必填）" onChange={(e) => setComment(e.target.value)} />
                  <div className="row">
                    <button className="u-btn pri" disabled={busy} onClick={() => act("expert-approve", comment.trim())}>审阅通过</button>
                    <button className="u-btn" disabled={busy || !comment.trim()} onClick={() => act("expert-return", comment.trim())}>驳回，回到起草</button>
                  </div>
                </div>
              )}
              {t.act === "sample" && sampleOpen && (
                <div className="col g6" aria-label="事后抽检">
                  <textarea className="inp" rows={3} maxLength={2000} aria-label="抽检说明" value={comment} placeholder="抽检说明（发现问题必填）" onChange={(e) => setComment(e.target.value)} />
                  <select className="inp" aria-label="问题类别" value={category} onChange={(e) => setCategory(e.target.value)}>
                    <option value="">问题类别（发现问题必选）</option>
                    {Object.entries(INCIDENT_CATEGORIES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                  <div className="row">
                    <button className="u-btn pri" disabled={busy} onClick={() => act("sample-pass", comment.trim())}>抽检通过</button>
                    <button className="u-btn" disabled={busy || !comment.trim() || !category} onClick={() => act("sample-issue", comment.trim())}>发现问题，登记质量事件</button>
                  </div>
                </div>
              )}
              {t.act === "section-review" && reviewing === t.seq && (
                <SectionReview code={code} dcode={dcode} seq={t.seq} version={t.version} onChanged={async () => { setReviewing((x) => (x === t.seq ? null : x)); await onChanged(); }} />
              )}
              {t.act === "blocking" && showBlocking && so.latest_review && (
                <BlockingIssues code={code} dcode={dcode} r={so.latest_review} isManager={isManager} onChanged={onChanged} />
              )}
            </div>
          </li>
        ))}
        {rows.length === 0 && <li className="sub">现在没有要你做的事</li>}
      </ul>
      {error && <div className="err" role="alert">{error}</div>}
    </section>
  );
}

// 表格类组件（发现表以外）由程序按依据生成，只读，随导出下载
function TableNote({ tab }) {
  return (
    <section className="pnl pad" aria-label={tab.label}>
      <div className="sub">{tab.components.join("、")}：由程序按依据生成，只读；要改就改生成依据或处理右边的卡片，再重新生成。随阶段包导出下载。</div>
    </section>
  );
}

export default function Deliverable({ code, dcode }) {
  const { user } = useAuth();
  const pres = usePresence(code, "deliverable", dcode);   // 六期 issue 1868 F.4：段旁“正在编辑”
  const navigate = useNavigate();
  const location = useLocation();
  const fromTasks = Boolean(fromOf(location));   // 六期 #919 / A186：带来源进来的，签完或退回后 replace 回来源
  const done = useDoneBack();
  const [p, setP] = useState(null);
  const [d, setD] = useState(null);
  const [so, setSo] = useState(null);
  const [ask, setAsk] = useState(0);   // 五期 A56：只有你知道的缺几项必填
  const [rv, setRv] = useState(null);           // A26 一键修订状态
  const [cards, setCards] = useState([]);
  const [members, setMembers] = useState([]);
  const [membersBad, setMembersBad] = useState(false);   // 六期 A157（CS27）：成员取不到不当成“非项目经理”，提示重试
  const loadMembers = useCallback(() => {
    setMembersBad(false);
    api.members(code).then(setMembers).catch(() => setMembersBad(true));
  }, [code]);
  const [seq, setSeq] = useState(1);
  const [cmtTick, setCmtTick] = useState(0);   // issue 1231：导入客户批注后重读批注合并
  const [error, setError] = useState(null);
  const [exporting, setExporting] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [notice, setNotice] = useState("");
  const [submitted, setSubmitted] = useState(false);   // 六期 #965 CS21：提交送签后给下一步
  useEffect(() => setSubmitted(false), [code, dcode]);
  const [contractFile, setContractFile] = useState(null);
  const [form, setForm] = useState(null);        // A14②：D1、D2 表单定义，没有表单为 null
  const [formOpen, setFormOpen] = useState(false);
  const [rl, loadRl] = useReviewList(code, dcode);   // A35 审阅清单
  const [tab, setTab] = useState(0);                 // A55 预览页签（按产品配置组件）
  const [intentTick, setIntentTick] = useState(0);  // A35 保存后识别改动意图
  const [kbw, setKbw] = useState(null);             // B48① 目录每章知识小点（A90 kb-writable）
  const rev = d?.revision;
  // 总成 6.7 项目侧：质量事件“引用已废止依据”去向勘误卡（?errata=1）——在办件跳到第一章受影响章节并打开依据换版勘误卡，
  // 已签件由 ErrataCard 直接展开勘误页；只在首次载入时生效一次
  const wantErrata = new URLSearchParams(location.search).get("errata") === "1";
  const [errataSeq, setErrataSeq] = useState(0);
  const errataDone = useRef(false);
  useEffect(() => {
    if (!wantErrata || !d || errataDone.current) return;
    errataDone.current = true;
    if (d.status === "signed") return;
    const r = basisSections(d.sections)[0];
    if (!r) return;
    setSeq(r.seq);
    setErrataSeq(r.seq);
    if (d.tabs?.length) setTab(Math.max(0, d.tabs.findIndex((x) => x.view === "doc")));
  }, [wantErrata, d]);
  useEffect(() => { api.kbWritable(code, dcode).then(setKbw).catch(() => setKbw(null)); }, [code, dcode, rev]);

  const loadForm = useCallback(() => {
    api.deliverableForm(code, dcode).then(setForm).catch(() => setForm(null));
  }, [code, dcode]);

  const load = useCallback(async () => {
    try {
      const [dd, ss, cc] = await Promise.all([api.deliverable(code, dcode), api.signoff(code, dcode),
        api.projectConfirmations(code, "open")]);
      setD(dd);
      setSo(ss);
      setCards(cc.filter((c) => c.deliverable_code === dcode));
      setError(null);
      api.reviseState(code, dcode).then(setRv).catch(() => setRv(null));
      loadRl();
    } catch (e) {
      setError(e);
    }
  }, [code, dcode, loadRl]);

  useEffect(() => {
    setD(null); setSo(null); setRv(null); setSeq(1); setTab(0); setNotice(""); setForm(null); setFormOpen(false); setContractFile(null);
    loadForm();
    api.project(code).then(setP).catch(setError);
    loadMembers();
    load();
  }, [code, dcode, load, loadForm, loadMembers]);

  // 评审、修订、刷新在后台跑：进行中时有变化推送就刷新（六期 A198 单一推送通道，替代 3 秒轮询；过程不上页面，只为结果出来后“现在要你做”及时更新）
  const active = (so?.latest_review && ["queued", "running"].includes(so.latest_review.status)) || ["queued", "running"].includes(rv?.status)
    || ["queued", "running"].includes(rl?.refresh?.status);
  useEffect(() => {
    if (!active) return undefined;
    return onChange(null, load);
  }, [active, load]);

  const precheck = useCallback((edition) => api.exportPrecheck(code, dcode, edition), [code, dcode]);   // 六期 #1277

  async function exportFile(fn, edition = "") {
    setExporting(true);
    setNotice("");
    try {
      const r = await fn(code, dcode, edition);
      setExportOpen(false);
      setNotice(`已导出 ${r.name}${r.exportId ? `（导出编号 ${r.exportId}，已自动登记）` : ""}`);
    } catch (e) {
      setNotice(`导出失败：${e.message}`);
    } finally {
      setExporting(false);
    }
  }

  if (!p || !d || !so) return <Loading error={error} />;
  const strict = p.tier === "strict";
  const signed = d.status === "signed";
  const dropped = d.dropped != null;   // 五期 A57：定制项整份去掉（项目经理已确认）→ 变灰只读
  const docClass = (d.edit || "doc") !== "tool";
  const editable = docClass && !signed && !dropped;
  const isManager = members.some((m) => m.username === user?.username && m.project_role === "manager");
  const cur = d.sections.find((s) => s.seq === seq) ? seq : d.sections[0]?.seq;
  const mode = modeOf(d, so, rv);
  const tabs = d.tabs?.length ? d.tabs : [{ format: "docx", label: "正文 · Word", view: "doc", components: [] }];
  const t = tabs[Math.min(tab, tabs.length - 1)];
  const rows = nowTodos({ d, so, cards: cards.length, isManager, edit: d.edit, form, ask: signed ? 0 : ask,
    recommended: cards.filter((c) => c.recommendation && c.kind !== "客户意见" && c.kind !== "意见处理").length });
  const hasPpt = tabs.some((x) => x.format === "pptx");
  const docTab = Math.max(0, tabs.findIndex((x) => x.view === "doc"));
  const profile = !signed && !dropped ? <ProjectProfile code={code} dcode={dcode} onMissing={setAsk} onSaved={load} /> : null;

  return (
    <>
      <PageHeader cap={p.code} title={d.title}>
        <span className={`u-chip ${dropped ? "c-n" : signed ? "c-g" : so.status === "review" ? "c-a" : "c-c"}`} aria-label="状态">{dropped ? "已去掉" : statusLabel(d, so)}</span>
        {fromTasks && <Link className="u-btn sm" to="/my-tasks">回到我的任务</Link>}
        <select className="sm" aria-label="切换交付件" value={d.code} onChange={(e) => navigate(delivTo(code, e.target.value))}>
          {p.deliverables.map((x) => <option key={x.code} value={x.code}>{x.code} {x.title}</option>)}
        </select>
        <button className="u-btn" disabled={exporting || !d.sections.length} onClick={() => setExportOpen(true)}>{exporting ? "导出中…" : "导出"}</button>
        {exportOpen && <ExportDialog title={d.title} hasPpt={hasPpt} busy={exporting} precheck={precheck} onClose={() => setExportOpen(false)}
          onExport={(fmt, edition) => exportFile(fmt === "pptx" ? api.exportPpt : api.exportWord, edition)} />}
        {editable && !strict && d.sections.length > 0 && <ImportButton code={code} onChanged={load} disabled={exporting} />}
      </PageHeader>
      {membersBad && <LoadFail what="项目成员（影响签署、退回等按钮）" onRetry={loadMembers} />}
      {notice && <div className={/^(导出|传回)失败/.test(notice) ? "err" : "sub"} role="status">{notice}</div>}
      {submitted && so.status === "review" && (() => {
        const next = p.deliverables.find((x) => x.code !== dcode && x.status === "not_started");
        return (
          <div className="pnl pad row" role="status" aria-label="提交后下一步">
            <span>已提交，等项目经理签署。</span>
            {next && <Link className="u-btn sm" to={delivTo(code, next.code)}>接着写 {next.code} {next.title}</Link>}
            <Link className="u-btn sm" to={`/project/${encodeURIComponent(code)}`}>回驾驶舱</Link>
          </div>
        );
      })()}
      {error && <div className="err">{error.message}</div>}
      {strict && (
        <div className="note-vio" role="note" aria-label="严格保护">
          严格保护项目：只写占位符版本，不写真名、IP、产品名和原话。
          <details className="mt6">
            <summary>详情</summary>
            占位符如【客户】【系统A】【人员1】，来源标 [S-xx]，平台写入时检查。导出的 Word 带回现场，用现场工具按对照表回填成正式稿。
          </details>
        </div>
      )}
      {dropped && <div className="pnl pad sub" role="note" aria-label="已去掉">按定制项 C-{d.dropped} 整份去掉，项目经理已确认：驾驶舱不再等它，下游交付件不引用。撤回该定制项即恢复。</div>}
      {!dropped && d.facts_hint && <div className="pnl pad sub" role="note" aria-label="事实清单未生成原因">{d.facts_hint}</div>}
      <div className={`kb3${dropped ? " op5" : ""}`}>
        <div className="col g14 mw0">
          {!dropped && !signed && <BasisChangedBar sections={d.sections} onPick={(n) => { setSeq(n); setTab(docTab); }} />}
          {!dropped && signed && <ErrataCard code={code} dcode={dcode} sections={d.sections} revision={d.revision} autoOpen={wantErrata}
            onPick={(n) => { setSeq(n); setTab(docTab); }} />}
          {!dropped && <NowTodo code={code} dcode={dcode} so={so} rows={rows} isManager={isManager}
            onChanged={(a) => { if (a === "submit") setSubmitted(true); return fromTasks && ["sign", "merged", "return"].includes(a) ? done() : load(); }} />}
          {mode === 1 && editable && <RevisePanel code={code} dcode={dcode} rv={rv} editable={editable} onChanged={load} />}
          {mode === 3 && !so.merged && <ClientFeedback code={code} dcode={dcode} sections={d.sections} strict={strict}
            onChanged={async () => { await load(); setCmtTick((t) => t + 1); }} />}
          {mode === 3 && !so.merged && <CommentsPanel code={code} dcode={dcode} source="client" refresh={cmtTick} />}
          {so.merged && isManager && <BatchSign onChanged={load} />}
          {ask > 0 && profile}
          <Toc d={d} seq={cur} onPick={(n) => { setSeq(n); setTab(docTab); }} editable={editable} docClass={docClass} kbw={kbw} pres={pres}
            form={formOpen ? null : form} onForm={() => { setContractFile(null); setFormOpen(true); }}
            onContract={strict ? null : (f) => { setContractFile(f); setFormOpen(true); }}
            onOutline={async (titles) => { await api.putOutline(code, dcode, titles, d.revision); await load(); }} />
          {dcode === "D8" && editable && <ClosingReport code={code} strict={strict} onChanged={load} />}
          {/* 六期 A163 CS15：“现在要你做”与目录常驻，档案、依据、文件、评审等次要面板默认收起 */}
          <details className="pnl pad" aria-label="更多资料">
            <summary>更多资料（档案、依据、文件、评审）</summary>
            <div className="col g14 mt10">
              {!(ask > 0) && profile}
              {(dcode === "D4" || dcode === "D5") && <ClientAck code={code} dcode={dcode} tick={`${so.status}-${d.revision}`} onChanged={load} />}
              {strict && <StrictBasis code={code} tick={`${so.status}-${d.revision}`} />}
              <BasisPanel code={code} dcode={dcode} tick={`${so.status}-${d.revision}`} onChanged={load} />
              {dcode === "D2" && <D2Pack code={code} tick={`${so.status}-${d.revision}`} onChanged={load} />}
              {dcode === "D3" && <D3Facts code={code} tick={`${so.status}-${d.revision}`} />}
              {(dcode === "D5" || dcode === "D7") && <PlanRoadmap code={code} tick={`${so.status}-${d.revision}`} />}
              <DocFiles code={code} dcode={dcode} editable={editable} onChanged={load} />
              <StatutoryHold code={code} dcode={dcode} d={d} isManager={isManager} onChanged={load} />
              {editable && <ReviewList rl={rl} onPick={(n) => { setSeq(n); setTab(docTab); }} />}
            </div>
          </details>
          <Timeline key={`${code}/${dcode}`} code={code} deliverable={dcode} title="本交付件动态" />
        </div>
        <div className="mw0">
          {d.sections.length > 0 && !formOpen && (
            <div role="tablist" aria-label="组件切换" className="row wrap mb-3">
              {tabs.map((x, i) => (
                <button key={x.format} type="button" role="tab" aria-selected={x === t} className={`u-btn sm${x === t ? " on" : ""}`}
                  onClick={() => setTab(i)}>{x.label}</button>
              ))}
            </div>
          )}
          {!docClass && d.sections.length > 0 && <div className="sub mb-2">只读：由程序按依据生成。要改就改生成依据或处理右边的卡片，再重新生成。</div>}
          {formOpen && form ? <DeliverableForm code={code} dcode={dcode} form={form} initialFile={contractFile}
            onCancel={() => { setFormOpen(false); setContractFile(null); }}
            onDone={async () => { setFormOpen(false); setContractFile(null); setNotice("已按表单成稿"); await load(); loadForm(); }} />
            : !d.sections.length ? <div className="pnl pad sub">这份交付件还没有正文。{editable && form?.writable ? "可以点左侧“写大纲”旁边的“按表单成稿”或“按合同生成”，或自己写大纲。" : "起草完会通知你；页面上只会出现要你处理的事。"}</div>
            : t.view === "slides" ? <SlideEditor code={code} dcode={dcode} editable={editable} onChanged={load} />
            : t.view === "findings" ? <FindingTable code={code} editable={editable} onChanged={load} />
            : t.view === "table" ? <TableNote tab={t} />
            : cur ? (
              <>
                <Section key={`${dcode}-${cur}`} code={code} dcode={dcode} seq={cur} editable={editable} signed={signed} docClass={docClass} persist={!strict} pres={pres}
                  onSaved={async () => { await load(); setIntentTick((n) => n + 1); }} sections={d.sections} openErrata={errataSeq === cur} />
                {editable && <RefreshPanel code={code} dcode={dcode} seq={cur} rl={rl} editable={editable} intentTick={intentTick} onChanged={load} />}
              </>
            ) : null}
          {dcode === "D4" && !formOpen && <Assessment code={code} />}
        </div>
        <div className="col g14 mw0">
          <section className="pnl pad" aria-label="待你确认">
            <div className="sb"><span className="cap">待你定</span><span className="mono tx-a">{cards.length}</span></div>
            <ul className="lst">
              {cards.map((c) => <ConfirmCard key={c.id} c={c} onDone={load} />)}
              {cards.length === 0 && <li className="sub">本交付件没有待确认事项。<Link to={`/project/${encodeURIComponent(code)}`}>回驾驶舱</Link></li>}
            </ul>
          </section>
        </div>
      </div>
    </>
  );
}

// #1090 C11：离线稿删掉的事实引用不直接合并，平台保留并转成“离线删引用”批注，在评审意见里逐条处理
export function KeptRefs({ kept }) {
  const rows = Object.entries(kept || {});
  if (!rows.length) return null;
  return (
    <div className="sub" role="status" aria-label="离线删引用">
      离线稿删掉的事实引用已保留、转成批注，请在评审意见里确认：
      {rows.map(([seq, refs]) => <span key={seq} className="u-chip c-a">第 {seq} 章 {refs.join(" ")}</span>)}
    </div>
  );
}
