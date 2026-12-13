import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { Loading } from "./common.jsx";
import { DraftNotice, useDraft } from "./useDraft.jsx";   // 六期 A184 本地草稿
import { delivName } from "../delivNames.js";   // 六期 #920：界面只写中文名

// 四期 A32：合同要点卡（含授权台账），放在“输入”页最上面；新建项目第二、三步也在这里做。
// 规则见 app/project/intake.py：字段状态四选一；已核对的卡不改（补充协议或合同到达上传出新版本）；
// 附件一、附件三（严格保护附件二）签署前客户资料一律拒收。只放人要做的事（负责人 11-27），后台抽取不展示过程。
const STATE_CLS = { verified: "c-g", unstated: "c-n", clarify: "c-a", extra: "c-c" };
const UPLOAD_KINDS = ["contract", "supplement", "award", "letter", "proposal", "presales", "email"];

// 六期 A100：抽取带入的字段显示“已带入，来源合同第 n 条，可改”
export function srcText(source) {
  if (!source) return "";
  return source === "项目经理填写" ? source : `已带入，来源${source}，可改`;
}

// 六期 #1296：低置信要点不代填状态，留给项目经理标
export function defaultState(v) {
  return v.state || (v.confidence === "low" ? "" : (v.value ? "verified" : "unstated"));
}

// 六期 #1296：要人核对的要点——低置信、与上一版不一致（待澄清）；手填卡全部要看
export function needsReview(card, key) {
  if (!card || card.basis_kind === "manual") return true;
  const v = card.fields?.[key] || {};
  return v.confidence === "low" || v.state === "clarify";
}

const KV_FIRST = 7;

