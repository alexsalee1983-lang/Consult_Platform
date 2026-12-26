// 六期 工序 v2 6.1（issue 1499）：立项 · 项目全景（关口页，演示 60-v6 › 项目全景）。12 栏栅格：
// 主角图 9 维度完整度环（每维一段，段内按 已确认 / 待核 / 缺口 着色，点一段过滤到该维度）；
// 左 9 维度目录带缺口数；中字段卡（值、来源角标、状态，可编辑回写，带修订号防并发）；
// 范围、交付与验收、周期里程碑三维度是只读的合同要点预览（可点跳原文；不一致项选以哪份为准）；
// 右栏（issue 1502）：关口 0 清单 + 放行（GateChecklist，只给项目经理）、知识准备度卡、团队摘要（只读 + 维护 →）。
// 缺口三去向（我来补 / 问客户 / 不需要，“不需要”必填理由）；预分类 A 内部能定 / B 已定需告知 / C 要客户定由后端程序规则给。
// issue 1529：“信息源地图”视图（五条同步规则、13 类主数据、干系人部门与停用）；改字段值前先看影响（有影响才要再点确认）。
import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api.js";
import { offerUndo } from "../undo.js";
import { LoadFail, Loading, ProjectLoading } from "../components/common.jsx";
import { RelLink, StatusChip } from "../components/kit.jsx";
import { Legend } from "../components/charts.jsx";
import GateChecklist from "../components/GateChecklist.jsx";
import KbReadiness from "../components/KbReadiness.jsx";
import KbPrecheck from "../components/KbPrecheck.jsx";
import Intake from "../components/Intake.jsx";
import ProjectProfile from "../components/ProjectProfile.jsx";
import { ImpactTable, SourceMapPanel } from "../components/SourceMap.jsx";
import { pageTitle } from "../cockpit/navTree.js";
import { head, useProject } from "./ProjectPages.jsx";

const base = (code) => `/project/${encodeURIComponent(code)}`;
// 一色一义：已确认绿、待核琥珀、缺口红
export const GROUPS = [["confirmed", "已确认", "var(--ok)"], ["pending", "待核", "var(--amber)"], ["gap", "缺口", "var(--crim)"]];
const TONE = { confirmed: "ok", pending: "warn", gap: "danger" };
const GAP_CHOICES = [["gap_self", "我来补"], ["gap_client", "问客户"], ["gap_na", "不需要"]];
const DECIDE = [["contract", "以合同为准"], ["include", "纳入范围"], ["client", "交客户在启动会上确认"]];

// 环的分段：每个维度按字段数占一段，段内依次画 已确认 / 待核 / 缺口（为 0 的不画）
export function ringSegments(dims) {
  const out = [];
  for (const d of dims || []) {
    for (const [g, name, color] of GROUPS) {
      const n = d.counts?.[g] || 0;
      if (n) out.push({ dim: d.key, dimName: d.name, group: g, name, color, value: n });
    }
  }
  return out;
}

export function FactsRing({ dims, active, onPick, size = 180 }) {
  const segs = ringSegments(dims);
  const total = segs.reduce((s, x) => s + x.value, 0);
  const r = 40, c = 2 * Math.PI * r;
  const done = segs.filter((x) => x.group === "confirmed").reduce((s, x) => s + x.value, 0);
  let off = 0;
  return (
    <svg viewBox="0 0 110 110" width={size} height={size} role="img" aria-label="9 维度完整度环" className="f-none">
      <circle cx="55" cy="55" r={r} fill="none" stroke="var(--s3)" strokeWidth="14" />
      {total > 0 && segs.map((x) => {
        const len = (x.value / total) * c;
        const el = (
          <circle key={`${x.dim}-${x.group}`} data-dim={x.dim} data-group={x.group} className="fx-seg" cx="55" cy="55" r={r}
            fill="none" stroke={x.color} strokeWidth="14" strokeOpacity={active && active !== x.dim ? 0.3 : 1}
            strokeDasharray={`${Math.max(len - 0.6, 0.1)} ${c - Math.max(len - 0.6, 0.1)}`} strokeDashoffset={-off}
            transform="rotate(-90 55 55)" role="button" tabIndex={0} aria-label={`${x.dimName} ${x.name} ${x.value} 项`}
            onClick={() => onPick(x.dim)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onPick(x.dim)}>
            <title>{`${x.dimName} · ${x.name} ${x.value}`}</title>
          </circle>
        );
        off += len;
        return el;
      })}
      <text x="55" y="58" textAnchor="middle" fill="var(--tx)" fontSize="16" fontWeight="700">{total ? `${Math.round((done / total) * 100)}%` : "—"}</text>
      <text x="55" y="72" textAnchor="middle" fill="var(--tx3)" fontSize="8">已确认</text>
    </svg>
  );
}

