import { useEffect, useRef, useState } from "react";
import { api, EVIDENCE_STATUS } from "../api.js";
import { useAuth } from "../auth.jsx";
import BatchUpload from "./BatchUpload.jsx";
import { Loading } from "./common.jsx";
import { EmptyState } from "./kit.jsx";
import { bjDay } from "../localDate.js";

const DOC_ACCEPT = ".docx,.pdf,.xlsx,.pptx,.txt,.md,.csv";
const DOC_MAX_BYTES = 20 * 1024 * 1024;   // 与后端 parse.MAX_BYTES 一致
const TITLE = { document: "客户资料", note: "访谈纪要与现场观察" };
const TABS = [["all", "全部"], ["document", "资料"], ["interview", "访谈"], ["observation", "观察"]];

// 证据详情：纪要 / 观察显示正文，资料显示解析后的前若干节
function Detail({ code, ev, onChange }) {
  const { user } = useAuth();
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [isManager, setIsManager] = useState(false);
  const [marking, setMarking] = useState(false);
  const [ref, setRef] = useState("");
  const [busy, setBusy] = useState(false);
  const [markErr, setMarkErr] = useState("");
  const [editing, setEditing] = useState(null);   // null / "rename" / "delete"
  const [title, setTitle] = useState("");
  const [misfiled, setMisfiled] = useState(false);
  useEffect(() => { api.evidence(code, ev.code).then(setD).catch(setError); }, [code, ev.code, ev.status]);
  useEffect(() => {
    api.members(code).then((ms) => setIsManager(ms.some((m) => m.username === user?.username && m.project_role === "manager")))
      .catch(() => setIsManager(false));
  }, [code, user]);
  const mark = () => {
    setBusy(true);
    setMarkErr("");
    api.markLocalOnly(code, ev.code, ref.trim()).then((x) => { setD(null); setMarking(false); onChange(x); })
      .catch((e) => setMarkErr(e.message)).finally(() => setBusy(false));
  };
  const change = (call) => {
    setBusy(true);
    setMarkErr("");
    call().then((x) => { setD(null); setEditing(null); onChange(x); })
      .catch((e) => setMarkErr(e.message)).finally(() => setBusy(false));
  };
  if (error) return <div className="err sub">{error.message}</div>;
  if (!d) return <Loading inline />;
  const deleted = d.status === "deleted";
  const canChange = !deleted && !d.local_only && (isManager || d.created_by === user?.username);
  const meta = deleted ? `已删除（${d.deleted_by} · ${bjDay(d.deleted_at)}）：编号保留不复用，平台已清空内容和文件；Agent 读不到，交付件不能引用。` : [d.kind_name, d.interviewee_role && `受访者：${d.interviewee_role}`, d.occurred_on, d.filename,
    `${d.chars} 字`, `录入：${d.created_by}`].filter(Boolean).join(" · ");
  return (
    <div className="ev-detail">
      <div className="sub">{meta}</div>
      {d.error && <div className="err sub">解析失败：{d.error}</div>}
      {d.content && <div className="ev-text">{d.content}</div>}
      {d.preview.map((s, i) => (
        <div key={i}>{s.heading && <b>{s.heading}</b>}<div className="ev-text">{s.text}</div></div>
      ))}
      {d.kind === "document" && d.status === "received" && <div className="sub">资料正在后台解析，稍后刷新。</div>}
      {d.local_only && (
        <div className="sub strict-tx">
          仅现场使用（客户通知 {d.local_only_ref} · {d.local_only_by} · {bjDay(d.local_only_at)}）：平台已删除原件和解析结果，
          只能在客户现场查阅；Agent 读不到，交付件不能引用。
        </div>
      )}
      {!marking && !editing && (canChange || (d.kind === "document" && !d.local_only && !deleted && isManager)) && (
        <div className="row">
          {canChange && <button className="u-btn sm" onClick={() => { setTitle(d.title); setEditing("rename"); }}>改名</button>}
          {canChange && <button className="u-btn sm" onClick={() => setEditing("delete")}>删除</button>}
          {d.kind === "document" && !d.local_only && !deleted && isManager &&
            <button className="u-btn sm" onClick={() => setMarking(true)}>标为仅现场使用</button>}
        </div>
      )}
      {editing === "rename" && (
        <div className="row">
          <input className="inp" aria-label="新标题" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
          <button className="u-btn pri" disabled={busy || !title.trim()} onClick={() => change(() => api.renameEvidence(code, ev.code, title.trim()))}>保存</button>
          <button className="u-btn" disabled={busy} onClick={() => setEditing(null)}>取消</button>
        </div>
      )}
      {editing === "delete" && (
        <div className="col g6">
          <div className="sub">删除用于传错、录错。删除后编号 {ev.code} 保留不再使用，标题、正文和文件立即清空，不可撤销；
            同一文件可以重新上传（分配新编号）。交付件里已有的引用要删去后重新评审；已签署的交付件引用的不能删除。</div>
          <label className="sub row">
            <input type="checkbox" checked={misfiled} disabled={busy} onChange={(e) => setMisfiled(e.target.checked)} />
            客户误交（含口令、漏洞细节、拓扑、业务数据等不该收的资料）：删除后进“客户要求”台账，24 小时内告知客户
          </label>
          <div className="row">
            <button className="u-btn pri" disabled={busy} onClick={() => change(() => api.deleteEvidence(code, ev.code, misfiled))}>确认删除</button>
            <button className="u-btn" disabled={busy} onClick={() => setEditing(null)}>取消</button>
          </div>
        </div>
      )}
      {editing && markErr && <div className="err sub" role="alert">{markErr}</div>}
      {marking && (
        <div className="col g6">
          <div className="sub">客户书面要求这份资料只在现场查阅时使用。标注后平台立即删除原件和解析结果，不可撤销；
            同一文件不能再上传，交付件里已有的引用要删去后重新评审。</div>
          <label className="sub">客户书面通知的文号（不写客户名称）
            <input className="inp" maxLength={64} value={ref} onChange={(e) => setRef(e.target.value)} />
          </label>
          {markErr && <div className="err sub" role="alert">{markErr}</div>}
          <div className="row">
            <button className="u-btn pri" disabled={busy || !ref.trim()} onClick={mark}>确认标注并删除文件</button>
            <button className="u-btn" disabled={busy} onClick={() => setMarking(false)}>取消</button>
          </div>
        </div>
      )}
    </div>
  );
}