export default function Intake({ code, step, onChange }) {
  const [st, setSt] = useState(null);
  const [vals, setVals] = useState(null);
  const [base, setBase] = useState(undefined);   // 六期 A184：最后一次载入 / 保存的值，与 vals 比较判断未保存
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [file, setFile] = useState(null);
  const [kind, setKind] = useState("contract");
  const [auth, setAuth] = useState({ kind: "annex3", status: "signed", version: "", signed_on: "" });
  const [allKv, setAllKv] = useState(false);   // issue 1362（54-v4 p0-contract）：已核对要点卡默认只列前 7 项

  const load = useCallback(() => api.intake(code).then((x) => {
    setSt(x);
    if (x.card && x.card.status !== "checked") {
      const v0 = Object.fromEntries(Object.entries(x.card.fields).map(([k, v]) => [k, { value: v.value, state: defaultState(v) }]));
      setVals(v0);
      setBase(v0);
    } else { setVals(null); setBase(undefined); }
    return x;
  }).catch((e) => setError(e.message)), [code]);
  useEffect(() => { load(); }, [load]);
  // 六期 A184：要点卡填写本机暂存（严格保护不落盘），保存成功后与载入值一致即清除
  const draft = useDraft(`intake:${code}`, vals, base, Boolean(st?.tier) && st.tier !== "strict");
  // 抽取中每 3 秒取一次结果（一次性后台任务，完成即停）
  useEffect(() => {
    if (st?.card?.status !== "extracting") return undefined;
    const t = setTimeout(load, 3000);
    return () => clearTimeout(t);
  }, [st, load]);

  if (!st) return error ? <section className="pnl pad err" role="alert">{error}</section> : <Loading what="合同要点" />;
  if (!st.intake) return null;                        // 旧流程项目：合同要点仍在 D1 表单里导入
  const card = st.card;
  const run = async (fn) => {
    setBusy(true);
    setError("");
    try { await fn(); await load(); onChange?.(); } catch (e) { setError(typeof e.message === "string" ? e.message : "保存失败"); } finally { setBusy(false); }
  };
  const save = (checked) => run(async () => { await api.saveContractCard(code, vals, checked); draft.clear(); });
  const upload = () => run(async () => { await api.uploadBasis(code, file, kind); setFile(null); });
  const blank = () => { const v0 = Object.fromEntries(st.fields.map((f) => [f.key, { value: "", state: "unstated" }])); setVals(v0); setBase(v0); };
  const isManager = st.is_manager;
  const review = st.fields.filter((f) => needsReview(card, f.key));
  const passed = st.fields.filter((f) => !needsReview(card, f.key));
  const cardTable = (rows, label) => (
    <div className="tbl-wrap">
    <table className="tbl" aria-label={label}>
      <thead><tr><th>要点</th><th>内容</th><th>状态</th><th>出处</th></tr></thead>
      <tbody>
        {rows.map((f) => (
          <tr key={f.key}>
            <td>{f.name}<div className="sub">{f.drives}</div>
              {card?.fields?.[f.key]?.confidence === "low" && <span className="u-chip c-a">低置信</span>}</td>
            <td>{f.key === "experience"
              ? <span className="sub">{card?.fields?.experience?.value || "授权台账未登记"}（以授权台账为准，在下方登记）</span>
              : <textarea className="inp" aria-label={f.name} rows={2} style={{ width: "100%" }} maxLength={2000}
                value={vals[f.key]?.value || ""} onChange={(e) => setVals({ ...vals, [f.key]: { ...vals[f.key], value: e.target.value } })} />}</td>
            <td><select className="inp" aria-label={`${f.name}状态`} value={vals[f.key]?.state || ""}
              onChange={(e) => setVals({ ...vals, [f.key]: { ...vals[f.key], state: e.target.value } })}>
              {!vals[f.key]?.state && <option value="">请标状态</option>}
              {Object.entries(st.states).map(([k, n]) => <option key={k} value={k}>{n}</option>)}
            </select></td>
            <td className="sub">{srcText(card?.fields?.[f.key]?.source)}</td>
          </tr>
        ))}
      </tbody>
    </table>
    </div>
  );
  const es = st.early_start;
  const strict = st.tier === "strict";
  const kinds = UPLOAD_KINDS.filter((k) => es || k === "contract" || k === "supplement");

  return (
    <section className="pnl pad col g10" aria-label="合同要点卡">
      <div className="sb">
        <h2 className="h2">合同要点卡{card && <span className="sub mono"> v{card.version}</span>}
          {card?.provisional && <span className="u-chip c-a" style={{ marginLeft: 8 }}>先行启动 · 待合同确认</span>}
          {card?.status === "checked" && <span className="u-chip c-g" style={{ marginLeft: 8 }}>已核对</span>}
        </h2>
      </div>
      {es && !es.contract_signed && (
        <div className={`u-chip ${es.overdue ? "c-r" : "c-a"}`} role="status">
          先行启动第 {es.days} 天 · 合同未签{es.approved ? "" : " · 待部门负责人确认"}{es.overdue ? ` · 已满 ${es.escalate_days} 天，已提醒部门负责人` : ""}
        </div>
      )}
      {st.gate1.missing.length > 0 && <div className="sub">关口 1 还差：{st.gate1.missing.join("、")}</div>}
      {error && <div className="err" role="alert">{error}</div>}
      {vals && <DraftNotice draft={draft.pending} what="要点卡填写" onRestore={() => setVals(draft.pending.value)} onDiscard={draft.clear} />}

      {card?.status === "extracting" && <div className="sub">正在从{card.basis_name}抽取要点…</div>}
      {card?.status === "failed" && <div className="err">{card.error}</div>}

      {isManager && (!card || card.status === "checked" || card.status === "failed") && !strict && (
        <div className="row wrap">
          <span className="sub">{card ? "补充协议或合同到达：上传出新版本" : "上传依据"}</span>
          <select className="inp" aria-label="依据类型" value={kind} onChange={(e) => setKind(e.target.value)}>
            {kinds.map((k) => <option key={k} value={k}>{st.basis_kinds[k]}</option>)}
          </select>
          <input type="file" aria-label="依据文件" accept=".docx,.pdf,.md,.txt" onChange={(e) => setFile(e.target.files[0] || null)} />
          <button className="u-btn sm" disabled={busy || !file} onClick={upload}>上传并抽取</button>
          {!card && <button className="u-btn sm" disabled={busy} onClick={blank}>没有文件，手填</button>}
        </div>
      )}
      {isManager && strict && !card && !vals && (
        <div className="row"><span className="sub">严格保护不上传合同，由项目经理手填要点卡。</span>
          <button className="u-btn sm" onClick={blank}>开始手填</button></div>
      )}

      {vals && isManager && (
        <>
          <div className="sub">第 2 步 · 核对要点卡：只需核对下面低置信与不一致的要点，其余已自动通过；“待与客户澄清”的要点之后生成澄清清单。</div>
          {review.length > 0 ? cardTable(review, "需要核对的要点") : <div className="sub">没有低置信或不一致的要点。</div>}
          {passed.length > 0 && (
            <details>
              <summary>{`其余 ${passed.length} 项已自动通过（展开查看）`}</summary>
              {cardTable(passed, "已自动通过的要点")}
            </details>
          )}
          <div className="row">
            <button className="u-btn pri" disabled={busy} onClick={() => save(true)}>核对完成</button>
            <button className="u-btn sm" disabled={busy} onClick={() => save(false)}>先存草稿</button>
            <span className="sub">出现测评、认证、密评结论用语的不能保存，请改为差距分析、符合性初判口径。</span>
          </div>
        </>
      )}

      {card?.status === "checked" && (
        <>
        <div className="in-kv-grid">
          {(allKv ? st.fields : st.fields.slice(0, KV_FIRST)).map((f) => {
            const v = card.fields[f.key];
            return (
              <div key={f.key} className="in-kv-tile">
                <div className="sb"><span className="sub">{f.name}</span><span className={`u-chip ${STATE_CLS[v.state] || "c-n"}`}>{st.states[v.state] || "未标"}</span></div>
                <div className="in-kv-v">{v.value || <span className="sub">—</span>}</div>
                {v.source && <div className="sub">来源：{v.source}</div>}
              </div>
            );
          })}
        </div>
        {st.fields.length > KV_FIRST && (
          <button type="button" className="u-btn sm" onClick={() => setAllKv((v) => !v)}>
            {allKv ? "收起" : `显示其余 ${st.fields.length - KV_FIRST} 项`}</button>
        )}
        </>
      )}

      <QuoteBlock q={st.quote} />
      <ContractOutputs st={st} />
      {step > 0 && isManager && card?.status === "checked" && (
        <div className="row wrap">
          <Link className="u-btn sm lnkb" to={`/project/${encodeURIComponent(code)}/settings?new=1`}>定项目经理与成员</Link>
          <Link className="u-btn pri lnkb" to={`/project/${encodeURIComponent(code)}`}>核对完成，进入项目</Link>
        </div>
      )}

      <h3 className="h2 fs3">授权与同意（授权台账）</h3>
      {st.data_refusal && <div className="u-chip c-a" role="status">{st.data_refusal}</div>}
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>授权</th><th>状态</th><th>版本</th><th>签署日期</th><th>记录人</th></tr></thead>
        <tbody>
          {st.ledger.map((x) => (
            <tr key={x.kind}>
              <td>{x.name}{x.required && <span className="sub"> · 关口 1 必需</span>}</td>
              <td>{x.current ? <span className={`u-chip ${x.current.status === "signed" ? "c-g" : "c-r"}`}>{x.current.status_name}</span> : <span className="sub">未登记</span>}</td>
              <td className="mono">{x.current?.version || ""}</td>
              <td className="mono">{x.current?.signed_on || ""}</td>
              <td>{x.current?.recorded_by || ""}</td>
            </tr>
          ))}
          {strict && (
            <tr><td>严格保护摘要卡书面同意</td>
              <td>{st.strict_consent ? <span className="u-chip c-g">已签</span> : <span className="sub">在摘要卡页登记</span>}</td>
              <td className="mono">{st.strict_consent?.doc_ref || ""}</td><td className="mono">{st.strict_consent?.signed_on || ""}</td><td /></tr>
          )}
        </tbody>
      </table>
      </div>
      {isManager && (
        <div className="row wrap">
          <span className="sub">登记授权</span>
          <select className="inp" aria-label="授权类型" value={auth.kind} onChange={(e) => setAuth({ ...auth, kind: e.target.value })}>
            {st.ledger.map((x) => <option key={x.kind} value={x.kind}>{x.name}</option>)}
          </select>
          <select className="inp" aria-label="授权状态" value={auth.status} onChange={(e) => setAuth({ ...auth, status: e.target.value })}>
            <option value="signed">已签</option><option value="withdrawn">已撤回</option>
          </select>
          <input className="inp" aria-label="版本" placeholder="版本，如 v2026.1" maxLength={32} value={auth.version} onChange={(e) => setAuth({ ...auth, version: e.target.value })} />
          <input className="inp" type="date" aria-label="签署日期" value={auth.signed_on} onChange={(e) => setAuth({ ...auth, signed_on: e.target.value })} />
          <button className="u-btn sm" disabled={busy || !auth.signed_on} onClick={() => run(() => api.recordAuthorization(code, auth))}>登记</button>
          <Link className="u-btn sm lnkb" to={`/project/${encodeURIComponent(code)}/settings?new=1`}>配置成员</Link>
        </div>
      )}
      {isManager && st.data_refusal && <SignBack code={code} strict={strict} promise={st.promise} run={run} />}
      <div className="sub">台账只记签署状态，不存附件正文；变更留历史（共 {st.history.length} 条）。</div>
    </section>
  );
}