function SourceTag({ f }) {
  if (!f.source_name) return null;
  return <StatusChip tone="info" title={f.source_ref || f.source_name}>{f.source_name}{f.source_ref ? ` · ${f.source_ref}` : ""}</StatusChip>;
}

// 缺口去向：合同没写明的只读字段也能选（关口 0 放行前）；“不需要”要写一句理由
function GapChoices({ f, busy, save, cls }) {
  const [why, setWhy] = useState(null);
  return (
    <>
      {GAP_CHOICES.map(([k, n]) => (
        <button key={k} type="button" className="u-btn sm" aria-pressed={f.status === k} disabled={busy || (f.status === k && k !== "gap_na")}
          onClick={() => (k === "gap_na" ? setWhy(f.reason || "") : save({ status: k }))}>{n}</button>
      ))}
      {cls && <StatusChip tone="muted" title="预分类：谁能决定">{`${cls.class} ${cls.class_name}`}</StatusChip>}
      {f.status === "gap_na" && f.reason && why === null && <span className="sub">理由：{f.reason}</span>}
      {why !== null && (
        <span className="row g6">
          <input className="inp" aria-label={`${f.label}不需要的理由`} placeholder="写一句理由" maxLength={200} value={why}
            onChange={(e) => setWhy(e.target.value)} />
          <button type="button" className="u-btn sm" disabled={busy || !why.trim()}
            onClick={() => save({ status: "gap_na", reason: why.trim() }).then((ok) => ok && setWhy(null))}>标为不适用</button>
        </span>
      )}
    </>
  );
}

