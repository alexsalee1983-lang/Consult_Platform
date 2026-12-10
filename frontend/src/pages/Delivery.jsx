// 六期 A171 项目栏“项目管理”两页（设计基线 design/screens/54-全平台规划设计演示-v4.html，负责人 12-08 定）：
// 交付管理 = 一页四页签（交付件 / 计划与人日 / 变更 / 异常处理），页签在面包屑下，路径末段定页签（docs / plan / change / exc）；
// 交付设置 = 团队与转交（主数据唯一维护处）/ 定制（只显示与默认不同的项）/ 对外格式，?tab= 定页签。
// 各页签复用已有面板：交付件 = 输出包总表，计划与变更 = 项目管理横线（PmLine 分两半），异常处理 = 暂停 / 中止 / 提前结项（验收保留期在 结项汇报 › 收尾，A127）。
import { useCallback, useEffect, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router";
import { api } from "../api.js";
import { can } from "../allowed.js";
import { Loading, LoadFail, ProjectLoading } from "../components/common.jsx";
import Closeout from "../components/Closeout.jsx";
import Disputes, { ExcActions } from "../components/Disputes.jsx";
import Members from "../components/Members.jsx";
import RelLink from "../components/RelLink.jsx";
import FieldMatrix from "../components/FieldMatrix.jsx";
import KeyPersons from "../components/KeyPersons.jsx";
import { ClientTemplate } from "../components/CompanyTemplates.jsx";
import PmLine from "../components/PmLine.jsx";
import ScopeAsks from "../components/ScopeAsks.jsx";
import DepthChange from "../components/DepthChange.jsx";
import { custDiff, custPending, MANAGE_TABS, manageTab, SETTING_TABS, settingTab } from "../delivery.js";
import { head, OutputPage, useProject } from "./ProjectPages.jsx";

const base = (code) => `/project/${encodeURIComponent(code)}`;

export function Crumb({ code, name }) {
  return <div className="sub" aria-label="面包屑">{code} › {name}</div>;
}

export function Tabs({ label, items, on, to }) {
  return (
    <nav className="tabs" aria-label={label}>
      {items.map(([k, n]) => <Link key={k} to={to(k)} className={k === on ? "on" : undefined} aria-current={k === on ? "page" : undefined}>{n}</Link>)}
    </nav>
  );
}

const TITLE = Object.fromEntries(MANAGE_TABS);

export function DeliveryManagePage({ code }) {
  const { pathname } = useLocation();
  const tab = manageTab(pathname);
  const { p, error, load } = useProject(code);
  const [disputing, setDisputing] = useState(false);
  return (
    <>
      <Crumb code={code} name="交付管理" />
      <Tabs label="交付管理页签" items={MANAGE_TABS} on={tab} to={(k) => `${base(code)}/${k}`} />
      {!p ? <ProjectLoading code={code} error={error} onRetry={load} /> : (
        <>
          {head(p, tab === "change" ? "变更登记册" : TITLE[tab])}
          {tab === "docs" && <OutputPage code={code} bare />}
          {tab === "plan" && <PmLine code={code} part="plan" />}
          {tab === "change" && <><DepthChange code={code} onChange={load} /><ScopeAsks code={code} /><PmLine code={code} part="change" /></>}
          {tab === "exc" && (
            <>
              <div className="sub">不按计划走时在这里处置；每一步留痕。</div>
              <ExcActions code={code} onDispute={() => setDisputing(true)} />
              <Disputes code={code} open={disputing} onClose={() => setDisputing(false)} />
              <div id="closeout"><Closeout p={p} onChange={load} /></div>
            </>
          )}
        </>
      )}
    </>
  );
}

// 定制：只列与产品默认不同、仍在生效的项；待确认的去需求页办
function CustomDiff({ code }) {
  const [items, setItems] = useState(null);
  const [failed, setFailed] = useState(false);
  // 六期 A157：取数失败显示“没取到 · 重试”，不当成“全部沿用默认”
  const load = useCallback(() => { setFailed(false); api.customizations(code).then((r) => setItems(r.items || []), () => setFailed(true)); }, [code]);
  useEffect(load, [load]);
  if (failed) return <LoadFail what="定制项" onRetry={load} />;
  if (!items) return <Loading />;
  const rows = custDiff(items), pending = custPending(items);
  return (
    <>
      <section className="pnl pad" aria-label="与默认不同的项">
        <div className="sb"><span className="row"><b>与默认不同的项</b><span className="chip c-n">{rows.length}</span></span>
          <span className="sub">其余与产品默认一致，不列出</span></div>
        {rows.length ? (
          <div className="tbl-wrap">
            <table className="tbl">
            <thead><tr><th>项</th><th>本项目</th><th>来源</th><th>谁定 · 理由</th></tr></thead>
            <tbody>{rows.map((x) => (
              <tr key={x.id}>
                <td>{x.kind_name}{x.section_title ? ` · ${x.section_title}` : ""}</td>
                <td><b>{x.text}</b>{x.one_time ? <span className="sub">（一次性）</span> : null}</td>
                <td>{x.source_name}</td>
                <td>{[x.decided_by, x.reason].filter(Boolean).join(" · ") || "—"}</td>
              </tr>))}
            </tbody>
          </table></div>
        ) : <div className="sub">本项目全部沿用产品默认。</div>}
      </section>
      {pending > 0 && <div className="sub">另有 {pending} 项待确认，<RelLink to={`${base(code)}/change`}>去 交付管理 › 变更 确认</RelLink></div>}
      <div className="sub">数据档位、范围、交付件清单不在这里改：立项后只读，经变更登记改（升严格档另需客户书面同意）。</div>
    </>
  );
}

// 对外格式：本项目导出时用的版式（现有平台能力，只读）；客户指定模板等按后续工作项接入
function OutFormat({ p }) {
  const strict = p.tier === "strict";
  const [f, setF] = useState(null);
  // 六期 #1149 D17：密级、术语并入对外格式（54-v4 FMT12）；取数失败只少这几行，不挡页面
  useEffect(() => { api.clientTemplate(p.code).then((r) => setF(r.format || null), () => setF(null)); }, [p.code]);
  const rows = [
    ["报告模板", "公司 Word 报告模板（知识管理员在“规则与阈值 › 公司模板”维护）；客户指定模板在下面上传", "公司级 / 客户级"],
    ["密级标注", f ? `客户版每页“${f.level}”；内部版标“${f.internal_level}”（程序锁定区，模板不能改写）` : "按项目档位由程序锁定区填写", "客户级"],
    ["术语与口径", f ? `${f.wording}；项目术语 ${f.terms.term} 条、关键数字 ${f.terms.number} 条，起草和导出都按它统一` : "按项目术语表与关键数字表统一", "客户级 + 公司级"],
    ["修订说明", f ? f.revision : "导出时自动生成", "公司级"],
    ["交付件文字", strict ? "严格档：一律用占位符，不出现客户真名" : "标准数据档：按项目资料起草", "随数据档位"],
    ["草稿标记", "未签署的交付件导出带“草稿”页眉，导出自动留痕", "公司级 · 只读"],
    ["交付语言", f ? f.language : "中文", "客户级"],
  ];
  return (
    <section className="pnl pad" aria-label="对外格式">
      <div className="tbl-wrap">
        <table className="tbl">
        <thead><tr><th>项</th><th>本项目</th><th>层级</th></tr></thead>
        <tbody>{rows.map(([a, b, c]) => <tr key={a}><td>{a}</td><td>{b}</td><td>{c}</td></tr>)}</tbody>
      </table></div>
      <div className="sub">客户级设置属客户资料，随项目删除；术语表从调研与事实清单正文自动建，不手工维护。</div>
    </section>
  );
}

export function DeliverySettingsPage({ code }) {
  const [params] = useSearchParams();
  const tab = settingTab(params.get("tab"));
  const { p, error, load } = useProject(code);
  const fresh = params.get("new") === "1";
  return (
    <>
      <Crumb code={code} name="交付设置" />
      <Tabs label="交付设置页签" items={SETTING_TABS} on={tab} to={(k) => `${base(code)}/settings?tab=${k}`} />
      {!p ? <ProjectLoading code={code} error={error} onRetry={load} /> : (
        <>
          {head(p, "交付设置")}
          <div className="sub">团队与转交（主数据唯一维护处）· 定制（只显示与默认不同的项）· 对外格式 · {can(p, "manage") ? "可改，改动留痕 v+1" : "你是只读"}</div>
          {fresh && (
            <div className="pnl pad" role="status" aria-label="立项后下一步">
              立项完成。下一步：在下面勾选项目成员并添加，然后<Link to={base(p.code)}>回驾驶舱</Link>开始启动包。
            </div>
          )}
          {tab === "team" && (
            <>
              <div className="sub">团队成员在这里增减与转交，这里是项目主数据唯一维护处；驾驶舱只读并链到这里。有未完成任务的人先转交再移除。</div>
              <Members code={p.code} />
              <KeyPersons code={p.code} />
              <FieldMatrix code={p.code} />
            </>
          )}
          {tab === "custom" && <CustomDiff code={p.code} />}
          {tab === "fmt" && <><OutFormat p={p} /><ClientTemplate code={p.code} /></>}
        </>
      )}
    </>
  );
}