// 六期 #1232（收口 #1204 A104）：授权签回——上传签字页由 Agent 核验（不过给原因），或登记客户承诺签回日期
// （到期前一天起“我的任务”出提醒卡）。严格保护签字页留在客户现场不上传，只登记承诺日期与手工台账。
export function SignBack({ code, strict, promise, run }) {
  const [file, setFile] = useState(null);
  const [due, setDue] = useState("");
  const [res, setRes] = useState(null);
  const upload = () => run(async () => { setRes(await api.uploadSignature(code, file)); setFile(null); });
  return (
    <div className="pnl pad" aria-label="授权签回">
      <div className="sb"><b>授权签回</b>
        {promise && <span className={`u-chip ${promise.overdue ? "c-r" : "c-a"}`}>承诺签回 {promise.due}{promise.overdue ? " · 已逾期" : ""}</span>}</div>
      {!strict && (
        <div className="row wrap mt6">
          <input className="inp" type="file" aria-label="签字页" onChange={(e) => setFile(e.target.files?.[0] || null)} />
          <button type="button" className="u-btn pri" disabled={!file} onClick={upload}>上传签字页核验</button>
        </div>
      )}
      {res && (res.passed
        ? <div className="u-chip c-g mt6" role="status">核验通过，签署日期 {res.signed_on}，授权台账已登记</div>
        : <div className="mt6" role="alert"><b>核验未通过：</b>{res.reasons.join("；")}</div>)}
      <div className="row wrap mt6">
        <span className="sub">客户还没签回？登记承诺签回日期</span>
        <input className="inp" type="date" aria-label="承诺签回日期" value={due} onChange={(e) => setDue(e.target.value)} />
        <button type="button" className="u-btn sm" disabled={!due} onClick={() => run(() => api.setSignPromise(code, due))}>登记承诺日期</button>
      </div>
    </div>
  );
}

