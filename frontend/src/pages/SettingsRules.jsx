import { Fragment, useCallback, useEffect, useState } from "react";
import CompanyTemplates, { TemplateCandidates } from "../components/CompanyTemplates.jsx";
import KbPending from "../components/KbPending.jsx";
import TemplatePacks from "../components/TemplatePacks.jsx";
import { Link, useSearchParams } from "react-router";
import { api } from "../api.js";
import { notifyTodos } from "../cockpit/view.js";
import { NoPermission, useAuth } from "../auth.jsx";
import { Loading, LoadFail } from "../components/common.jsx";
import Icon from "../components/Icon.jsx";
import { PageHeader, StatusChip, TONES } from "../components/kit.jsx";
import { useKbMeta } from "../components/kb.jsx";
import { REASON_MAX, canDecide } from "../runtimeConfig.js";
import { HeatGrid, MiniBars, StepChain } from "../components/V10Charts.jsx";

// 六期 C2（#917，平台整体设计总成 3.3、建议 1、2；54-v4 定稿）：账户区 › 规则与阈值，五个页签：
// 产品与模块配置 / 交付规则 / 知识规则 / 公司模板 / 版本与审批。项目经理只读、知识管理员提议、业务负责人审批。
// 规则集只有 r# 版本，单项只显示“自 r# 起”；改动须写理由，一次提议一张负责人审批卡，批准前旧值继续生效；
// 回退走同一套审批。运行层敏感项（原“二次确认”）也在审批卡上批。可写率默认组合由负责人设定（X21）。

const GATE = { passed: "通过", regressed: "未通过", skipped: "不需要", error: "出错" };
const show = (v) => (v === null || v === undefined || v === "" ? "—" : String(v));

// 只收改过的项；非数值返回错误
export function changedValues(items, drafts) {
  const values = {};
  const errors = [];
  for (const it of items) {
    const t = String(drafts[it.key] ?? "").trim();
    if (!t) continue;
    const n = Number(t);
    if (!Number.isFinite(n)) errors.push(`“${it.label}”须为数值`);
    else if (n !== it.value) values[it.key] = n;
  }
  return { values, errors };
}

function Changes({ items }) {
  return items.map((i) => (
    <div key={i.key}>{i.label}：<span className="mono">{show(i.old_value)} → {i.value === null ? "恢复文件值" : show(i.value)}</span>
      {i.sensitive && <> <StatusChip tone="warn">敏感</StatusChip></>}</div>
  ));
}