function NoteForm({ code, onSaved, onCancel }) {
  const [f, setF] = useState({ kind: "interview", title: "", interviewee_role: "", occurred_on: "", content: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const fileRef = useRef(null);
  const [note, setNote] = useState("");
  // 从文件导入：平台提取正文填进录入框（文件不保存），核对、补受访者角色后再保存
  const importFile = (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBusy(true);
    setError(null);
    setNote("");
    api.extractNote(code, file).then((r) => {
      setF((cur) => ({ ...cur, content: r.content }));   // 标题不取文件名（文件名可能含客户名称）
      setNote(`已从文件导入 ${r.chars} 字，请核对正文、填写标题；文件本身不保存。`);
    }).catch(setError).finally(() => setBusy(false));
  };
  const ok = f.title.trim() && f.content.trim() && (f.kind !== "interview" || f.interviewee_role.trim());
  const save = () => {
    setBusy(true);
    setError(null);
    api.addNote(code, { ...f, occurred_on: f.occurred_on || null,
      interviewee_role: f.kind === "interview" ? f.interviewee_role : "" })
      .then(onSaved).catch(setError).finally(() => setBusy(false));
  };
  return (
    <div className="ev-form">
      <div className="row">
        <select className="inp" value={f.kind} onChange={set("kind")} aria-label="类别">
          <option value="interview">访谈纪要</option><option value="observation">现场观察</option>
        </select>
        <input aria-label="标题" className="inp f1" placeholder="标题" value={f.title} onChange={set("title")} maxLength={200} />
        <input className="inp" type="date" value={f.occurred_on} onChange={set("occurred_on")} aria-label="日期" />
      </div>
      {f.kind === "interview" && (
        <input aria-label="受访者角色" className="inp" placeholder="受访者角色（只写角色，如“SOC 负责人”，不写姓名）" value={f.interviewee_role}
          onChange={set("interviewee_role")} maxLength={100} />
      )}
      <textarea aria-label="正文" className="inp" rows={6} placeholder="正文。不要写口令、密钥、可利用的漏洞细节、完整 IP 规划和个人信息样本。"
        value={f.content} onChange={set("content")} />
      {note && <div className="sub">{note}</div>}
      {error && <div className="err sub">{error.message}</div>}
      <div className="row" style={{ justifyContent: "flex-end" }}>
        <button className="u-btn sm" disabled={busy} onClick={() => fileRef.current?.click()} style={{ marginRight: "auto" }}>从文件导入</button>
        <input ref={fileRef} type="file" hidden onChange={importFile} accept=".docx,.txt,.md" />
        <button className="u-btn sm" onClick={onCancel}>取消</button>
        <button className="u-btn pri" disabled={!ok || busy} onClick={save}>{busy ? "保存中…" : "保存"}</button>
      </div>
    </div>
  );
}

// 项目证据：列表、详情、上传客户资料、录入访谈纪要和现场观察
// only：输入页分层时只放一类（A71）："document" 客户资料（场前）/ "note" 纪要与观察（现场）；不传为全部
export default function Evidence({ code, strict, items, onChange, only }) {
  const [tab, setTab] = useState("all");
  const [open, setOpen] = useState(null);
  const [mode, setMode] = useState(null);       // null / note
  const [msg, setMsg] = useState(null);

  const shown = (items || []).filter((e) => tab === "all" || e.kind === tab);
  return (
    <section className="pnl pad" aria-label={only ? TITLE[only] : "项目证据"}>
      <div className="sb">
        <h2 className="h2">{only ? TITLE[only] : "项目证据"}</h2>
        {!strict && only !== "document" && (
          <div className="row">
            <button className="u-btn sm" onClick={() => setMode(mode === "note" ? null : "note")}>录入纪要 / 观察</button>
          </div>
        )}
      </div>
      {!strict && only !== "note" && (
        <BatchUpload compact label="上传客户资料（可多选）" accept={DOC_ACCEPT} maxBytes={DOC_MAX_BYTES}
          send={(file, onProgress) => api.uploadDocument(code, file, "", onProgress)}
          onDone={() => onChange()} doneText={(ev) => `编号 ${ev.code}，正在后台解析`} />
      )}
      {strict && <div className="sub">严格档：资料不出客户现场，平台不收客户资料和纪要，只收去标识摘要卡。</div>}
      {msg && <div className={msg.err ? "err sub" : "sub"} style={msg.ok ? { color: "var(--ok)" } : undefined}>{msg.err || msg.ok}</div>}
      {mode === "note" && (
        <NoteForm code={code} onCancel={() => setMode(null)}
          onSaved={(ev) => { setMode(null); setMsg({ ok: `已保存，编号 ${ev.code}` }); onChange(); }} />
      )}
      {!only && <div className="u-tabs">
        {TABS.map(([k, n]) => (
          <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>
            {n} {(items || []).filter((e) => k === "all" || e.kind === k).length}
          </button>
        ))}
      </div>}
      <ul className="lst ev-lst">
        {shown.map((e) => {
          const st = EVIDENCE_STATUS[e.status] || EVIDENCE_STATUS.ready;
          return (
            <li key={e.code}>
              <button className="ev-row" onClick={() => setOpen(open === e.code ? null : e.code)} aria-expanded={open === e.code}>
                <span className="mono sub ev-code">{e.code}</span>
                <span className="ev-title">{e.title || e.filename || (e.status === "deleted" ? "（已删除）" : "")}{e.interviewee_role && <span className="sub"> · {e.interviewee_role}</span>}</span>
                <span className="sub mono">{e.occurred_on || bjDay(e.created_at)}</span>
                <span className={`u-chip ${st.cls}`}>{st.label}</span>
              </button>
              {open === e.code && <Detail code={code} ev={e} onChange={onChange} />}
            </li>
          );
        })}
        {items && shown.length === 0 && <li><EmptyState title="还没有证据">在上方上传资料或纪要，平台会自动归到对应控制项。</EmptyState></li>}
        {!items && <li><Loading inline /></li>}
      </ul>
    </section>
  );
}