// 六期 A100：合同交付件与验收标准逐条（⑲ 验收对照）、存疑进“请您确认”A 类、初版主计划（示意 36 ①）
export function ContractOutputs({ st }) {
  const items = st.items || [];
  const conf = st.kickoff_confirm || [];
  const plan = st.plan;
  if (!st.card && !items.length) return null;
  return (
    <>
      {items.length > 0 && (
        <>
          <h3 className="h2 fs3">交付件与验收标准<span className="sub"> 逐条抽取，验收时逐条对照</span></h3>
          <div className="tbl-wrap">
          <table className="tbl" aria-label="合同交付件">
            <thead><tr><th>合同交付件</th><th>验收标准</th><th>对应平台交付件</th></tr></thead>
            <tbody>
              {items.map((x) => (
                <tr key={x.name}>
                  <td>{x.name}</td>
                  <td>{x.acceptance || <span className="sub">未写</span>}</td>
                  <td>{x.pm_task ? <span className="u-chip c-a">平台无对应，标为项目管理任务</span> : <span title={x.titles.join("、")}>{x.mapped_to}</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
          {items[0]?.source && <div className="sub">已带入，来源{items[0].source}，可在要点卡里改。</div>}
        </>
      )}
      {conf.length > 0 && (
        <div className="u-chip c-a" role="status" aria-label="存疑">
          存疑 {conf.length} 处，已加入启动会“请您确认”A 类：{conf.map((x) => `${x.item}（${x.suggestion}）`).join("；")}
        </div>
      )}
      {plan && plan.rows.length > 0 && (
        <details>
          <summary className="sub">初版主计划已按 {plan.weeks} 周（{plan.weeks_source}）和产品基线排好，自 {plan.start} 起，启动会后会重排</summary>
          <div className="tbl-wrap">
          <table className="tbl" aria-label="初版主计划">
            <thead><tr><th>交付件</th><th>阶段</th><th>周次</th><th>起草日</th><th>完成日</th></tr></thead>
            <tbody>
              {plan.rows.map((r) => (
                <tr key={r.code}><td>{delivName(r.code, r.title)}</td><td>{r.stage}</td><td>{r.weeks}</td><td className="mono">{r.draft_on}</td><td className="mono">{r.due_on}</td></tr>
              ))}
            </tbody>
          </table>
          </div>
        </details>
      )}
    </>
  );
}

// #1090 C10：报价估算（只作对照，以合同为准）；偏差超阈值提示项目经理核对档位
export function QuoteBlock({ q }) {
  if (!q) return null;
  return (
    <div className="card" aria-label="报价估算">
      <div className="row wrap">
        <b>报价估算</b>
        <span className="u-chip c-n">咨询档位 {q.tier_name}</span>
        <span className={q.alert ? "u-chip c-a" : "sub"} role={q.alert ? "alert" : undefined}>{q.text}</span>
      </div>
      <div className="sub">档位基准 {q.base_days} 人日 × 规模系数 {q.factor}；偏差超 {Math.round(q.threshold * 100)}% 会提示。{q.note}</div>
    </div>
  );
}
