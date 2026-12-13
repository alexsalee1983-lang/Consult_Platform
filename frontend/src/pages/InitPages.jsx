// 六期 #1147：立项三页（总成 5.3 立项 `#p0-contract` `#p0-team` `#p0-kb`，示意 54 v4 同名锚点）。
// 只复用已有接口与组件：合同 = 要点卡与授权台账（Intake）+ 项目画像 + 范围怎么改；团队 = 成员与客户接口人只读，
// 维护仍在 交付设置 › 团队与转交（主数据唯一维护处）；预检 = 从驾驶舱 hero 搬来的预检与“是否等补齐”取舍卡。
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api.js";
import { LoadFail, Loading, ProjectLoading } from "../components/common.jsx";
import Intake from "../components/Intake.jsx";
import KbPrecheck from "../components/KbPrecheck.jsx";
import ProjectProfile from "../components/ProjectProfile.jsx";
import { RelLink, StatusChip } from "../components/kit.jsx";
import { stepName } from "../cockpit/navTree.js";
import { head, useProject } from "./ProjectPages.jsx";
import { Tabs, useTab } from "./StepPages2.jsx";

const base = (code) => `/project/${encodeURIComponent(code)}`;
const ROLE = { manager: "项目经理", member: "项目成员" };
// 六期 #1232：我方团队“分工”列 = 内部评审链里的位置（签署人默认项目经理）
export const DUTY = { manager: "项目经理复核 · 签署人（默认）", member: "顾问起草" };
// 范围基线：要点卡里定范围的五项（后端 intake.SCOPE_KEYS）；issue 1345 起按 54 v4 f-p-contract 由项目经理“核对完成并锁定”，
// 启动会确认单签回仍是关口 1（客户确认），二者分开
export const SCOPE_KEYS = ["goal", "scope", "exclusions", "deliverables", "acceptance"];
// 内部评审链（12-04）：顾问起草 → 项目经理复核 → 知识专家审阅 → 签署人签署（签署人默认项目经理）
export const SIGN_CHAIN = ["顾问起草", "项目经理复核", "知识专家审阅", "签署人签署"];

// 立项 › 合同（54 v4 p0-contract）：要点卡 ｜ 范围基线 两个页签。要点卡与授权台账、项目画像在“要点卡”；
// 范围基线取要点卡里定范围的五项，启动会确认单签回即锁定，锁定后改动一律进变更（人日在 交付管理 › 计划与人日）
export function ContractPage({ code }) {
  const { p, error, load } = useProject(code);
  const [params] = useSearchParams();
  const [tab, setTab] = useTab(["card", "base"]);
  const step = params.get("new") ? 2 : 0;   // 新建项目第 2～4 步（六期 A100）在这里做
  const [tick, setTick] = useState(0);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  return (
    <>
      {head(p, stepName("p0-contract", p.depth) || "合同")}
      <Tabs label="合同页签" tab={tab} onTab={setTab} tabs={[["card", "要点卡"], ["base", "范围基线"]]} />
      {tab === "card" && (
        <>
          <ContractLock code={p.code} onDone={() => setTick((t) => t + 1)} />
          <Intake key={tick} code={p.code} step={step} onChange={load} />
          <ProjectProfile code={p.code} />
        </>
      )}
      {tab === "base" && <ScopeBaseline code={p.code} />}
    </>
  );
}

// issue 1345（54 v4 f-p-contract）：合同与应答书、售前纪要逐项比对，不一致的项目经理逐项定（三选一），
// 都定了且要点卡已核对才能“核对完成并锁定”；定为“交客户在启动会上确认”的进启动会“请您确认”A 类
export const DECISION_ORDER = ["contract", "include", "client"];

