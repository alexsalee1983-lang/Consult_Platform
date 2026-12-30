import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import CloseRetro from "./CloseRetro.jsx";
import { EmptyState } from "./kit.jsx";
import ClientFileBench from "./ClientFileBench.jsx";
import { Loading } from "./common.jsx";
import ClosingDeletion from "./ClosingDeletion.jsx";
import Disposal from "./Disposal.jsx";
import { useAuth } from "../auth.jsx";
import RelLink from "./RelLink.jsx";
import { delivName } from "../delivNames.js";   // 六期 #920：界面只写中文名
import { fmtTime } from "../localDate.js";

// 项目驾驶舱的“结项清单”与“终止项目”（四期 A31 ⑦⑧）：成员可看清单；终止仅项目经理可见，需填原因并二次确认
// 四期 A38：清单加未处理修订指令与结项复盘；六期 A169 起收尾顺序为 验收 → 复盘 → 归档 → 处置，验收不再等复盘
// 六期 A155：清单按收尾四步排：验收对照 → 复盘与沉淀 → 归档 → 数据处置（负责人 12-08 定顺序）
// 四期 A42：客户签字凭证（只记状态、日期、页数与哈希，文件不保存）、暂停 / 恢复、终止或提前结项（之后进结项复盘）
const KIND_NAME = { terminate: "终止", early_close: "提前结项" };
// 六期 #1230：收尾从一页长滚动改成四个页签（54-v4 n5-close：验收对照 → 复盘与沉淀 → 归档 → 数据处置），?tab= 直达
export const CLOSE_TABS = [["accept", "验收"], ["retro", "复盘"], ["archive", "归档"], ["dispose", "处置"]];
export const closeTab = (t) => (CLOSE_TABS.some(([k]) => k === t) ? t : "accept");
// issue 1334：页签模式页头只一层标题，按底稿 f-accept / f-retro / f-archive / f-dispose（不再叠“结项清单”）
export const CLOSE_HEAD = {
  accept: ["验收对照", "按合同验收标准逐条对照交付件、签字记录和外发登记"],
  retro: ["复盘与沉淀", "结项汇报后 5 个工作日内完成，排在归档、数据处置之前（去标识候选要从项目资料里取）"],
  archive: ["交付归档包", "终版交付件、签字页、外发登记和验收对照一次打包，交公司档案"],
  dispose: ["数据处置", "兑现告知书承诺：合同约定结项后删除或返还；到期由平台发起"],
};

// 归档包（54-v4 收尾 › 归档）：终版交付件、签字页、外发登记和验收对照一次打包；只出数字
// issue 1339：项目经理“生成归档包”（后台打包，存项目区、随项目删除），列最近几次并可下载
const JOB_NAME = { queued: ["排队中", "c-a"], running: ["打包中", "c-a"], done: ["已生成", "c-g"], failed: ["失败", "c-r"] };