function FieldCard({ code, f, cls, locked, onSaved }) {
  const [text, setText] = useState(f.value || "");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [impact, setImpact] = useState(null);
  const box = useRef(null);
  const gapish = !f.value && (f.group === "gap" || f.status === "gap_na");
  useEffect(() => { setText(f.value || ""); }, [f.value, f.revision]);
  const save = async (body) => {
    setBusy(true); setMsg("");
    try {
      const r = await api.saveFact(code, f.key, body, f.revision);
      onSaved();
      const old = f.value || "";
      if ("value" in body && body.value !== old && r?.revision != null) {   // issue 1731：格子改动 10 秒可撤销（改回原值，仍带修订号）
        offerUndo({ text: `已保存“${f.label}”`, undo: async () => { await api.saveFact(code, f.key, { value: old }, r.revision); onSaved(); } });
      }
      return true;
    } catch (e) {
      setMsg(e.status === 409 ? "这一项已被别人改过，已刷新为最新值" : (e.detail?.summary || e.message || "没有保存"));
      if (e.status === 409) onSaved();
      return false;
    } finally { setBusy(false); }
  };
  // 改前看影响：有段落或日程、问卷受影响就先列出来，再点“确认保存”；没有影响直接保存
  const preview = async () => {
    setBusy(true); setMsg("");
    try {
      const pv = await api.factImpact(code, f.key);
      if ((pv.impacts || []).some((x) => x.count > 0)) { setImpact(pv.impacts); return; }
    } catch { /* 取不到影响不拦保存 */ } finally { setBusy(false); }
    save({ value: text });
  };
  return (
    <article className="pnl pad mb8" aria-label={f.label} data-key={f.key}>
      <div className="sb">
        <b>{f.label}</b>
        <span className="row g6">
          <SourceTag f={f} />
          <StatusChip tone={TONE[f.group]}>{f.status_name}</StatusChip>
        </span>
      </div>
      {f.readonly ? (
        <>
          <div className="sub mt8">{f.value || "合同未写明"}{f.source_type === "contract" && <> · <RelLink to={`${base(code)}/p0-facts?view=contract`}>看原文</RelLink></>}</div>
          {gapish && !locked && <div className="row g6 mt8"><GapChoices f={f} busy={busy} save={save} cls={cls} /></div>}
        </>
      ) : (
        <>
          <textarea ref={box} className="inp w-full mt8" rows={2} aria-label={`${f.label}的值`} value={text} disabled={busy}
            onChange={(e) => setText(e.target.value)} />
          <div className="row g6 mt8">
            <button type="button" className="u-btn sm" disabled={busy || text.trim() === (f.value || "")}
              onClick={preview}>保存</button>
            {f.group === "pending" && f.value && text.trim() === f.value && <>   {/* issue 2034（v10 p59-overview）：Agent 抽取待核 → 核对无误 / 改 */}
              <button type="button" className="u-btn sm pri" disabled={busy} onClick={() => save({ value: f.value, status: "confirmed" })}>核对无误</button>
              <button type="button" className="u-btn sm" disabled={busy} onClick={() => box.current?.focus()}>改</button>
            </>}
            {gapish && !text.trim() && <GapChoices f={f} busy={busy} save={save} cls={cls} />}
            {f.revision > 0 && <span className="sub mono">修订 {f.revision}</span>}
          </div>
        </>
      )}
      {impact && (
        <div className="mt8" role="dialog" aria-label={`改${f.label}前看影响`}>
          <div className="sub">改这一项会影响下面这些地方：</div>
          <ImpactTable impacts={impact} label="改前影响" />
          <div className="row g6 mt8">
            <button type="button" className="u-btn sm" onClick={() => setImpact(null)}>取消</button>
            <button type="button" className="u-btn pri sm" disabled={busy}
              onClick={() => save({ value: text }).then(() => setImpact(null))}>确认保存</button>
          </div>
        </div>
      )}
      {msg && <div className="sub mt8" role="alert">{msg}</div>}
    </article>
  );
}

function Inconsistencies({ code, items, onDone }) {
  const [err, setErr] = useState("");
  if (!items?.length) return null;
  const pick = (key, choice) => api.decideContract(code, key, choice).then(onDone).catch((e) => setErr(e.message || "没有保存"));
  return (
    <section className="pnl pad mb8" aria-label="不一致项">
      <div className="cap">合同、应答书、售前纪要不一致 {items.length} 项：选以哪份为准</div>
      <ul className="lst">
        {items.map((x) => (
          <li key={x.key}>
            <b>{x.name}</b> <span className="sub">{x.sources.map((s) => `${s.basis_name}：${s.value || "未写明"}`).join("；")}</span>
            <div className="row g6 mt8">
              {DECIDE.map(([k, n]) => (
                <button key={k} type="button" className="u-btn sm" disabled={x.choice === k} onClick={() => pick(x.key, k)}>{n}</button>
              ))}
            </div>
          </li>
        ))}
      </ul>
      {err && <div className="sub" role="alert">{err}</div>}
    </section>
  );
}

// issue 2034（v10 p59-overview“关口 0 之前：先行启动”）：合同未签回时的四步；本项目是否走过先行启动读关口 0 的放行记录。
const PRE_STEPS = [
  ["合同未签回", "商务已定、签章在途，写明预计签回日"],
  ["项目经理申请先行启动", "只做内部准备：组队、计划、知识准备度、启动材料草稿"],
  ["业务负责人批准", "在“我的任务 · 审批与认可”卡里批"],
  ["合同签回 → 转正式，放行关口 0", "先行期间不收客户资料、不联系客户、不外发"],
];
export function PreStart({ gate }) {
  return (
    <section className="pnl pad mb8" aria-label="先行启动">
      <div className="sb"><h3 className="cap">关口 0 之前：先行启动</h3><span className="sub">合同未签回时</span></div>
      <ol className="lst mt8">
        {PRE_STEPS.map(([t, d], i) => <li key={t}><b>{i + 1} · {t}</b><div className="sub">{d}</div></li>)}
      </ol>
      <div className="sub mt8">{gate?.released ? "本项目关口 0 已放行，未走或已结束先行启动。" : "申请先行启动在新建项目时勾选（须部门负责人确认）。"}</div>
    </section>
  );
}

