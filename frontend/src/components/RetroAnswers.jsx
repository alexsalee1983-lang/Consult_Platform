// issue 1339（54-v4 底稿 f-retro）：复盘 ② 三问（项目经理填，团队各补一条）与 ⑤ 后续机会（项目经理确认后转商务）。
// 后端 app/api/retro.py（迁移 0096）：三问 diff 为空时用 prefill_diff 预填；成员补一条进“我的任务”；
// 后续机会只记机会名和规模，不带客户原文。复盘提交或跳过后三问只读。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Loading } from "./common.jsx";

const HINT = { diff: "（已预填，可改）", keep: "", next: "（会变成候选）" };

// 预填：三问 diff 为空且后端给了预填时填入，其余照原文
export function initialAnswers(a) {
  const out = {};
  for (const q of a.questions) out[q.key] = q.key === "diff" && !q.text ? (a.prefill_diff || "") : q.text;
  return out;
}

function useLoad(fn, code, onLoaded) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const load = () => fn(code).then((x) => { setData(x); setErr(""); onLoaded?.(x); }).catch((e) => setErr(e.message || "加载失败"));
  useEffect(() => { load(); }, [code]);   // eslint-disable-line react-hooks/exhaustive-deps
  return [data, err, load];
}

function TeamLine({ a }) {
  if (!a.team.length) return null;
  return (
    <div className="sub mt8" aria-label="团队补充">
      团队补充：{a.team.map((t, i) => (
        <span key={t.username}>{i > 0 && " · "}{t.username}{" "}
          {t.done ? <span className="u-chip c-g">已补</span>
            : <span className="u-chip c-a">待填{a.started && !a.closed ? " · 已进其“我的任务”" : ""}</span>}
        </span>
      ))}
    </div>
  );
}

function Mine({ code, a, onDone }) {
  const [text, setText] = useState(a.mine);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function save(v) {
    setBusy(true);
    setError("");
    try {
      await api.saveRetroTeam(code, v);
      if (!v) setText("");
      await onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="col g6 mt8">
      <label className="sub">我补一条（不写客户名称，最多 {a.limit} 字）
        <textarea className="inp" rows={3} aria-label="我补一条" maxLength={a.limit} value={text}
          onChange={(e) => setText(e.target.value)} />
      </label>
      {error && <div className="err" role="alert">{error}</div>}
      <div className="row">
        <button className="u-btn pri" disabled={busy || !text.trim() || text.trim() === a.mine} onClick={() => save(text.trim())}>
          {a.mine ? "保存修改" : "提交我的一条"}</button>
        {a.mine && <button className="u-btn" disabled={busy} onClick={() => save("")}>撤回</button>}
      </div>
    </div>
  );
}

export function RetroAnswers({ code, onLoaded }) {
  const [a, err, load] = useLoad(api.retroAnswers, code, onLoaded);
  const [vals, setVals] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  useEffect(() => { if (a) setVals(initialAnswers(a)); }, [a]);

  async function save() {
    setBusy(true);
    setError("");
    setSaved(false);
    try {
      await api.saveRetroAnswers(code, Object.fromEntries(Object.entries(vals).map(([k, v]) => [k, v.trim()])));
      await load();
      setSaved(true);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="pnl pad mw0" aria-label="复盘三问">
      <b>② 三问（项目经理填，团队各补一条）</b>
      {!a || !vals ? (err ? <div className="err" role="alert">三问没取到：{err}</div> : <Loading inline what="三问" />) : (
        <>
          {a.questions.map((q) => (
            <label key={q.key} className="sub col g4 mt8">{q.name}{HINT[q.key] || ""}
              {a.can_edit
                ? <textarea className="inp" rows={3} aria-label={q.name} maxLength={a.limit} value={vals[q.key]}
                  onChange={(e) => setVals({ ...vals, [q.key]: e.target.value })} />
                : <span aria-label={q.name}>{q.text || "（未填）"}</span>}
            </label>
          ))}
          {a.can_edit && (
            <div className="row mt8">
              <button className="u-btn pri" disabled={busy} onClick={save}>保存三问</button>
              {saved && <span className="sub tx-ok">已保存；未补的成员已收到“我的任务”</span>}
            </div>
          )}
          {error && <div className="err" role="alert">{error}</div>}
          <TeamLine a={a} />
          {a.can_supplement && <Mine key={a.mine} code={code} a={a} onDone={load} />}
          {a.closed && <div className="sub">复盘已提交或跳过，三问只读。</div>}
        </>
      )}
    </section>
  );
}

export function Opportunities({ code }) {
  const [o, err, load] = useLoad(api.opportunities, code);
  const [name, setName] = useState("");
  const [scale, setScale] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run(fn) {
    setBusy(true);
    setError("");
    try {
      await fn();
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  const add = () => run(async () => {
    await api.addOpportunity(code, name.trim(), scale.trim());
    setName("");
    setScale("");
  });

  return (
    <section className="mt8" aria-label="后续机会">
      <b>⑤ 后续机会（项目经理确认后转商务）</b>
      {!o ? (err ? <div className="err" role="alert">后续机会没取到：{err}</div> : <Loading inline what="后续机会" />) : (
        <>
          {o.items.length > 0 ? (
            <ul className="lst mt8" aria-label="后续机会列表">
              {o.items.map((x) => (
                <li key={x.id} className="sb">
                  <span>{x.name}{x.scale ? `（${x.scale}）` : ""}</span>
                  <span className="row">
                    <span className={`u-chip ${x.status === "handed" ? "c-g" : "c-a"}`}>{x.status_name}</span>
                    {o.can_edit && x.status !== "handed" && (
                      <>
                        <button className="u-btn sm" disabled={busy} onClick={() => run(() => api.handOverOpportunity(code, x.id))}>确认转商务</button>
                        <button className="u-btn sm" disabled={busy} onClick={() => run(() => api.removeOpportunity(code, x.id))}>删除</button>
                      </>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          ) : <div className="sub mt8">还没有登记后续机会。</div>}
          {o.can_edit && (
            <div className="row mt8">
              <input className="inp" aria-label="机会名" placeholder="机会名，如 整改实施" maxLength={100} value={name}
                onChange={(e) => setName(e.target.value)} />
              <input className="inp" aria-label="规模" placeholder="规模，如 约 60 人日" maxLength={50} value={scale}
                onChange={(e) => setScale(e.target.value)} />
              <button className="u-btn sm" disabled={busy || !name.trim()} onClick={add}>登记机会</button>
            </div>
          )}
          {error && <div className="err" role="alert">{error}</div>}
          <div className="sub">{o.note || "只记机会名和规模，不带客户原文"}</div>
        </>
      )}
    </section>
  );
}