function ArchiveJobs({ code, isManager, canMake }) {
  const [info, setInfo] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = () => api.archiveJobs(code).then(setInfo).catch((e) => setError(e.message || "加载失败"));
  useEffect(() => { load(); }, [code]);   // eslint-disable-line react-hooks/exhaustive-deps

  async function run(fn) {
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  const items = info?.items || [];
  return (
    <div className="col g6 mt8" aria-label="归档包生成记录">
      {isManager && canMake && (
        <div className="row">
          <button className="u-btn pri" disabled={busy} onClick={() => run(async () => { await api.makeArchive(code); await load(); })}>生成归档包</button>
          {items.length > 0 && <button className="u-btn sm" disabled={busy} onClick={() => run(load)}>刷新</button>}
        </div>
      )}
      {items.length > 0 && (
        <ul className="lst" aria-label="最近生成">
          {items.map((j) => {
            const [n, c] = JOB_NAME[j.status] || [j.status, "c-n"];
            return (
              <li key={j.job_id} className="sb">
                <span>{fmtTime(j.at)} · {j.by}{j.error ? ` · ${j.error}` : ""}</span>
                <span className="row"><span className={`u-chip ${c}`}>{n}</span>
                  {isManager && j.status === "done" && (
                    <button className="u-btn sm" disabled={busy} onClick={() => run(() => api.archiveDownload(code, j.job_id))}>下载</button>
                  )}</span>
              </li>
            );
          })}
        </ul>
      )}
      {error && <div className="err" role="alert">{error}</div>}
    </div>
  );
}

function Archive({ a, code, isManager }) {
  if (!a || !a.deliverables_total) {
    return <EmptyState title="还没有可归档的交付件">交付件签署后，这里列出归档包内容。</EmptyState>;
  }
  return (
    <section className="pnl pad" aria-label="交付归档包">
      <b>内容</b>
      <ul className="lst mt8" aria-label="归档包内容">
        <li>终版交付件 {a.deliverables_signed} / {a.deliverables_total} 份已签署</li>
        <li>签字页 {a.sign_proofs} 份（确认单、授权书、验收单等，只记哈希）</li>
        <li>外发登记 {a.exports} 条</li>
        <li>验收对照表</li>
      </ul>
      <div className="sub">不含：访谈纪要、客户原始资料、内部记录。</div>
      <div className="sub" role="note">终版交付件含客户信息，公司能否留存、留存多久要与告知书承诺一致（Q9 待法务）；在此之前，归档包同样受保留期和删除约定管理。</div>
      <ArchiveJobs code={code} isManager={isManager} canMake={a.deliverables_signed > 0} />
    </section>
  );
}

function SignProofs({ code, proofs, onDone }) {
  const [kind, setKind] = useState("acceptance");
  const [signedOn, setSignedOn] = useState("");
  const [pages, setPages] = useState("1");
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [disposalOk, setDisposalOk] = useState(false);   // issue 1933：处置清单确认有效后才收数据处置确认书
  useEffect(() => {
    api.disposal(code).then((x) => setDisposalOk(!!x?.confirmed?.valid)).catch(() => setDisposalOk(false));
  }, [code]);

  async function submit() {
    setBusy(true);
    setError("");
    try {
      await api.addSignProof(code, kind, signedOn, Number(pages), file);
      setFile(null);
      await onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="sub" aria-label="客户签字凭证">
      <b>客户签字凭证 {proofs.length}</b>
      {proofs.length > 0 && (
        <ul className="lst">{proofs.map((x) => (
          <li key={x.id}>{x.kind_name} · 已签 · {x.signed_on} · {x.pages} 页 · 摘要 {x.sha256.slice(0, 12)}</li>
        ))}</ul>
      )}
      <div className="row">
        <select className="sm" aria-label="凭证类型" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="acceptance">验收单</option>
          <option value="scope">范围确认单</option>
          <option value="disposal" disabled={!disposalOk}>数据处置确认书</option>
        </select>
        <input className="inp" type="date" aria-label="签字日期" value={signedOn} onChange={(e) => setSignedOn(e.target.value)} />
        <input className="inp" type="number" min={1} max={200} aria-label="页数" value={pages} onChange={(e) => setPages(e.target.value)} />
        <input type="file" accept=".pdf,.docx,.jpg,.jpeg,.png" aria-label="签字页文件" onChange={(e) => setFile(e.target.files?.[0] || null)} />
        <button className="u-btn sm" disabled={busy || !file || !signedOn} onClick={submit}>登记签字页</button>
      </div>
      {!disposalOk && <div className="sub tx-amber">处置清单确认后才能登记数据处置确认书（收尾 · 数据处置）。</div>}
      <div className="sub">只传签字页；平台只记“已签”、日期、页数和摘要哈希，文件和正文不保存。</div>
      {error && <div className="err" role="alert">{error}</div>}
    </div>
  );
}

// 五期 A79：合同验收标准逐条对照（要点卡“验收标准”拆条），全部勾选才算结项条件满足；只有项目经理能勾
// issue 1334：页签模式按底稿 f-accept 出表（合同要求 / 客户确认），确认列由项目经理勾
function Acceptance({ code, items, unchecked, canTick, onDone, table }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function tick(key, checked) {
    setBusy(true);
    setError("");
    try {
      await api.tickAcceptance(code, key, checked);
      await onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  if (table) {
    return (
      <div aria-label="合同验收标准逐条对照">
        <div className="tbl-wrap">
          <table className="tbl" aria-label="验收对照表">
            <thead><tr><th>合同要求</th><th>客户确认</th></tr></thead>
            <tbody>{items.map((i) => (
              <tr key={i.key}>
                <td>{i.text}</td>
                <td><label className="sub"><input type="checkbox" checked={i.checked} disabled={busy || !canTick}
                  aria-label={`确认：${i.text}`} onChange={(e) => tick(i.key, e.target.checked)} /> {i.checked ? "已确认" : "待确认"}</label></td>
              </tr>
            ))}</tbody>
          </table>
        </div>
        <div className={`sub ${unchecked ? "tx-amber" : "tx-ok"}`}>未确认 {unchecked} 条；全部确认才算验收条件满足（只有项目经理能勾）。</div>
        {error && <div className="err" role="alert">{error}</div>}
      </div>
    );
  }
  return (
    <div className="sub" aria-label="合同验收标准逐条对照">
      <b className={unchecked ? "tx-amber" : "tx-ok"}>合同验收标准逐条对照 · 未勾 {unchecked}</b>
      <ul className="lst">{items.map((i) => (
        <li key={i.key}>
          <label><input type="checkbox" checked={i.checked} disabled={busy || !canTick}
            onChange={(e) => tick(i.key, e.target.checked)} /> {i.text}</label>
        </li>
      ))}</ul>
      {error && <div className="err" role="alert">{error}</div>}
    </div>
  );
}

function Pause({ p, onDone }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run(fn) {
    setBusy(true);
    setError("");
    try {
      await fn();
      setOpen(false);
      setReason("");
      await onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  if (p.paused_on) {
    return (
      <div className="row">
        <span className="u-chip c-a">已于 {p.paused_on} 暂停：关口与提醒已冻结</span>
        <button className="u-btn sm" disabled={busy} onClick={() => run(() => api.resumeProject(p.code))}>恢复项目</button>
        {error && <div className="err" role="alert">{error}</div>}
      </div>
    );
  }
  return (
    <div className="col g6">
      {!open
        ? <div className="row"><button className="u-btn sm" onClick={() => setOpen(true)}>暂停项目</button></div>
        : (
          <>
            <label className="sub">暂停原因（不写客户名称，最多 200 字）
              <input className="inp" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} />
            </label>
            <div className="row">
              <button className="u-btn pri" disabled={busy || !reason.trim()} onClick={() => run(() => api.pauseProject(p.code, reason.trim()))}>确认暂停</button>
              <button className="u-btn" disabled={busy} onClick={() => { setOpen(false); setError(""); }}>取消</button>
            </div>
          </>
        )}
      {error && <div className="err" role="alert">{error}</div>}
    </div>
  );
}

// issue 2426（v10 p59-wrapup ④ 处置规则，总成 5.10）：只读说明，不放按钮
function DisposalRules() {
  return (
    <section className="pnl pad col g4" aria-label="处置规则">
      <span className="cap">处置规则</span>
      <ul className="lst sub">
        <li>收尾四步顺序固定（验收 → 复盘 → 归档 → 处置），数据处置必须最后。</li>
        <li>到期日 = 归档确认日 + 保存期限（告知书变量，结项后 6 个月）。</li>
        <li>删除范围含项目全景、修订表、三本账、会议条目、成员事件、导入件。</li>
        <li>审计只记哈希与类别，不记客户原文。</li>
      </ul>
    </section>
  );
}

// tab 不传时（交付管理 › 异常处理）整页显示；收尾页按页签只显示一步
export default function Closeout({ p, onChange, tab }) {
  const { user } = useAuth();
  const [list, setList] = useState(null);
  const [isManager, setIsManager] = useState(false);
  const [step, setStep] = useState(0);   // 0 收起 / 1 填原因 / 2 二次确认
  const [reason, setReason] = useState("");
  const [kind, setKind] = useState("terminate");   // 四期 A42：terminate 终止 / early_close 提前结项
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const [loadErr, setLoadErr] = useState("");   // 六期 A151（走查 LD28）：加载失败不再静默
  const load = () => api.closeout(p.code).then((x) => { setList(x); setLoadErr(""); })
    .catch((e) => setLoadErr(e.message || "加载失败"));
  useEffect(() => { load(); }, [p.code]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    api.members(p.code)
      .then((ms) => setIsManager(ms.some((m) => m.username === user?.username && m.project_role === "manager")))
      .catch(() => setIsManager(false));
  }, [p.code, user]);

  async function terminate() {
    setBusy(true);
    setError("");
    try {
      await api.terminateProject(p.code, reason.trim(), kind);
      setStep(0);
      setReason("");
      await load();
      onChange?.();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  if (!list) {
    if (!loadErr) return <Loading inline what="结项清单" />;
    return (
      <section className="pnl pad" aria-label="结项清单">
        <div className="err" role="alert">结项清单加载失败：{loadErr}</div>
        <div className="row"><button className="u-btn sm" onClick={load}>重试</button></div>
      </section>
    );
  }
  const show = (k) => !tab || tab === k;
  const rows = [
    ["未签署的交付件", list.unsigned.map((d) => delivName(d.code, d.title))],
    ["未关闭的确认卡", list.open_cards.map((c) => c.title)],
    ["需更新的章", list.stale_sections.map((s) => `${delivName(s.deliverable_code)} 第 ${s.seq} 章 ${s.title}`)],
    ["未生效的定制项", (list.open_customizations || []).map((c) => c.text)],
    ["未处理的变更单", (list.open_change_orders || []).map((o) => `${o.request}（${o.status_name}）`)],
    ["未落实的修订指令", (list.open_revisions || []).map((r) =>
      `${r.route_name} · ${delivName(r.deliverable)}${r.section ? ` 第 ${r.section} 章` : ""}`)],
    // issue 2493（总成 5.13 v3.5）：事实清单经客户确认闭环从调研 → 分析关口移到收尾，不丢
    ["事实清单客户确认未闭环", (list.d3_confirm_missing || []).map((t) => t.replace(/^D3 /, ""))],
    ["缺验收单签字凭证", list.acceptance_proof_missing ? ["请在下面登记验收单签字页"] : []],
  ];
  const [h1, hsub] = tab ? CLOSE_HEAD[tab] : ["结项清单", ""];
  const h3 = (t) => !tab && <h3 className="doc-h3">{t}</h3>;   // 整页模式（异常处理）才分节标题
  return (
    <section className="pnl pad" aria-label="结项清单">
      <div className="sb">
        <div><h2 className="h2">{h1}</h2>{hsub && <div className="sub">{hsub}</div>}</div>
        {list.terminated_on
          ? <span className="u-chip c-r">已于 {list.terminated_on} {KIND_NAME[list.terminate_kind] || "终止"}</span>
          : <span className={`u-chip ${list.ready ? "c-g" : "c-a"}`}>{list.ready ? "可以结项" : "尚有未完成项"}</span>}
      </div>
      {tab && <ClosingDeletion code={p.code} isManager={isManager} />}{/* 收尾顺序条在页签之上，四页共用 */}
      {tab && (
        <nav className="u-tabs" aria-label="收尾页签">
          {CLOSE_TABS.map(([k, n]) => <Link key={k} to={{ search: `?tab=${k}` }} className={k === tab ? "on" : undefined}
            aria-current={k === tab ? "page" : undefined}>{n}</Link>)}
        </nav>
      )}
      {show("accept") && (
        <>
          {h3("验收对照")}
          {(list.acceptance_items || []).length > 0 ? (
            <Acceptance code={p.code} items={list.acceptance_items} unchecked={list.acceptance_unchecked || 0}
              canTick={isManager} onDone={load} table={!!tab} />
          ) : tab && <EmptyState title="要点卡里还没有验收标准">立项要点卡写明验收标准后，这里逐条对照。</EmptyState>}
          {rows.map(([label, items]) => (!tab || items.length > 0) && (
            <div key={label} className="sub">
              <b className={items.length ? "tx-amber" : "tx-ok"}>{label} {items.length}</b>
              {items.length > 0 && <ul className="lst">{items.map((t) => <li key={t}>{t}</li>)}</ul>}
            </div>
          ))}
          <ClientFileBench code={p.code} kind="acceptance" title="验收单" exportLabel="导出验收单"
            onExport={() => api.acceptanceExport(p.code)} />
        </>
      )}
      {show("retro") && (
        <>
          {h3("复盘与沉淀")}
          {tab
            ? <CloseRetro code={p.code} summary={list.retro_summary} revisit={list.revisit} retro={list.retro}
              isManager={isManager} onDone={() => { load(); onChange?.(); }} />
            : <div className="sub">复盘（三问、回访、沉淀候选、后续机会）在收尾页签里做。{" "}
              <RelLink to={`/project/${encodeURIComponent(p.code)}/n5-close?tab=retro`}>收尾 · 复盘</RelLink></div>}{/* issue 1339：整页模式不再渲染旧复盘组件 */}
        </>
      )}
      {show("archive") && (
        <>
          {h3("归档")}
          {tab && <Archive a={list.archive} code={p.code} isManager={isManager} />}
          <div className="sub">验收单与数据处置确认书的客户签收件都登记后，项目自动归档。</div>
          {!list.terminated_on && <SignProofs code={p.code} proofs={list.sign_proofs || []} onDone={load} />}
        </>
      )}
      {show("dispose") && (
        <>
          {h3("数据处置")}
          {tab && <DisposalRules />}
          {tab && <Disposal code={p.code} isManager={isManager} />}
          <ClientFileBench code={p.code} kind="disposal" title="数据处置确认书" exportLabel="生成数据处置确认书"
            onExport={() => api.disposalExport(p.code)} />
          {!tab && <ClosingDeletion code={p.code} isManager={isManager} />}
        </>
      )}
      {show("dispose") && isManager && !list.terminated_on && step === 0 && (
        <div id="exc-pause" className="col g6">{/* #1175 D15：异常处理页顶“发起暂停 / 中止”定位到这里 */}
          <Pause p={p} onDone={() => { load(); onChange?.(); }} />
          <div className="row"><button className="u-btn sm" onClick={() => setStep(1)}>终止或提前结项</button></div>
        </div>
      )}
      {isManager && step > 0 && (
        <div className="col g6">
          <div className="row" role="radiogroup" aria-label="终止方式">
            {Object.entries(KIND_NAME).map(([k, name]) => (
              <label key={k} className="sub">
                <input type="radio" name="terminate-kind" value={k} checked={kind === k} disabled={step === 2}
                  onChange={() => setKind(k)} /> {name}
              </label>
            ))}
          </div>
          <label className="sub">{KIND_NAME[kind]}原因（不写客户名称，最多 200 字）
            <input className="inp" maxLength={200} value={reason} disabled={step === 2}
              onChange={(e) => setReason(e.target.value)} />
          </label>
          {step === 2 && (
            <div className="sub err">
              确认{KIND_NAME[kind]}？将停止自动推进、关闭全部待办确认卡，保留期从今天起算并生成删除计划，随后进入结项复盘（可选“本项目无可沉淀”），此操作不能撤销。
            </div>
          )}
          {error && <div className="err" role="alert">{error}</div>}
          <div className="row">
            {step === 1
              ? <button className="u-btn pri" disabled={!reason.trim()} onClick={() => setStep(2)}>下一步</button>
              : <button className="u-btn pri" disabled={busy} onClick={terminate}>确认{KIND_NAME[kind]}</button>}
            <button className="u-btn" disabled={busy} onClick={() => { setStep(0); setError(""); }}>取消</button>
          </div>
        </div>
      )}
    </section>
  );
}
