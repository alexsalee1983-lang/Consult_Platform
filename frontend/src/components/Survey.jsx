import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import SelfEval from "./SelfEval.jsx";
import { LoadFail, useFails } from "./common.jsx";
import { clampInterval, registerShell, REMIND_CHOICES, REMIND_DEFAULT_MIN, reminderState } from "../survey/offline.js";
import { clashes, itemsByQid, PHASES, phases, REASONS, sourceLabel } from "../survey/agenda.js";
import { xlsxPreview } from "../survey/xlsxPreview.js";
import { canPersist, checkResponses, clearDraft, listDrafts, loadDraft, progress, resultsBody, saveDraft } from "../survey/draft.js";

const store = () => globalThis.localStorage;
const blank = () => ({ respondent_role: "", answers: {} });

// 四期 E2②a：项目驾驶舱“调研助手”。按包填答（可多份答卷）→ 回传。
// 五期 A59：只用已发布（项目经理已签署）的 D2 调研包，不再在这里生成调研包；现场议程并入 D2“现场访谈”（D2 页显示），
// 事实确认移到 D3 页（A60）。D2 未发布时不能开始填答。
// 四期 E3③：现场议程按受访角色分三段（快速确认 → 议程 → 补问），填答按这个顺序走；选项与答案池已有答案不一致时实时提示。
// 证据不足由平台自动分流（补资料请求 / 进议程 / 转人工确认卡），这里只展示。
// 普通档草稿存本机浏览器，断网可继续填，回传成功即清；严格保护本机留存待负责人决定（#429），草稿只在内存、刷新即丢。
export default function Survey({ code, tier }) {
  const persist = canPersist(tier);
  const [packs, setPacks] = useState(null);
  const [pub, setPub] = useState(null);           // 已发布 D2 的调研包；未发布时 {error}
  const [drafts, setDrafts] = useState([]);
  const [open, setOpen] = useState(null);         // {pack, responses}
  const [idx, setIdx] = useState(0);
  const [errs, setErrs] = useState([]);
  const [error, setError] = useState("");
  const [ok, setOk] = useState("");
  const [busy, setBusy] = useState(false);
  const [agenda, setAgenda] = useState(null);
  const [phase, setPhase] = useState("quick_confirm");
  const [preview, setPreview] = useState(false);   // issue 2427：预览 Excel 弹框
  // 严格保护定时导出摘要卡提醒：计时与间隔只在内存，不写 storage（E2②b）
  const [interval, setIntervalMin] = useState(REMIND_DEFAULT_MIN);
  const [since, setSince] = useState(() => Date.now());
  const [now, setNow] = useState(() => Date.now());

  // 普通档注册离线壳（只缓存页面壳与静态资源，不缓存接口和答卷）；严格保护不注册。开发模式没有 /sw.js，跳过
  useEffect(() => {
    if (import.meta.env?.PROD) registerShell(globalThis.navigator, tier).catch(() => {});   // 可忽略：离线壳注册失败只影响断网打开，在线答卷不受影响
  }, [tier]);
  useEffect(() => {
    if (persist || !open) return undefined;
    const t = setInterval(() => setNow(Date.now()), 30000);
    return () => clearInterval(t);
  }, [persist, open]);
  const remind = reminderState(since, now, interval);
  const exported = () => { const t = Date.now(); setSince(t); setNow(t); };

  const { bad, load: track } = useFails();
  const load = useCallback(() => {
    track("packs", () => api.surveyPacks(code), setPacks);
    api.d2Pack(code).then(setPub).catch((e) => setPub({ error: e.message }));   // 失败原因显示在下方“开始现场填答”一行
    track("agenda", () => api.surveyAgenda(code), setAgenda);
    if (persist) setDrafts(listDrafts(store(), code));
  }, [code, persist, track]);
  useEffect(load, [load]);

  function edit(next) {
    setOpen(next);
    if (persist) {
      saveDraft(store(), next.pack, next.responses, new Date().toISOString());
      setDrafts(listDrafts(store(), code));
    }
  }

  async function run(fn) {
    setBusy(true);
    setError("");
    setOk("");
    try {
      await fn();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const start = () => {
    setIdx(0);
    setErrs([]);
    const d = persist ? loadDraft(store(), code, pub.pack_hash) : null;
    edit({ pack: pub, responses: d?.responses?.length ? d.responses : [blank()] });
    exported();
  };

  function resume(hash) {
    const d = loadDraft(store(), code, hash);
    if (!d) return setError("本机没有这份草稿");
    setIdx(0);
    setErrs([]);
    setOpen({ pack: d.pack, responses: d.responses.length ? d.responses : [blank()] });
  }

  function discard(hash) {
    clearDraft(store(), code, hash);
    if (open?.pack.pack_hash === hash) setOpen(null);
    setDrafts(listDrafts(store(), code));
  }

  const submit = () => {
    const found = checkResponses(open.pack, open.responses);
    setErrs(found);
    if (found.length) return;
    return run(async () => {
      const r = await api.surveyResults(code, open.pack.code, resultsBody(open.pack, open.responses));
      if (persist) clearDraft(store(), code, open.pack.pack_hash);
      setOpen(null);
      setOk(`已回传：待确认事实 ${r.facts} 条，开放题 ${r.open} 条，不清楚 ${r.unclear} 处，跨角色矛盾 ${r.conflicts} 处；`
        + `自动确认 ${r.auto_confirmed} 题，补资料请求 ${r.requests ?? 0} 题，转人工确认卡 ${r.to_manual ?? 0} 题`);
      load();
    });
  };

  const cur = open?.responses[idx];
  const groups = open && cur ? phases(open.pack, agenda, cur.respondent_role) : null;
  const items = cur ? itemsByQid(agenda, cur.respondent_role) : {};
  const shown = groups ? groups[phase] : [];
  const setAnswer = (qid, patch) => {
    const responses = open.responses.map((r, i) => (i === idx ? { ...r, answers: { ...r.answers, [qid]: { value: "", text: "", ...r.answers[qid], ...patch } } } : r));
    edit({ ...open, responses });
  };
  const setRole = (v) => edit({ ...open, responses: open.responses.map((r, i) => (i === idx ? { ...r, respondent_role: v } : r)) });
  const addResponse = () => {
    edit({ ...open, responses: [...open.responses, blank()] });
    setIdx(open.responses.length);
  };
  const dropResponse = () => {
    const responses = open.responses.filter((_, i) => i !== idx);
    edit({ ...open, responses: responses.length ? responses : [blank()] });
    setIdx(Math.max(0, idx - 1));
  };

  return (
    <section className="pnl pad" aria-label="调研助手">
      <div className="sb">
        <h2 className="h2">调研助手</h2>
        <span className={`u-chip ${persist ? "c-g" : "c-v"}`}>{persist ? "草稿存本机浏览器 · 断网可填" : "严格保护 · 草稿不落盘"}</span>
      </div>
      <div className="sub">
        {persist
          ? "调研包发布后在现场按受访角色逐份填答，草稿自动存在本机浏览器，联网后回传；回传成功即清本机草稿。封闭题回传后成为待确认事实，“不清楚”只计数。"
          : "严格保护本机留存方式待负责人决定，现阶段草稿只在本页内存，刷新或关闭即丢失，请当场填完回传；回传须有有效的客户书面同意，开放题按摘要卡规则检查。"}
      </div>
      {(bad.packs || bad.agenda) && <LoadFail what={bad.packs ? "已回传的调研包" : "现场议程"} onRetry={load} />}
      {error && <div className="err sub">{error}</div>}
      {ok && <div className="sub ok-msg">{ok}</div>}

      <div className="row wrap">
        {pub && !pub.error && (
          <>
            <button className="u-btn sm" disabled={busy || !!open} onClick={start}>开始现场填答</button>
            <span className="sub mono">调研包 {pub.code} · {pub.questions.length} 题
              {(packs || []).filter((k) => k.code === pub.code).map((k) => ` · 已回传 ${k.returned} 次`)}</span>
            {/* 六期 A107（#1204）：交给客户的问卷 Excel（封面、进度页、分领域、下拉、隐藏编号），导回按隐藏编号对上 */}
            {tier !== "strict" && <button type="button" className="u-btn sm" onClick={() => api.clientQuestionnaireXlsx(code, pub.code).catch((e) => setError(e.message || "下载失败"))}>下载给客户的问卷（Excel）</button>}
            {tier !== "strict" && <button type="button" className="u-btn sm" onClick={() => setPreview(true)}>预览 Excel（封面 + 填写页）</button>}
          </>
        )}
        {pub?.error && <span className="sub">{pub.error}</span>}
      </div>
      {preview && pub && !pub.error && <XlsxPreview code={code} pack={pub} onClose={() => setPreview(false)}
        onDownload={() => { setPreview(false); api.clientQuestionnaireXlsx(code, pub.code).catch((e) => setError(e.message || "下载失败")); }} />}
      {drafts.length > 0 && (
        <div className="row wrap">
          <span className="cap">本机草稿</span>
          {drafts.map((d) => (
            <span key={d.pack_hash} className="row">
              <button className="u-btn sm" onClick={() => resume(d.pack_hash)}>继续填 {d.code}（{d.responses} 份）</button>
              <button className="u-btn sm" onClick={() => discard(d.pack_hash)}>丢弃</button>
            </span>
          ))}
        </div>
      )}

      {open && cur && (
        <div className="pnl pad g8">
          <div className="sb">
            <span className="h2">调研包 {open.pack.code}</span>
            <span className="sub">第 {idx + 1} / {open.responses.length} 份 · 已答 {progress(open.pack, cur).done} / {open.pack.questions.length}</span>
          </div>
          <div className="row wrap">
            {open.responses.map((r, i) => (
              <button key={i} className={`u-btn sm${i === idx ? " on" : ""}`} onClick={() => setIdx(i)}>{r.respondent_role.trim() || `答卷 ${i + 1}`}</button>
            ))}
            <button className="u-btn sm" onClick={addResponse}>加一份答卷</button>
            <button className="u-btn sm" onClick={dropResponse}>删除本份</button>
          </div>
          <label className="sub">受访角色（写角色不写姓名，例如“SOC 主管”）
            <input className="inp" maxLength={32} value={cur.respondent_role} onChange={(e) => setRole(e.target.value)} />
          </label>
          {!persist && (
            <div className="row wrap" aria-label="定时导出摘要卡提醒">
              {remind.due
                ? <span className="u-chip c-r">已填 {remind.elapsedMin} 分钟未导出：请用现场工具导出去标识摘要卡，经客户书面确认后带回</span>
                : <span className="sub">距下次导出摘要卡提醒约 {remind.remainMin} 分钟</span>}
              <label className="sub">每
                <select className="inp" value={interval} onChange={(e) => setIntervalMin(clampInterval(e.target.value))}>
                  {REMIND_CHOICES.map((m) => <option key={m} value={m}>{m}</option>)}
                </select>
                分钟提醒
              </label>
              <button className="u-btn sm" onClick={exported}>已导出，重新计时</button>
            </div>
          )}
          <div className="row wrap" aria-label="现场三段">
            {PHASES.map(([key, name], i) => (
              <button key={key} className={`u-btn sm${phase === key ? " on" : ""}`} onClick={() => setPhase(key)}>
                {i < 3 ? `${i + 1}. ` : ""}{name}（{groups[key].length}）
              </button>
            ))}
          </div>
          {!cur.respondent_role.trim() && <div className="sub">先填受访角色，平台按角色给出该角色的快速确认、议程和补问。</div>}
          {shown.length === 0 && <div className="sub">这一段没有题。</div>}
          {shown.map((q) => {
            const a = cur.answers[q.qid] || {};
            const item = items[q.qid];
            const prior = (item?.answers || []).find((x) => x.value);
            const clash = q.kind === "closed" ? clashes(item, a.value) : [];
            return (
              <div key={q.qid} className="gstack g4">
                <div className="sub">
                  <span className="mono">{q.qid}</span> {q.text}
                  {item?.reason && <span className="u-chip">{REASONS[item.reason] || item.reason}</span>}
                </div>
                {phase === "quick_confirm" && prior && (
                  <div className="row wrap">
                    <span className="sub">已有答案：{prior.label}（{prior.role} · {sourceLabel(prior.source)}）</span>
                    <button className="u-btn sm" onClick={() => setAnswer(q.qid, { value: prior.value })}>对方确认</button>
                  </div>
                )}
                {clash.length > 0 && <span className="u-chip c-r">与 {clash.join("、")} 的答案不一致，请现场定案</span>}
                {q.kind === "closed" ? (
                  <div className="row wrap">
                    {q.options.map((o) => (
                      <label key={o.key} className="sub">
                        <input type="radio" name={`${idx}-${q.qid}`} checked={a.value === o.key} onChange={() => setAnswer(q.qid, { value: o.key })} /> {o.label}
                      </label>
                    ))}
                    {a.value && <button className="u-btn sm" onClick={() => setAnswer(q.qid, { value: "" })}>清除</button>}
                  </div>
                ) : (
                  <textarea aria-label="回答" className="inp" rows={3} maxLength={4000} value={a.text || ""} onChange={(e) => setAnswer(q.qid, { text: e.target.value })}
                    placeholder="不写口令、IP、拓扑、个人信息和业务数据样本" />
                )}
              </div>
            );
          })}
          {errs.length > 0 && <ul className="err sub">{errs.map((e) => <li key={e}>{e}</li>)}</ul>}
          <div className="row">
            <button className="u-btn pri" disabled={busy} onClick={submit}>回传 {open.responses.length} 份答卷</button>
            <button className="u-btn" disabled={busy} onClick={() => setOpen(null)}>收起{persist ? "（草稿保留在本机）" : "（严格保护草稿将丢失）"}</button>
          </div>
        </div>
      )}

      {persist && packs && <SelfEval code={code} packs={packs} />}
    </section>
  );
}

// issue 2427：只读预览交给客户的问卷 Excel（封面 + 各领域填写页前 5 题），先看后发；版式与后端导出一致，不新增接口
function XlsxPreview({ code, pack, onClose, onDownload }) {
  const p = xlsxPreview(code, pack);
  return (
    <dialog open className="xlsx-dlg pnl pad" aria-label="预览 Excel" onCancel={(e) => { e.preventDefault(); onClose(); }}>
      <h2 className="h2">预览 Excel · 调研包 {pack.code}（共 {p.total} 题）</h2>
      <div className="pnl pad gstack g4">
        <h3 className="cap">封面与填写说明</h3>
        <b>{p.title}</b>
        <span className="sub">{p.pack}</span>
        {p.notes.map((t) => <span key={t} className="sub">{t}</span>)}
        <span className="err sub">{p.redLine}</span>
      </div>
      {p.sheets.map((s) => (
        <div key={s.name} className="pnl pad gstack g4">
          <h3 className="cap">填写页 · {s.name}（{s.total} 题）</h3>
          <div className="tbl-wrap">
            <table className="u-tbl">
              <thead><tr><th>序号</th><th>题目</th><th>选项 / 说明</th><th>是否必填</th><th>回答（下拉）</th></tr></thead>
              <tbody>
                {s.rows.map((r) => (
                  <tr key={r.no}><td>{r.no}</td><td>{r.text}</td><td>{r.hint}</td><td>{r.required}</td><td>{r.choices}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          {s.total > s.rows.length && <span className="sub">其余 {s.total - s.rows.length} 题见下载的文件</span>}
        </div>
      ))}
      <span className="sub">冻结表头 · 隐藏编号在“_编号”页，导回时逐题对上 · 不用宏</span>
      <div className="row je">
        <button type="button" className="u-btn" onClick={onClose}>关闭</button>
        <button type="button" className="u-btn pri" onClick={onDownload}>下载 Excel</button>
      </div>
    </dialog>
  );
}
