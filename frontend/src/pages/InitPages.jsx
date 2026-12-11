// 六期 #1147：立项三页（总成 5.3 立项 `#p0-contract` `#p0-team` `#p0-kb`，示意 54 v4 同名锚点），替换占位页。
// 只复用已有接口与组件：合同 = 要点卡与授权台账（Intake）+ 项目画像 + 范围怎么改；团队 = 成员与客户接口人只读，
// 维护仍在 交付设置 › 团队与转交（主数据唯一维护处）；预检 = 从驾驶舱 hero 搬来的预检与“是否等补齐”取舍卡。
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api.js";
import { LoadFail, Loading, ProjectLoading } from "../components/common.jsx";
import Intake from "../components/Intake.jsx";
import KbPrecheck from "../components/KbPrecheck.jsx";
import ProjectProfile from "../components/ProjectProfile.jsx";
import { RelLink } from "../components/kit.jsx";
import { stepName } from "../cockpit/navTree.js";
import { head, useProject } from "./ProjectPages.jsx";

const base = (code) => `/project/${encodeURIComponent(code)}`;
const ROLE = { manager: "项目经理", member: "项目成员" };
// 内部评审链（12-04）：顾问起草 → 项目经理复核 → 知识专家审阅 → 签署人签署（签署人默认项目经理）
export const SIGN_CHAIN = ["顾问起草", "项目经理复核", "知识专家审阅", "签署人签署"];

// 立项 › 合同：合同要点卡与授权台账、项目画像；锁定后范围改动一律进变更，人日在 交付管理 › 计划与人日
export function ContractPage({ code }) {
  const { p, error, load } = useProject(code);
  const [params] = useSearchParams();
  const step = params.get("new") ? 2 : 0;   // 新建项目第 2～4 步（六期 A100）在这里做
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  return (
    <>
      {head(p, stepName("p0-contract", p.depth) || "合同")}
      <Intake code={p.code} step={step} onChange={load} />
      <ProjectProfile code={p.code} />
      <section className="pnl pad" aria-label="范围怎么改">
        <h2 className="h2">范围与人日怎么改</h2>
        <ul className="lst">
          <li><span className="chip c-c">草案期</span> 立项到启动会确认单签回之前：直接改要点卡、留版本，不算变更。</li>
          <li><span className="chip c-g">锁定后</span> 任何改动先“记为变更”，Agent 对照基线算影响，再定：范围内澄清只记录；范围内调整由项目经理定；正式变更动人日、工期或交付件，要客户书面确认。</li>
        </ul>
        <div className="row mt8">
          <RelLink to={`${base(p.code)}/plan`}>交付管理 › 计划与人日</RelLink>
          <RelLink to={`${base(p.code)}/change`}>交付管理 › 变更登记册</RelLink>
          <RelLink to={`${base(p.code)}/n1-meet`}>启动会 › 会议（签回即锁定）</RelLink>
        </div>
      </section>
    </>
  );
}

// 立项 › 团队：我方成员与角色、评审链、客户接口人（只读）；增减人、换接口人在交付设置 › 团队与转交
export function TeamPage({ code }) {
  const { p, error, load } = useProject(code);
  const [members, setMembers] = useState(null);
  const [keys, setKeys] = useState(null);
  const [bad, setBad] = useState({});
  const [tick, setTick] = useState(0);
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
      <div className="grid-main">
        <section className="pnl pad" aria-label="我方团队">
          <h2 className="h2">我方团队 <span className="mono">{members?.length ?? ""}</span></h2>
          {bad.members && <LoadFail what="项目成员" onRetry={retry} />}
          {!members && !bad.members && <Loading inline />}
          {members && (
            <div className="tbl-wrap">
              <table className="tbl">
              <thead><tr><th>成员</th><th>项目角色</th></tr></thead>
              <tbody>{members.map((m) => (
                <tr key={m.username}><td>{m.display_name || m.username}</td><td>{ROLE[m.project_role] || m.project_role}</td></tr>
              ))}</tbody>
            </table></div>
          )}
          <div className="cap mt8">内部评审链</div>
          <div className="sub" aria-label="内部评审链">{SIGN_CHAIN.join(" → ")}（签署人默认项目经理）</div>
        </section>
        <section className="pnl pad" aria-label="客户接口人">
          <h2 className="h2">客户接口人 <span className="mono">{keys?.persons?.length ?? ""}</span></h2>
          {bad.keys && <LoadFail what="客户接口人" onRetry={retry} />}
          {!keys && !bad.keys && <Loading inline />}
          {keys && keys.persons.length === 0 && <div className="sub">还没有登记客户接口人，去团队与转交新增。</div>}
          {keys && keys.persons.length > 0 && (
            <div className="tbl-wrap">
              <table className="tbl">
              <thead><tr><th>角色</th><th>姓名</th><th>状态</th></tr></thead>
              <tbody>{keys.persons.map((k) => (
                <tr key={k.id}>
                  <td>{k.role}</td>
                  <td>{k.name}{k.signer && <span className="chip c-n ml6">授权书签字人</span>}</td>
                  <td><span className={`chip ${k.status === "active" ? "c-g" : "c-n"}`}>{k.status_name}</span></td>
                </tr>
              ))}</tbody>
            </table></div>
          )}
          <div className="sub mt8">接口人换人只改团队与转交，催办和会议对象自动跟着改。</div>
        </section>
      </div>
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