export function TeamSummary({ code, members }) {
  return (
    <section className="pnl pad" aria-label="团队摘要">
      <div className="sb"><h3 className="cap">团队摘要</h3><RelLink to={`${base(code)}/settings?tab=team`}>维护 →</RelLink></div>
      {members === null ? <div className="sub mt8">正在取数…</div> : (
        <ul className="lst mt8">
          {members.map((m) => <li key={m.username}>{m.display_name || m.username} <span className="sub">{m.project_role === "manager" ? "项目经理" : "项目成员"}</span></li>)}
          {!members.length && <li className="sub">还没有成员</li>}
        </ul>
      )}
    </section>
  );
}

// issue 2013（总成 9.2“立项三页 → 项目全景一页”）：原 立项 › 合同（要点卡、授权台账、项目画像，新建项目第 2～4 步）、立项 › 预检（逐章知识准备度）
// 并成本页两个视图；团队只读摘要在右栏，维护只在 交付设置 › 团队与转交
export const VIEWS = [["fields", "字段卡"], ["sources", "数据源头表"], ["contract", "合同包"], ["kb", "知识准备度"]];

export function ProjectFactsPage({ code }) {
  const { p, error, load } = useProject(code);
  const [data, setData] = useState(null);
  const [gate, setGate] = useState(null);
  const [exp, setExp] = useState({});
  const exportAll = () => {
    setExp({ busy: true });
    api.factsXlsx(code).then(() => setExp({ ok: "已导出项目全景（xlsx，带隐藏编号）：离线核对后到 回收 › 统一导入 导回" }))
      .catch((e) => setExp({ err: typeof e?.message === "string" ? e.message : "导出失败" }));
  };
  const [pre, setPre] = useState(null);
  const [members, setMembers] = useState(null);
  const [bad, setBad] = useState(false);
  const [dim, setDim] = useState("");
  const [q, setQ] = useSearchParams();
  const view = VIEWS.some(([k]) => k === q.get("view")) ? q.get("view") : "fields";   // 视图进地址：旧合同、预检地址兼容跳到这里
  const setView = (k) => setQ((cur) => { const n = new URLSearchParams(cur); if (k === "fields") n.delete("view"); else n.set("view", k); n.delete("new"); return n; }, { replace: true });
  const [smap, setSmap] = useState(null);
  const reload = useCallback(() => {
    setBad(false);
    api.projectFacts(code).then(setData).catch(() => setBad(true));
    api.sourceMap(code).then(setSmap).catch(() => setSmap(null));
    api.gate0(code).then(setGate).catch(() => setGate(null));
  }, [code]);
  useEffect(() => {
    api.kbPrecheck(code).then(setPre).catch(() => setPre({ defined: false }));
    api.members(code).then((ms) => setMembers(ms || [])).catch(() => setMembers([]));
  }, [code]);
  useEffect(() => { reload(); }, [reload]);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const dims = data?.dimensions || [];
  const t = data?.totals || { confirmed: 0, pending: 0, gap: 0 };
  const shown = dims.filter((d) => !dim || d.key === dim);
  const parts = GROUPS.map(([g, name, color]) => ({ label: name, value: t[g] || 0, color }));
  return (
    <>
      {head(p, pageTitle("p0-facts", p.depth, view === "sources" ? "sources" : ""))}
      {bad && <LoadFail what="项目全景" onRetry={reload} />}
      {!data && !bad && <Loading inline />}
      {data && (
        <div className="fx12">
          <section className="fx-hero pnl pad row g14" aria-label="完整度">
            <FactsRing dims={dims} active={dim} onPick={(k) => setDim((cur) => (cur === k ? "" : k))} />
            <div>
              <h2 className="h2">9 维度完整度</h2>
              <Legend parts={parts} />
              <div className="sub mt8">
                {t.gap ? `还有 ${t.gap} 个缺口：每个选“我来补 / 问客户 / 不需要”` : "没有缺口"}
                {data.strict && "；严格保护项目不预填，只收去标识后的摘要"}
              </div>
              {dim && <button type="button" className="u-btn sm mt8" onClick={() => setDim("")}>看全部维度</button>}
              <button type="button" className="u-btn sm mt8" disabled={exp.busy} title="合同要点基线几列只读：导回时不写回，改动走变更登记册"
                onClick={exportAll}>导出项目全景</button>
              {exp.ok && <div className="sub mt6" role="status">{exp.ok}</div>}
              {exp.err && <div className="err mt6" role="alert">{exp.err}</div>}
              <div className="u-seg mt8" role="group" aria-label="视图">
                {VIEWS.map(([k, n]) => <button key={k} type="button" className={view === k ? "on" : ""} aria-pressed={view === k} onClick={() => setView(k)}>{n}</button>)}
              </div>
            </div>
          </section>
          {view === "sources" && <div className="fx-wide"><SourceMapPanel code={code} data={smap} onChanged={reload} /></div>}
          {view === "contract" && (
            <div className="fx-wide" aria-label="合同包">
              <Intake code={p.code} step={q.get("new") ? 2 : 0} onChange={() => { load(); reload(); }} />
              <ProjectProfile code={p.code} />
            </div>
          )}
          {view === "kb" && <div className="fx-wide"><KbPrecheck code={p.code} /></div>}
          {view === "fields" && <>
          <nav className="fx-l pnl pad" aria-label="9 维度目录">
            <ul className="lst">
              {dims.map((d) => (
                <li key={d.key}>
                  <button type="button" className={`u-btn sm w-full ${dim === d.key ? "on" : ""}`} aria-pressed={dim === d.key}
                    onClick={() => setDim(dim === d.key ? "" : d.key)}>
                    {d.name}{d.readonly ? "（合同要点）" : ""} <span className="mono">{d.counts.gap ? `缺 ${d.counts.gap}` : "齐"}</span>
                  </button>
                </li>
              ))}
            </ul>
          </nav>
          <section className="fx-m" aria-label="字段卡">
            {shown.map((d) => (
              <div key={d.key} aria-label={d.name} role="group">
                <div className="sb mb8"><span className="cap">{d.name}</span>
                  {d.readonly && <span className="sub">合同要点预览 · 只读，改动走 <RelLink to={`${base(code)}/change`}>变更登记册</RelLink></span>}
                </div>
                {d.key === "scope" && <Inconsistencies code={code} items={data.inconsistencies} onDone={reload} />}
                {d.fields.map((f) => <FieldCard key={f.key} code={code} f={f} onSaved={reload}
                  cls={gate?.items?.find((x) => x.kind === "gap" && x.key === f.key)} locked={!!gate?.released && d.readonly} />)}
              </div>
            ))}
          </section>
          </>}
          <aside className="fx-r">
            {gate && (
              <GateChecklist code={code} title="关口 0：全景放行" checks={gate.checks} released={gate.released}
                canRelease={(gate.allowed_actions || []).includes("release")} blockedReason={gate.blocked_reason}
                onRelease={() => api.releaseGate0(code).then(setGate).then(reload)} />
            )}
            {gate?.released && <div className="sub mb8">合同要点基线已锁定（基线 v{gate.released.baseline_version}），改动走 <RelLink to={`${base(code)}/change`}>变更登记册</RelLink></div>}
            <KbReadiness code={code} pre={pre} />
            <PreStart gate={gate} />
            <TeamSummary code={code} members={members} />
          </aside>
        </div>
      )}
    </>
  );
}