function ApprovalCards({ me, focus, onDone, next }) {
  const [cards, setCards] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const load = useCallback(() => api.approvals().then((r) => setCards(r.cards)).catch((e) => setMsg(e.message)), []);
  useEffect(() => { load(); }, [load]);
  async function decide(id, approve) {
    setBusy(true);
    setMsg("");
    try {
      await api.decideApproval(id, approve);
      setMsg(approve ? "已批准，新版本生效" : "已驳回，旧值继续生效");
      notifyTodos();   // #1092：深链进来的 TaskBack 办完回我的任务、角标刷新
      await load();
      onDone();
    } catch (e) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  }
  if (!cards) return msg ? <div className="err" role="alert">{msg}</div> : null;
  return (
    <section className="pnl pad" aria-label="负责人审批">
      <h2 className="h2">负责人审批（{cards.length}）</h2>
      {msg && <div className="note-amber" role="status">{msg}</div>}
      {cards.length === 0 && <div className="sub">没有待审批的改动</div>}
      <ul className="lst">
        {cards.map((c) => {
          const ok = canDecide({ status: "pending", requested_by: c.requested_by }, me);
          return (
            <li key={c.id} className={`sb${String(c.id) === focus ? " bl-a" : ""}`} aria-current={String(c.id) === focus ? "true" : undefined}>
              <div className="row g6">
                <b>{c.title}</b>
                <StatusChip tone={c.kind === "rules" ? "info" : "warn"}>{c.kind === "rules" ? "规则与阈值" : "运行层"}</StatusChip>
                {c.eval_gate && <StatusChip tone={c.eval_gate === "passed" ? "ok" : "warn"}>回归评测{GATE[c.eval_gate] || c.eval_gate}</StatusChip>}
              </div>
              <Changes items={c.items} />
              <div className="sub">理由：{c.reason}　发起人：{c.requested_by}</div>
              <div className="row g6">
                <button type="button" className="u-btn sm" disabled={busy || !ok} title={ok ? "" : "发起人不能审批自己提的改动"}
                  onClick={() => decide(c.id, true)}>{c.kind === "rules" && next ? `批准 ${next}` : "批准"}</button>
                <button type="button" className="u-btn sm" disabled={busy || !ok} title={ok ? "" : "发起人不能审批自己提的改动"}
                  onClick={() => decide(c.id, false)}>退回</button>
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

// 六期 A19 就绪列：x/y，必需项全过为 ok、否则 bad；点开看缺项（docs/产品工厂范围稿.md 3.1）
function Readiness({ r, open, onToggle }) {
  const tone = !r.required_ok ? "danger" : r.passed < r.total ? "warn" : "ok";
  return (
    <button type="button" className={`u-chip ${TONES[tone]}`} aria-expanded={open} disabled={!r.missing.length}
      title={r.required_ok ? "必需项全部通过" : "必需项未通过"} onClick={onToggle}>{r.passed}/{r.total}</button>
  );
}

// 六期 A234（#1534）：全景字段清单 · 产品 × 9 维度（格内数字 = 字段数，悬停看字段名）；知识管理员提议改动出负责人审批卡
function FieldList({ products, propose }) {
  const dims = products.find((p) => p.facts?.length)?.facts || [];
  const [product, setProduct] = useState(products[0]?.code || "");
  const [dim, setDim] = useState(dims[0]?.key || "");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  if (!dims.length) return null;
  async function save() {
    setBusy(true);
    setMsg("");
    try {
      const r = await api.proposeFieldList(product, dim, reason.trim());
      setMsg(r.created ? "已提交，已生成一张负责人审批卡，批准前字段清单不变" : "同样的提议已有一张待审批卡");
      setReason("");
    } catch (e) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="pnl pad mt12" aria-label="全景字段清单">
      <div className="row g6 wrap mb8"><h3 className="h2">全景字段清单 · 产品 × 9 维度</h3><span className="sub">格内数字 = 字段数，悬停看字段名</span></div>
      <HeatGrid label="全景字段清单热力格" cols={dims.map((d) => d.name)}
        rows={products.filter((p) => p.facts?.length).map((p) => ({ label: p.name, cells: dims.map((d) => p.facts.find((x) => x.key === d.key)?.count ?? null) }))} />
      <div className="sub mt6"><b>结论：</b>{products.filter((p) => p.facts?.length).map((p) => `${p.name} ${p.facts_total} 个字段`).join("，")}；字段清单改动走版本与审批。</div>
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>产品</th>{dims.map((d) => <th key={d.key}>{d.name}</th>)}<th>合计</th></tr></thead>
        <tbody>
          {products.filter((p) => p.facts?.length).map((p) => (
            <tr key={p.code}>
              <td>{p.code} {p.name}</td>
              {dims.map((d) => {
                const cell = p.facts.find((x) => x.key === d.key);
                return <td key={d.key} className="mono" title={(cell?.fields || []).join("、")}>{cell ? cell.count : "—"}</td>;
              })}
              <td className="mono">{p.facts_total}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      {propose ? (
        <div className="mt8">
          <div className="row g6 wrap">
            <select className="inp" aria-label="提议产品" value={product} onChange={(e) => setProduct(e.target.value)}>
              {products.filter((p) => p.facts?.length).map((p) => <option key={p.code} value={p.code}>{p.code} {p.name}</option>)}
            </select>
            <select className="inp" aria-label="提议维度" value={dim} onChange={(e) => setDim(e.target.value)}>
              {dims.map((d) => <option key={d.key} value={d.key}>{d.name}</option>)}
            </select>
          </div>
          <textarea className="inp w-full mt6" aria-label="字段清单提议理由" maxLength={REASON_MAX} placeholder="要加、删或改哪些字段，为什么（必填）"
            value={reason} onChange={(e) => setReason(e.target.value)} />
          <button type="button" className="u-btn sm mt6" disabled={busy || !reason.trim()} onClick={save}>提交字段清单提议</button>
          {msg && <div className="note-amber mt6" role="status">{msg}</div>}
        </div>
      ) : <div className="sub mt8">只读：字段清单改动由知识管理员提议、业务负责人批准，随产品配置发版。</div>}
    </section>
  );
}

// 产品基线：问卷、资料清单、观察清单（版本随产品配置）；候选只经 公司模板 › 版本与审批，本页只读
function Baselines({ products }) {
  const rows = products.flatMap((p) => (p.baselines || []).map((b) => ({ ...b, product: p })));
  if (!rows.length) return null;
  const items = (b) => (b.items == null ? "随题库生成" : b.required != null ? `${b.items} 项（必需 ${b.required}）` : `${b.items} 题以内`);
  return (
    <section className="pnl pad mt12" aria-label="产品基线">
      <div className="row g6 wrap mb8"><h3 className="h2">产品基线</h3><span className="sub">问卷、资料清单、观察清单 · 基线候选 {rows.filter((b) => b.candidate).length} → <Link className="lnk" to="/settings/rules?tab=ver">版本与审批</Link></span></div>
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>基线</th><th>产品</th><th>版本</th><th>候选</th><th>流程</th></tr></thead>
        <tbody>
          {rows.map((b) => (
            <tr key={`${b.product.code}-${b.kind}`}>
              <td>{b.kind}</td><td>{b.product.name}</td><td className="mono" title={items(b)}>{show(b.version)}</td>
              <td>{b.candidate ? <StatusChip tone="warn">{b.candidate}</StatusChip> : "—"}</td>
              <td>{b.flow}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      <div className="sub mt8">项目里改过的问卷、资料清单、观察清单经去标识检查后由程序移交候选，进 公司模板 › 版本与审批，不进投料箱；严格保护项目不产生候选。</div>
    </section>
  );
}

// 产品与模块配置（只读）：产品目录 + 产品级流程模板随产品配置文件版本
function Products({ propose }) {
  const meta = useKbMeta();
  const [products, setProducts] = useState(null);
  const [open, setOpen] = useState(null);
  const [bad, setBad] = useState(false);
  const loadProducts = useCallback(() => { setBad(false); api.catalogProducts().then(setProducts).catch(() => setBad(true)); }, []);
  useEffect(loadProducts, [loadProducts]);
  if (bad) return <LoadFail what="产品与模块配置" onRetry={loadProducts} />;
  if (!products) return <Loading />;
  return (
    <>
    <section className="pnl pad" aria-label="产品与模块配置">
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>编号</th><th>名称</th><th>版本</th><th>状态</th><th>模块</th><th>交付件</th><th>就绪</th></tr></thead>
        <tbody>
          {products.map((p) => (
            <Fragment key={p.code}>
            <tr>
              <td className="mono">{p.code}</td><td>{p.name}</td><td className="mono">{p.version}</td>
              <td><StatusChip tone={p.ready ? "ok" : "warn"}>{p.ready ? "已上线" : "框架占位"}</StatusChip></td>
              <td className="mono">{p.modules.length}</td><td className="mono">{p.deliverables.length}</td>
              <td>{p.readiness && <Readiness r={p.readiness} open={open === p.code}
                onToggle={() => setOpen(open === p.code ? null : p.code)} />}</td>
            </tr>
            {open === p.code && p.readiness?.missing.length > 0 && (
              <tr><td colSpan={7}>
                <ul className="sub" aria-label={`${p.code} 缺项`}>
                  {p.readiness.missing.map((m) => (
                    <li key={m.name}><StatusChip tone={m.level === "必需" ? "danger" : "warn"}>{m.level}</StatusChip>{" "}
                      {m.name}：还没配好，请联系系统管理员补齐</li>))}
                </ul>
              </td></tr>)}
            </Fragment>
          ))}
        </tbody>
      </table>
      </div>
      <div className="sub mt8">就绪：产品就绪自检通过项 / 总项（必需项缺了会静默降级，建议项是运行层配置），点开看缺什么。</div>
      <div className="sub mt8">产品级流程模板（工序、会议、章节、内部评审链）随产品配置版本，立项时按产品带入，项目里只改与默认不同的项。</div>
      {meta && <div className="row g6 wrap mt8">
        {(meta.industries || []).map((i) => <span key={i} className="u-chip">{i}</span>)}</div>}
    </section>
    <FieldList products={products} propose={propose} />
    <Baselines products={products} />
    </>
  );
}

// 交付规则：平台固定规则只读（改动走红线流程）；#1152 D35 默认保留期可由知识管理员提议，缩短是敏感项，
// 出业务负责人审批卡，批准前旧值继续生效，批准后只对新立项生效（54-v4 sens54）
// #1525 A226：默认签署链、公司级角色模板只读展示；任务超时等数值项同一套审批卡
const DELIVERY = [
  ["默认签署链", "起草 → 项目经理复核 → 知识专家审阅 → 签署；签署人从团队表取，换人后未签文件由新签署人重新确认", false],
  ["公司级角色模板", "项目经理 · 顾问 · 技术顾问 · 签署人；项目内在 交付设置 › 团队与转交 维护", false],
  ["质量门", "签署前必过；勉强的段落只提示，不能写的段落要写理由", false],
  ["资质边界", "只出差距分析、符合性初判、整改建议", true],
  ["严格保护", "资料不出客户现场，只收客户书面同意后的去标识摘要卡", true],
  ["节点编号", "顾问界面不显示；导出件、审计、依据清单保留", false],
];

const SIGN_CHAIN = ["起草", "项目经理复核", "知识专家审阅", "签署"];

const DELIVERY_NOTES = {
  "delivery.task_timeout.remind_workdays": "确认卡、知识待办、萃取题未处理满这些工作日标“已提醒”",
  "delivery.task_timeout.escalate_days": "未处理满这些天升级项目经理 / 业务负责人；须大于提醒工作日数",
  "delivery.chase_interval_days": "催收函发出后这些天内不再自动拟下一封",
  "delivery.onsite_daily_max": "访谈日程自动排时每天最多排这些场，日程冲突检查含客户排期上限",
  "delivery.material_lead_workdays": "材料截止 = 会议日 − 这些工作日，随会议级联",
  "delivery.delay_warn.deviation_pct": "计划偏差超过这个比例在驾驶舱预警",
  "delivery.delay_warn.meeting_shift_days": "任一会议推后超过这些天在驾驶舱预警",
  "delivery.expert_sample.rate_pct": "标准深度交付件签署后按这个比例抽给知识专家事后审阅，发现问题进质量事件台账；调小是敏感项",
  ...Object.fromEntries(["进度", "范围", "证据", "客户", "投入"].flatMap((a) => [
    [`delivery.health.${a}.yellow`, `项目健康“${a}”灯：达到即黄；须小于红灯起点`],
    [`delivery.health.${a}.red`, `项目健康“${a}”灯：达到即红`]])),
};

function DeliveryNumbers({ items, propose, onDone }) {
  const [drafts, setDrafts] = useState({});
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const { values, errors } = changedValues(items, drafts);
  const n = Object.keys(values).length;
  const bad = errors[0] || (!n ? "没有改动" : !reason.trim() ? "必须填写理由" : "");
  async function save() {
    setBusy(true);
    setMsg("");
    try {
      await api.proposeRules(reason.trim(), values);
      setMsg(`已提交 ${n} 项改动，已生成一张负责人审批卡，批准前旧值继续生效`);
      setDrafts({});
      setReason("");
      await onDone();
    } catch (e) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  }
  if (!items.length) return null;
  return (
    <section className="pnl pad mt8" aria-label="交付规则数值项">
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>项</th><th>值</th><th>说明</th>{propose && <th>改为</th>}</tr></thead>
        <tbody>
          {items.map((it) => (
            <tr key={it.key}>
              <td>{it.label}</td>
              <td><b className="mono">{show(it.value)}</b>
                <span className="sub"> · {it.since ? `自 ${it.since} 起` : `缺省 ${show(it.default)}`}</span></td>
              <td className="sub">{DELIVERY_NOTES[it.key] || ""}</td>
              {propose && <td><input className="inp mono w-90" aria-label={it.label} value={drafts[it.key] ?? ""}
                onChange={(e) => setDrafts({ ...drafts, [it.key]: e.target.value })} /></td>}
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      {propose && (
        <div className="row g6 wrap mt8">
          <input className="inp f1" aria-label="交付规则改动理由" placeholder="理由（必填，进审计只记长度和哈希）"
            maxLength={REASON_MAX} value={reason} onChange={(e) => setReason(e.target.value)} />
          <button type="button" className="u-btn sm" disabled={busy || !!bad} title={bad} onClick={save}>提交交付规则审批</button>
        </div>
      )}
      {msg && <div className="note-amber" role="status">{msg}</div>}
    </section>
  );
}

function Delivery({ view, onDone }) {
  const ret = (view?.items || []).find((i) => i.key === "retention.default_months");
  const numbers = (view?.items || []).filter((i) => i.group === "delivery" && i.key !== "retention.default_months"
    && !i.key.startsWith("review_tier."));
  const [draft, setDraft] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const propose = !!view?.can_propose && !!ret;
  const n = Number(draft.trim());
  const bad = !draft.trim() ? "没有改动" : !Number.isInteger(n) || n < 0 || n > 24 ? "保留期取 0～24 个月的整数"
    : n === ret?.value ? "与现值相同" : !reason.trim() ? "必须填写理由" : "";
  async function save() {
    setBusy(true);
    setMsg("");
    try {
      await api.proposeRules(reason.trim(), { [ret.key]: n });
      setMsg(`已提交，${n < ret.value ? "缩短保留期是敏感项，" : ""}已生成一张负责人审批卡，批准前旧值继续生效`);
      setDraft("");
      setReason("");
      await onDone();
    } catch (e) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
    <section className="pnl pad hero mb8" aria-label="默认签署链">
      <div className="f1"><StepChain label="默认签署链" steps={SIGN_CHAIN.map((label) => ({ label, state: "d" }))} /></div>
      <div><div className="cap">默认签署链</div><p className="sub mt6">签署人从团队表取；签署人换人后，未签文件由新签署人重新确认。</p></div>
    </section>
    <section className="pnl pad" aria-label="交付规则">
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>规则</th><th>当前</th><th></th></tr></thead>
        <tbody>
          {ret && (
            <tr>
              <td>保留期</td>
              <td>验收后 <b className="mono">{show(ret.value)}</b> 个月删除或返还客户资料（按告知模板；合同要点卡另有约定的按合同）
                <span className="sub"> · {ret.since ? `自 ${ret.since} 起` : `缺省 ${show(ret.default)} 个月`}</span></td>
              <td><StatusChip tone="warn">缩短为敏感项 · 负责人审批卡</StatusChip></td>
            </tr>
          )}
          {DELIVERY.map(([k, v, sens]) => (
            <tr key={k}><td>{k}</td><td>{v}</td><td>{sens && <StatusChip tone="warn">敏感 · 负责人审批卡</StatusChip>}</td></tr>
          ))}
        </tbody>
      </table>
      </div>
      {propose && (
        <div className="mt8">
          <div className="row g6 wrap">
            <input className="inp mono w-90" aria-label="默认保留期改为（月）" placeholder="月数"
              value={draft} onChange={(e) => setDraft(e.target.value)} />
            <input className="inp f1" aria-label="保留期改动理由" placeholder="理由（必填，进审计只记长度和哈希）"
              maxLength={REASON_MAX} value={reason} onChange={(e) => setReason(e.target.value)} />
            <button type="button" className="u-btn sm" disabled={busy || !!bad} title={bad} onClick={save}>提交审批</button>
          </div>
          <div className="sub mt6">保留期是对客户的承诺：缩短须业务负责人批准，批准后只对新立项的项目生效，已立项的不变。</div>
        </div>
      )}
      {msg && <div className="note-amber" role="status">{msg}</div>}
      <DeliveryNumbers items={numbers} propose={!!view?.can_propose} onDone={onDone} />
      <TierDefaults view={view} onDone={onDone} />
    </section>
    </>
  );
}

// #1523 A224：审阅分级默认表（交付件类型 → 签 / 审 / 看 / 免），同一套审批卡；降级为敏感项。没设 = 按产品配置
const TIER_RANK = { exempt: 0, glance: 1, review: 2, sign: 3 };
const TIER_NAME = { sign: "签", review: "审", glance: "看", exempt: "免" };
function TierDefaults({ view, onDone }) {
  const tiers = (view?.items || []).filter((i) => i.key.startsWith("review_tier."));
  const [drafts, setDrafts] = useState({});
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  if (!tiers.length) return null;
  const propose = !!view?.can_propose;
  const name = (it) => it.label.replace(/^审阅分级 · /, "");
  const values = Object.fromEntries(tiers.filter((it) => it.key in drafts && (drafts[it.key] || null) !== it.value)
    .map((it) => [it.key, drafts[it.key] || null]));
  const lower = tiers.some((it) => it.key in values && values[it.key] && it.value
    && TIER_RANK[values[it.key]] < TIER_RANK[it.value]);
  const bad = !Object.keys(values).length ? "没有改动" : !reason.trim() ? "必须填写理由" : "";
  async function save() {
    setBusy(true);
    setMsg("");
    try {
      await api.proposeRules(reason.trim(), values);
      setMsg(`已提交，${lower ? "含降级（敏感项），" : ""}已生成一张负责人审批卡，批准前旧值继续生效`);
      setDrafts({});
      setReason("");
      await onDone();
    } catch (e) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="mt8" aria-label="审阅分级默认表">
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>交付件</th><th>审阅分级</th><th></th></tr></thead>
        <tbody>
          {tiers.map((it) => (
            <tr key={it.key}>
              <td>{name(it)}</td>
              <td>{propose ? (
                <select className="inp" aria-label={`${name(it)}审阅分级`} value={drafts[it.key] ?? (it.value || "")}
                  onChange={(e) => setDrafts({ ...drafts, [it.key]: e.target.value })}>
                  <option value="">按产品配置</option>
                  {(it.options || []).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              ) : <b>{it.value ? TIER_NAME[it.value] : "按产品配置"}</b>}
                {it.since && <span className="sub"> · 自 {it.since} 起</span>}</td>
              <td>{it.key in values && lower && values[it.key] && it.value && TIER_RANK[values[it.key]] < TIER_RANK[it.value]
                && <StatusChip tone="warn">降级为敏感项</StatusChip>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      <div className="sub mt6">签：进签署链；审：只看与基线不同的段和 Agent 标出项，与基线一致的一键通过；看：用前过目；免：程序生成，异常才出卡。项目只能升级不能降级，Agent 自检不过自动升一级。</div>
      {propose && (
        <div className="row g6 wrap mt6">
          <input className="inp f1" aria-label="审阅分级改动理由" placeholder="理由（必填，进审计只记长度和哈希）"
            maxLength={REASON_MAX} value={reason} onChange={(e) => setReason(e.target.value)} />
          <button type="button" className="u-btn sm" disabled={busy || !!bad} title={bad} onClick={save}>提交分级审批</button>
        </div>
      )}
      {msg && <div className="note-amber" role="status">{msg}</div>}
    </div>
  );
}

// X21：可写率默认组合（产品 × 行业 × 地域），业务负责人设定；其他角色只看
function WritableDefault({ view, onDone }) {
  const meta = useKbMeta();
  const [products, setProducts] = useState([]);
  const cur = view.writable_default || {};
  const [combo, setCombo] = useState({ product: cur.product || "", industry: cur.industry || "", region: cur.region || "" });
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const edit = !!view.can_set_default;
  useEffect(() => { if (edit) api.catalogProducts().then(setProducts).catch(() => setProducts([])); }, [edit]);
  const text = `${cur.product || "全部产品"} × ${cur.industry || "近期涉及的行业"} × ${cur.region || "近期涉及的地域"}`;
  async function save() {
    setBusy(true);
    setMsg("");
    try {
      await api.setWritableDefault(reason.trim(), combo);
      setMsg("默认组合已生效，规则集升版本");
      setReason("");
      await onDone();
    } catch (e) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="pnl pad" aria-label="可写率默认组合">
      <h2 className="h2">可写率默认组合</h2>
      <div className="sub">健康总览首屏的可写率按这个组合计算；由业务负责人设定。当前：<b>{text}</b></div>
      {edit && (
        <>
          <div className="row g6 wrap mt8">
            <select className="inp" aria-label="默认产品" value={combo.product} onChange={(e) => setCombo({ ...combo, product: e.target.value })}>
              <option value="">全部产品</option>
              {products.map((p) => <option key={p.code} value={p.code}>{p.code} {p.name}</option>)}
            </select>
            <select className="inp" aria-label="默认行业" value={combo.industry} onChange={(e) => setCombo({ ...combo, industry: e.target.value })}>
              <option value="">近期涉及的行业</option>
              {(meta?.industries || []).map((i) => <option key={i} value={i}>{i}</option>)}
            </select>
            <input className="inp" aria-label="默认地域" placeholder="近期涉及的地域" maxLength={32} value={combo.region}
              onChange={(e) => setCombo({ ...combo, region: e.target.value })} />
          </div>
          <input className="inp mt6 w-full" aria-label="默认组合理由" placeholder="理由（必填）" maxLength={REASON_MAX} value={reason}
            onChange={(e) => setReason(e.target.value)} />
          <button type="button" className="u-btn sm mt6" disabled={busy || !reason.trim()}
            title={reason.trim() ? "" : "必须填写理由"} onClick={save}>设定默认组合</button>
        </>
      )}
      {msg && <div className="note-amber" role="status">{msg}</div>}
    </section>
  );
}

// #1150 D20：页签内嵌真实功能（上传、试导出、对比、审批），待审批版本给业务负责人出“公司模板审批”任务卡
function Template() {
  return (
    <div className="col g8">
      <div className="sub">Word 报告母版等公司模板由知识管理员维护，业务负责人审批后生效；项目经理只读。导出时显示“本次用模板”。</div>
      <CompanyTemplates />
    </div>
  );
}

// 知识规则固定项（60-v10 rules-kb；改动走红线流程，不在本页提议）
const KB_FIXED = [
  ["统计抽样", "缺陷上限 10%，置信 80%；评测退化整批回滚，不设候选观察期"],
  ["抽检分层", "依据原文由知识审核 Agent 抽检，拿不准转人工，10% 留专家校准；方法层、实践层人工抽检"],
  ["专家认可范围", "只认可公司做法、黄金样例、非公开来源基准数据"],
  ["专家容量", "每人每周 16 小时，超出转“排不上，需取舍”卡给业务负责人"],
  ["去标识抽检原件", "最长保留 7 天"],
  ["待挂载池", "60 天内匹配缺口自动挂"],
];

// 自动发布护栏：最近 20 个抽检样本的不通过率（%），超 10% 暂停该类自动发布。后端字段 guard_samples 未到时只画底线（后端字段 #2043）
function KbGuard({ samples }) {
  const xs = (samples || []).slice(-20).map((x) => ({ label: x.batch || x.label || "", value: x.fail_pct ?? x.value ?? 0 }));
  const over = xs.filter((x) => x.value > 10).length;
  return (
    <section className="pnl pad mb8" aria-label="自动发布护栏">
      <div className="row g6 wrap mb8"><h3 className="h2">自动发布护栏 · 最近 20 个样本</h3><span className="sub">不通过率超 10% 暂停该类自动发布</span></div>
      <MiniBars label="自动发布护栏不通过率" values={xs} line={10} unit="%" />
      <div className="sub mt6"><b>结论：</b>{!samples ? "待后端补护栏样本字段" : !xs.length ? "还没有抽检样本" : over ? `${over} 个样本超过暂停线，该类已暂停自动发布` : `近 ${xs.length} 个样本都在暂停线以下`}。</div>
    </section>
  );
}

// 规则集版本：已生效的 r# 依次排开，当前版标琥珀；回退走同一审批
function RulesetVersions({ view }) {
  const done = (view.history || []).filter((h) => h.status === "applied").map((h) => h.ruleset).reverse().slice(-5);
  const steps = [...new Set([view.file_version, ...done])].filter(Boolean).map((label) => ({ label, state: label === view.version ? "c" : "d" }));
  if (!steps.some((x) => x.label === view.version) && view.version) steps.push({ label: view.version, state: "c" });
  return (
    <section className="pnl pad mb8" aria-label="规则集版本">
      <div className="row g6 wrap mb8"><h3 className="h2">规则集版本</h3><span className="sub">回退走同一审批</span></div>
      <StepChain label="规则集版本" steps={steps} />
    </section>
  );
}

// 待审批：一行一项改动（提议 | 项 | 旧值 | 新值 | 理由 | 提议人）；知识管理员可新建提议，业务负责人在下方审批卡批
function Pending({ view, onNew }) {
  const rows = (view.pending || []).flatMap((p) => p.items.map((i, k) => ({ p, i, k })));
  const next = `r${(parseInt(String(view.version || "r0").replace(/\D/g, ""), 10) || 0) + 1}`;
  return (
    <section className="pnl pad mb8" aria-label="待审批">
      <div className="row g6 wrap mb8"><h3 className="h2">待审批</h3><span className="sp" />
        {onNew && <button type="button" className="u-btn sm" onClick={onNew}>新建提议</button>}</div>
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>提议</th><th>项</th><th>旧值</th><th>新值</th><th>理由</th><th>提议人</th></tr></thead>
        <tbody>
          {rows.map(({ p, i, k }) => (
            <tr key={`${p.id}-${k}`}><td className="mono">{k === 0 ? next : ""}</td><td>{i.label}</td><td className="mono">{show(i.old_value)}</td>
              <td className="mono">{i.value === null ? "恢复文件值" : show(i.value)}</td><td>{k === 0 ? p.reason : ""}</td><td>{k === 0 ? p.requested_by : ""}</td></tr>
          ))}
          {!rows.length && <tr><td colSpan={6} className="sub">没有待审批的提议</td></tr>}
        </tbody>
      </table>
      </div>
      <div className="sub mt6">每次改动填理由进审计，只记项名、新旧值、版本、理由哈希、操作人；批准前旧值生效。</div>
    </section>
  );
}

const TABS = [["prod", "产品与模块配置"], ["dlv", "交付规则"], ["kb", "知识规则"], ["tpl", "公司模板"], ["ver", "版本与审批"]];
const MODE = { approve: ["审批", "info"], propose: ["提议", "info"], readonly: ["只读", "muted"] };
// issue 2621：演示页签下是“只读”锁条；知识管理员 / 业务负责人另有提议 / 审批，锁条写明
const MODE_NOTE = { approve: " · 知识管理员提议，你审批后生效", propose: " · 改值写理由提交审批，批准前旧值生效", readonly: " · 知识管理员提议、业务负责人审批" };

export default function SettingsRules() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const focus = params.get("approval") || "";
  const tab = TABS.some(([k]) => k === params.get("tab")) ? params.get("tab") : focus ? "ver" : "kb";
  const [view, setView] = useState(null);
  const [denied, setDenied] = useState(false);
  const [drafts, setDrafts] = useState({});
  const [reason, setReason] = useState("");
  const [rbReason, setRbReason] = useState("");
  const [rollbackTo, setRollbackTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(() => api.settingsRules().then((v) => { setError(""); setView(v); }).catch((e) => {
    if (e.status === 403) setDenied(true);
    else setError(e.message || "failed");
  }), []);
  useEffect(() => { load(); }, [load]);

  if (denied) {
    return <NoPermission title="只有项目经理（只读）、知识管理员、业务负责人能使用这个页面" />;
  }
  const items = (view?.items || []).filter((i) => i.group !== "delivery");
  const propose = !!view?.can_propose;
  const { values, errors } = changedValues(items, drafts);
  const n = Object.keys(values).length;
  const why = reason.trim();
  const blocker = errors[0] || (!n ? "没有改动" : !why ? "必须填写理由" : "");

  async function submit(fn, ok) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
      setNotice(`${ok}，已生成一张负责人审批卡，批准前旧值继续生效`);
      setDrafts({});
      setReason("");
      setRbReason("");
      setRollbackTo("");
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  const applied = (view?.history || []).filter((h) => h.status === "applied");
  const mode = MODE[view?.mode];

  const kb = view && (
    <>
      <KbGuard samples={view.guard_samples} />
      <section className="pnl pad mb8" aria-label="知识规则固定项">
        <div className="tbl-wrap">
        <table className="tbl">
          <thead><tr><th>项</th><th>值</th></tr></thead>
          <tbody>{KB_FIXED.map(([k, v]) => <tr key={k}><td>{k}</td><td>{v}</td></tr>)}</tbody>
        </table>
        </div>
      </section>
      {/* issue 2621（v10.2 普查）：演示 rules-kb 只有护栏图 + 固定项表；规则项现值、文件值和改值提议是实际功能，折叠保留 */}
      <details className="pnl pad" aria-label="规则项">
        <summary className="sub">规则项现值与改值{propose ? "（提议）" : ""} · 改值须写理由、升版本、负责人审批，批准前旧值继续生效</summary>
        <div className="tbl-wrap">
        <table className="tbl">
          <thead><tr><th>名称</th><th>现值</th><th>文件值</th><th>版本</th>{propose && <th>改为</th>}</tr></thead>
          <tbody>
            {items.map((it) => (
              <tr key={it.key}>
                <td>{it.label}</td>
                <td className="mono">{show(it.value)}</td>
                <td className="mono">{show(it.default)}</td>
                <td className="sub">{it.since ? `自 ${it.since} 起` : `文件 ${view.file_version}`}</td>
                {propose && <td><input className="inp mono w-90" aria-label={it.label} value={drafts[it.key] ?? ""}
                  onChange={(e) => setDrafts({ ...drafts, [it.key]: e.target.value })} /></td>}
              </tr>
            ))}
          </tbody>
        </table>
        </div>
        {propose && (
          <>
            <label className="sub" htmlFor="rules-reason">改动理由（必填，进审计只记长度和哈希）</label>
            <textarea id="rules-reason" className="inp" rows={2} maxLength={REASON_MAX} value={reason}
              onChange={(e) => setReason(e.target.value)} />
            <div className="row g6">
              <button type="button" className="u-btn" disabled={busy || !!blocker} title={blocker}
                onClick={() => submit(() => api.proposeRules(why, values), `已提交 ${n} 项改动`)}>提交审批</button>
              {blocker && n > 0 && <span className="sub">{blocker}</span>}
            </div>
          </>
        )}
      </details>
      <WritableDefault key={JSON.stringify(view.writable_default)} view={view} onDone={load} />
    </>
  );

  const ver = view && (
    <>
      {/* issue 2188（总成 6.0 第 1 条）：待你处理在上，待审候选表放首屏，规则集版本降到后面 */}
      <KbPending page="ver" />
      <TemplateCandidates />
      <RulesetVersions view={view} />
      <Pending view={view}
        onNew={propose ? () => { const q = new URLSearchParams(params); q.set("tab", "kb"); setParams(q); } : null} />
      {view.can_approve && <ApprovalCards me={user?.username || ""} focus={focus} onDone={load}
        next={`r${(parseInt(String(view.version || "r0").replace(/\D/g, ""), 10) || 0) + 1}`} />}
      <TemplatePacks part="versions" />
      {/* issue 2621：演示 rules-ver 的“规则集版本”步骤图已在上方；逐版改动明细与回退提议是实际功能，折叠保留 */}
      <details className="pnl pad" aria-label="版本历史">
        <summary className="h2">版本历史与回退</summary>
        {view.history.length === 0 && <div className="sub">还没有页面改动，规则取文件值（{view.file_version}）</div>}
        <ul className="lst">
          {view.history.map((h) => (
            <li key={h.id} className="sb">
              <div className="row g6">
                <StatusChip tone={h.status === "applied" ? "ok" : "muted"}>{h.status === "applied" ? h.ruleset : "已驳回"}</StatusChip>
                {h.rollback_to !== null && <span className="sub">回退</span>}
              </div>
              <Changes items={h.items} />
              <span className="sub">{h.requested_by} 提 · {h.decided_by} 批 · 理由：{h.reason}</span>
            </li>
          ))}
        </ul>
        {propose && applied.length > 0 && (
          <div className="row g6 wrap">
            <select className="inp" aria-label="回退到" value={rollbackTo} onChange={(e) => setRollbackTo(e.target.value)}>
              <option value="">回退到……</option>
              {applied.map((h) => <option key={h.id} value={h.id}>{h.ruleset} 生效后</option>)}
              <option value="0">文件值（{view.file_version}）</option>
            </select>
            <input className="inp" aria-label="回退理由" placeholder="回退理由（必填）" maxLength={REASON_MAX} value={rbReason}
              onChange={(e) => setRbReason(e.target.value)} />
            <button type="button" className="u-btn sm" disabled={busy || rollbackTo === "" || !rbReason.trim()}
              title={!rbReason.trim() ? "回退须填写理由" : ""}
              onClick={() => submit(() => api.rollbackRules(rbReason.trim(), Number(rollbackTo)), "已提交回退")}>提交回退审批</button>
          </div>
        )}
        <div className="sub mt6">改动写理由、升版本；一次提议只出一张负责人审批卡，批准前旧值继续生效；趋势线在生效当天打“口径变更”标记。</div>
      </details>
    </>
  );

  const pending = !view && !denied;
  const body = pending
    ? (error ? <LoadFail what="规则与阈值" onRetry={() => { setError(""); load(); }} /> : <Loading />)
    : { prod: <Products propose={!!view?.can_propose} />, dlv: <Delivery view={view} onDone={load} />, kb, tpl: <Template />, ver }[tab];
  return (
    <>
      <PageHeader cap="账户区 · 知识管理员、业务负责人、项目经理" title={tab === "tpl" ? "公司模板库" : "规则与阈值"}>
        {view && <span className="u-chip" aria-label="规则集">规则集 {view.version}</span>}
      </PageHeader>
      {error && view && <div className="err" role="alert">{error}</div>}
      {notice && <div className="note-amber" role="status">{notice}</div>}
      <div className="u-tabs mb12" role="tablist" aria-label="规则与阈值">
        {TABS.map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "on" : undefined}
            onClick={() => { const q = new URLSearchParams(params); q.set("tab", k); setParams(q); }}>{label}{k === "ver" && view?.pending?.length ? ` ${view.pending.length}` : ""}</button>
        ))}
      </div>
      {mode && <div className="sub mb8" role="note" aria-label="本页权限"><Icon name="lock" /> {mode[0]}{MODE_NOTE[view.mode] || ""}</div>}
      {body}
    </>
  );
}
