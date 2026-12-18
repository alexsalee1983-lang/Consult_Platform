import { useCallback, useEffect, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { PageHeader } from "../components/kit.jsx";
import { applyPreview, buildAnswer, CHOICE_LABELS, previewTexts, problems } from "../bench/answers.js";
import { ComparePanel, GroupView, ProfilePanel, ReviseBox } from "../bench/ExpertUx.jsx";
import KbFlags from "../components/KbFlags.jsx";
import { useDoneBack } from "../components/FromBack.jsx";

// 专家工作台（四期 B23①②）：审核问答化 + 按类型填空卡 + 大白话 + 冲突处理卡 + 去标识预览。只给知识专家；回答换成审核决定，规则以后端为准。
// 六期 A156（走查 EX5）：只经“我的任务”进入——?v= 是这一张卡的认可页，办完回我的任务；?view=groups 是我的任务里的“按组成批认可”批量操作；
// ?view=profile 是“我的专长”；不带参数直接打开时回我的任务（不再另起一套逐条看 / 明天再看的待办列表）。
function Question({ q, a, onChange }) {
  const choice = a?.choice || "";
  const needValue = q.kind === "field" && (choice === "no" || (q.empty && choice === "yes"));
  const labels = q.kind === "conflict" ? q.options : CHOICE_LABELS;
  return (
    <li>
      <div className="sb g8">
        <span>
          {q.text}
          {q.uncertain && !q.empty && <> <span className="u-chip c-a" title="Agent 拿不准">请核对</span></>}
        </span>
        <span className="row g4">
          {Object.entries(labels).map(([k, label]) => (
            <button key={k} className={`u-btn sm${choice === k ? " on" : ""}`} aria-pressed={choice === k}
              onClick={() => onChange({ ...a, choice: k })}>{label}</button>
          ))}
        </span>
      </div>
      {(needValue || (q.kind === "keep" && choice === "no")) && (
        <input aria-label="补充说明" className="inp w-full mt4" maxLength={500}
          placeholder={q.kind === "keep" ? "为什么不收（选填，勿写客户原文）" : "写上对的（可直接贴）"}
          value={a?.value || ""} onChange={(e) => onChange({ ...a, value: e.target.value })} />
      )}
    </li>
  );
}

function FillCard({ template, fill, setFill }) {
  return (
    <div className="col g6 mt6">
      <span className="sub">按“{template.name}”填空改正文：不用写成文章，零散文字直接贴</span>
      {template.slots.map((s) => (
        <label key={s.key} className="col g2">
          <span>{s.label}{s.required ? "" : <span className="sub">（选填）</span>}</span>
          <textarea className="inp" rows={2} maxLength={2000} placeholder={s.hint}
            value={fill[s.key] || ""} onChange={(e) => setFill({ ...fill, [s.key]: e.target.value })} />
        </label>
      ))}
    </div>
  );
}

// 六期 issue 1586（总成 6.0 第 5 条）：冲突处理卡左右并排——左已有条目，右本条，对照着判重复或矛盾
export function ConflictCard({ conflict, card }) {
  return (
    <div className="pnl pad mt6" aria-label="冲突处理卡">
      <div className="sub">Agent 的理由：{conflict.reason || "没写"}</div>
      <div className="grid2 mt4">
        <div aria-label="已有条目">
          <div className="cap">已有条目</div>
          {conflict.items.length ? (
            <ul className="lst">
              {conflict.items.map((x) => (
                <li key={x.doc_id}>
                  <span className="mono">{x.doc_id} v{x.version}</span> {x.title}
                  <div className="sub">{x.summary}</div>
                </li>
              ))}
            </ul>
          ) : <div className="sub">没找到对应的已有条目，按理由判断即可。</div>}
        </div>
        <div aria-label="本条">
          <div className="cap">本条</div>
          <div><span className="mono">{card.doc_id} v{card.version}</span> {card.title}</div>
          <div className="sub">{card.summary || (card.body || "").slice(0, 200)}</div>
        </div>
      </div>
    </div>
  );
}

function DeidPreview({ preview, ack, setAck, onApply }) {
  if (preview.blocked) {
    return <div className="err" role="alert">含不能入库的内容（{preview.guard_labels.join("、")}），请删掉后重写。</div>;
  }
  if (!preview.total) return <div className="sub">没发现能认出客户的词，可以直接交。</div>;
  return (
    <div className="pnl pad mt6" aria-label="去标识预览">
      <div className="sub">你写的文字里这些可能认出客户，交之前会换成占位符：</div>
      <ul className="lst">
        {preview.hits.map((h) => <li key={h.placeholder}>{h.category} → <span className="mono">{h.placeholder}</span> ×{h.count}</li>)}
      </ul>
      <div className="row g6">
        <button className="u-btn pri sm" onClick={onApply}>换成占位符</button>
        <label className="row g4">
          <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
          <span className="sub">这些不是客户信息，照原样交</span>
        </label>
      </div>
    </div>
  );
}

function BenchCard({ card, plain, onDone }) {
  const [state, setState] = useState({});
  const [fill, setFill] = useState({});
  const [showFill, setShowFill] = useState(false);
  const [showBody, setShowBody] = useState(false);
  const [showCompare, setShowCompare] = useState(false);
  const [showRevise, setShowRevise] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [started] = useState(() => Date.now());
  const [preview, setPreview] = useState(null);
  const [ack, setAck] = useState(false);
  const todo = problems(card, state, fill);
  const texts = previewTexts(state, fill);
  const runPreview = async () => {
    setErr("");
    try {
      setPreview(await api.benchDeidPreview(texts));
      setAck(false);
    } catch (e) {
      setErr(e.message);
    }
  };
  const applyIt = () => {
    const r = applyPreview(state, fill, preview.texts);
    setState(r.state);
    setFill(r.fill);
    setPreview(null);
  };
  const submit = async () => {
    setBusy(true);
    setErr("");
    try {
      const r = await api.benchAnswer(card.version_id, { ...buildAnswer(card, state, fill, "", ack), elapsed_ms: Date.now() - started });
      onDone(card.version_id, plain[r.outcome] || r.outcome);
    } catch (e) {
      setErr(e.message);
      if (e.status === 409) runPreview();
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="pnl pad" aria-label={card.title}>
      <div className="sb">
        <h2 className="h2">{card.title} <span className="sub mono">{card.doc_id} v{card.version}</span></h2>
        <span className="row g6">
          <span className="u-chip c-n">{card.kind_plain}</span>
          <span className="u-chip c-n">{card.status_plain}</span>
        </span>
      </div>
      <div className="sub">{plain.source_detail}：{card.source_detail || "没写"} · {card.confidence_plain}</div>
      {card.basis && <div className="sub">Agent 的看法：{card.basis}</div>}
      <KbFlags docId={card.doc_id} versionId={card.version_id} singleSource={card.single_source} canCorroborate />
      <div className="row g6 mt6">
        <button className="u-btn sm" onClick={() => setShowBody((v) => !v)}>{showBody ? "收起正文" : "看正文"}</button>
        <button className="u-btn sm" onClick={() => setShowCompare((v) => !v)}>{showCompare ? "收起对照" : "对照原文与 Agent 意见"}</button>
        <button className="u-btn sm" onClick={() => setShowRevise((v) => !v)}>{showRevise ? "不改了" : "直接改正文并认可"}</button>
      </div>
      {showCompare && <ComparePanel versionId={card.version_id} />}
      {showRevise && <ReviseBox card={card} onDone={onDone} />}
      {showBody && <pre className="pnl pad pre mt6">{card.body}</pre>}
      {card.conflict && <ConflictCard conflict={card.conflict} card={card} />}
      <ul className="lst mt6">
        {card.questions.map((q) => (
          <Question key={q.id} q={q} a={state[q.id]} onChange={(a) => setState({ ...state, [q.id]: a })} />
        ))}
      </ul>
      <button className="u-btn sm" onClick={() => setShowFill((v) => !v)}>{showFill ? "不用填空卡" : "用填空卡改正文"}</button>
      {showFill && <FillCard template={card.template} fill={fill} setFill={setFill} />}
      {todo.length > 0 && <ul className="sub mt6">{todo.map((t) => <li key={t}>{t}</li>)}</ul>}
      {preview && <DeidPreview preview={preview} ack={ack} setAck={setAck} onApply={applyIt} />}
      <div className="row g6 mt6">
        <button className="u-btn sm" disabled={!Object.keys(texts).length} onClick={runPreview}>去标识预览</button>
        <button className="u-btn pri sm" disabled={busy || todo.length > 0} onClick={submit}>提交</button>
      </div>
      {err && <div className="err" role="alert">{err}</div>}
    </section>
  );
}

export default function ExpertBench() {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [params] = useSearchParams();
  const done = useDoneBack();   // 六期 A186：办完 replace 回来源，后退不回已办页
  const focus = Number(params.get("v")) || 0;
  const view = params.get("view");
  const load = useCallback(() => {
    setError(null);
    if (focus > 0) api.benchCards().then(setD).catch(setError);
  }, [focus]);
  useEffect(load, [load]);
  const cap = <><Link to="/my-tasks">我的任务</Link> / 审批认可</>;
  const toTasks = <Link className="u-btn sm" to="/my-tasks">回我的任务</Link>;
  if (view === "groups" || view === "profile") {
    return (
      <div className="col g12">
        <PageHeader cap={cap} title={view === "groups" ? "按组成批认可" : "我的专长"} />
        <div className="row">{toTasks}</div>
        {view === "groups" ? <GroupView onChanged={() => {}} /> : <ProfilePanel />}
      </div>
    );
  }
  if (!focus) return <Navigate to="/my-tasks" replace />;
  if (error) {
    return <><PageHeader cap={cap} title="认可 / 改稿" /><Loading error={error} />
      <div className="row g6"><button type="button" className="u-btn sm" onClick={load}>重试</button>{toTasks}</div></>;
  }
  if (!d) return <Loading />;
  // 六期 A97（总成 2.3）：从任务卡进来就是这一张卡的认可页，办完回我的任务（重算收卡）
  const picked = d.cards.filter((c) => c.version_id === focus);
  return (
    <div className="col g12">
      <PageHeader cap={cap} title="认可 / 改稿" />
      {picked.length
        ? picked.map((c) => <BenchCard key={c.version_id} card={c} plain={d.plain}
          onDone={() => done({ notice: "已收 1 张" })} />)
        : <section className="pnl pad sub">这条已处理或已不在你的待审里。{toTasks}</section>}
    </div>
  );
}