export function ContractLock({ code, onDone }) {
  const [st, setSt] = useState(null);
  const [bad, setBad] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    setBad(false);
    api.intake(code).then((r) => live && setSt(r)).catch(() => live && setBad(true));
    return () => { live = false; };
  }, [code, tick]);
  if (bad) return <LoadFail what="核对与锁定" onRetry={() => setTick((t) => t + 1)} />;
  const card = st?.card;
  if (!card) return null;
  const rows = st.inconsistencies || [];
  const open = rows.filter((r) => !r.choice).length;
  const locked = !!card.locked_at;
  const run = async (fn) => {
    setBusy(true); setErr("");
    try { setSt(await fn()); onDone?.(); } catch (e) { setErr(typeof e.message === "string" ? e.message : "操作失败"); } finally { setBusy(false); }
  };
  return (
    <section className="pnl pad mb12" aria-label="核对与锁定">
      <div className="sb">
        <h2 className="h2">核对与锁定</h2>
        {locked ? <StatusChip tone="ok">已锁定为范围基线 v{card.version}</StatusChip>
          : st.is_manager && (
            <button type="button" className="u-btn pri sm" disabled={busy || card.status !== "checked" || open > 0}
              onClick={() => run(() => api.lockContract(code))}>核对完成并锁定</button>
          )}
      </div>
      <div className="sub">自动与应答书、售前纪要比对，项目经理只处理“不一致”项；锁定后作为范围基线，变更登记和验收都对照它。
        启动会确认单签回是请客户确认（关口 1），与这里分开。</div>
      {!locked && card.status !== "checked" && <div className="sub mt6">要点卡核对完成后才能锁定。</div>}
      {!locked && !st.is_manager && <div className="sub mt6">只有项目经理能定不一致项和锁定。</div>}
      {err && <div className="note-amber mt8">{err}</div>}
      {rows.length > 0 && (
        <div className="mt8" aria-label="不一致，需要你定">
          <div className="row wrap"><b>不一致，需要你定</b><StatusChip tone={open ? "warn" : "ok"}>{open ? `待定 ${open}` : `已定 ${rows.length}`}</StatusChip></div>
          {rows.map((r) => (
            <div key={r.key} className="pnl pad mt6" aria-label={`不一致：${r.name}`}>
              <b>{r.name}</b>
              <div className="sub">{r.sources.map((s) => `${s.basis_name}：${s.value || "未提及"}`).join(" · ")}</div>
              <div className="row wrap mt6">
                {DECISION_ORDER.map((k) => (
                  <button key={k} type="button" className={r.choice === k ? "u-btn sm on" : "u-btn sm"} aria-pressed={r.choice === k}
                    disabled={busy || locked || !st.is_manager} onClick={() => run(() => api.decideContract(code, r.key, k))}>
                    {st.decision_choices?.[k] || k}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function ScopeBaseline({ code }) {
  const [st, setSt] = useState(null);
  const [bad, setBad] = useState(false);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    setBad(false);
    api.intake(code).then((r) => live && setSt(r)).catch(() => live && setBad(true));
    return () => { live = false; };
  }, [code, tick]);
  const card = st?.card;
  const locked = !!card?.locked_at;   // issue 1345：项目经理核对完成并锁定
  const names = Object.fromEntries((st?.fields || []).map((f) => [f.key, f.name]));
  const rows = card ? SCOPE_KEYS.filter((k) => card.fields?.[k]?.value) : [];
  return (
    <div className="grid-main">
      <section className="pnl pad" aria-label="范围基线">
        <div className="sb">
          <h2 className="h2">范围基线{card && <span className="sub mono"> v{card.version}</span>}</h2>
          {card && <span className={`u-chip ${locked ? "c-g" : "c-c"}`}>{locked ? "已锁定" : "草案"}</span>}
        </div>
        {bad && <LoadFail what="范围基线" onRetry={() => setTick((t) => t + 1)} />}
        {!st && !bad && <Loading inline />}
        {st && rows.length === 0 && <div className="sub">要点卡还没有范围条目，先在“要点卡”上传依据或手填。</div>}
        {rows.length > 0 && (
          <div className="tbl-wrap">
            <table className="tbl">
              <thead><tr><th>范围条目</th><th>内容</th><th>来源</th><th>状态</th></tr></thead>
              <tbody>{rows.map((k) => {
                const v = card.fields[k];
                return (
                  <tr key={k}>
                    <td>{names[k] || k}</td>
                    <td className="pre">{v.value}</td>
                    <td className="sub">{v.source || "—"}</td>
                    <td>{locked ? <span className="u-chip c-g">锁定</span> : <span className="u-chip c-c">{st.states?.[v.state] || "草案"}</span>}</td>
                  </tr>
                );
              })}</tbody>
            </table>
          </div>
        )}
      </section>
      <section className="pnl pad" aria-label="范围怎么改">
        <h2 className="h2">范围与人日怎么改</h2>
        <ul className="lst">
          <li><span className="u-chip c-c">草案期</span> 项目经理“核对完成并锁定”之前：直接改要点卡、留版本，不算变更。</li>
          <li><span className="u-chip c-g">锁定后</span> 任何改动先“记为变更”，Agent 对照基线算影响，再定：范围内澄清只记录；范围内调整由项目经理定；正式变更动人日、工期或交付件，要客户书面确认。</li>
        </ul>
        <div className="row wrap mt8">
          <RelLink to={`${base(code)}/plan`}>交付管理 › 计划与人日</RelLink>
          <RelLink to={`${base(code)}/change`}>交付管理 › 变更登记册</RelLink>
          <RelLink to={`${base(code)}/n1-meet`}>启动会 › 会议（客户确认，关口 1）</RelLink>
        </div>
      </section>
    </div>
  );
}

// 立项 › 团队：我方成员与角色、评审链、客户接口人（只读）；增减人、换接口人在交付设置 › 团队与转交
export function TeamPage({ code }) {
  const { p, error, load } = useProject(code);
  const [members, setMembers] = useState(null);
  const [keys, setKeys] = useState(null);
  const [bad, setBad] = useState({});
  const [tick, setTick] = useState(0);
  const [tab, setTab] = useTab(["us", "cu"]);
  useEffect(() => {
    let live = true;
    setBad({});
    api.members(code).then((r) => live && setMembers(r)).catch(() => live && setBad((b) => ({ ...b, members: true })));
    api.keyPersons(code).then((r) => live && setKeys(r)).catch(() => live && setBad((b) => ({ ...b, keys: true })));
    return () => { live = false; };
  }, [code, tick]);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const retry = () => setTick((t) => t + 1);
  const team = `${base(p.code)}/settings?tab=team`;
  return (
    <>
      {head(p, stepName("p0-team", p.depth) || "团队")}
      <div className="pnl pad mb12" role="note">
        人员调整、客户接口人换人只在 交付设置 › 团队与转交 改；移出成员时未完成的任务自动转给接替人。 <RelLink to={team}>去团队与转交</RelLink>
      </div>
      <Tabs label="团队页签" tab={tab} onTab={setTab} tabs={[["us", "我方团队"], ["cu", "客户接口人（通讯录）"]]} />
      {tab === "us" && (
        <section className="pnl pad" aria-label="我方团队">
          <h2 className="h2">我方团队 <span className="mono">{members?.length ?? ""}</span></h2>
          {bad.members && <LoadFail what="项目成员" onRetry={retry} />}
          {!members && !bad.members && <Loading inline />}
          {members && (
            <div className="tbl-wrap">
              <table className="tbl">
              <thead><tr><th>成员</th><th>项目角色</th><th>分工（评审链）</th></tr></thead>
              <tbody>{members.map((m) => (
                <tr key={m.username}><td>{m.display_name || m.username}</td><td>{ROLE[m.project_role] || m.project_role}</td>
                  <td className="sub">{DUTY[m.project_role] || "—"}</td></tr>
              ))}</tbody>
            </table></div>
          )}
          <div className="cap mt8">内部评审链</div>
          <div className="sub" aria-label="内部评审链">{SIGN_CHAIN.join(" → ")}（签署人默认项目经理）</div>
        </section>
      )}
      {tab === "cu" && (
        <section className="pnl pad" aria-label="客户接口人">
          <h2 className="h2">客户接口人 <span className="mono">{keys?.persons?.length ?? ""}</span></h2>
          {bad.keys && <LoadFail what="客户接口人" onRetry={retry} />}
          {!keys && !bad.keys && <Loading inline />}
          {keys && keys.persons.length === 0 && <div className="sub">还没有登记客户接口人，去团队与转交新增。</div>}
          {keys && keys.persons.length > 0 && (
            <div className="tbl-wrap">
              <table className="tbl">
              <thead><tr><th>角色</th><th>姓名</th><th>平台用途</th><th>状态</th></tr></thead>
              <tbody>{keys.persons.map((k) => (
                <tr key={k.id}>
                  <td>{k.role}</td>
                  <td>{k.name}{k.signer && <span className="u-chip c-n ml6">授权书签字人</span>}</td>
                  <td className="sub">{k.signer ? "授权书签字 · 会议与催办对象" : "会议与催办对象"}</td>
                  <td><span className={`u-chip ${k.status === "active" ? "c-g" : "c-n"}`}>{k.status_name}</span></td>
                </tr>
              ))}</tbody>
            </table></div>
          )}
          <div className="sub mt8">只记岗位，不在这里显示个人联系方式；接口人换人只改团队与转交，催办和会议对象自动跟着改。</div>
        </section>
      )}
    </>
  );
}

// 立项 › 预检：本项目知识缺口只在这里看；驾驶舱只留摘要
export function PrecheckPage({ code }) {
  const { p, error, load } = useProject(code);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  return (
    <>
      {head(p, stepName("p0-kb", p.depth) || "预检")}
      <KbPrecheck code={p.code} />
    </>
  );
}
