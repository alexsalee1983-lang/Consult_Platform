// #1146：中期汇报 / 方案评审 / 结项汇报三个材料页（54-v4 n3-slides / n4-slides / n5-slides）。复用启动会材料页的模式：
// 从上游交付件生成 → 内部评审签字（在交付件页）→ 导出。后端全用已有接口，不新增：中期汇报 PPT 由差距分析报告抽页（A113），
// 评审 PPT 由目标方案 + 路线图抽页（A115），待决取舍点取关键方向里未定的（A129），结项汇报走 A118（起草不落库，人核后写入）。
// #1231：中期汇报 / 方案评审的预判问答走 slides-qa（Agent 起草、不落库、会前自用）。
// issue 1361（54-v4 f-m3-pre）：页结构（中期汇报分管理层版 / 部门版）、汇报对象（启动会会后确认值）、
// 会前检查（复用导出前自动检查，客户版）、附件（事实清单客户版、发现表计数）。
import { lazy, Suspense, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { api } from "../api.js";
import { delivName } from "../delivNames.js";
import { Loading, ProjectLoading } from "./common.jsx";
import { EmptyState, StatusChip } from "./kit.jsx";
import RelLink from "./RelLink.jsx";
import { AgentButton } from "./ModelDown.jsx";
import { useDraftBasis } from "./draftBasis.js";
// issue 1898：预判问答按所属交付件判依据齐（启动会材料 / 中期汇报取差距报告 / 方案评审取目标方案 / 结项汇报）
const QA_DELIV = { kickoff: "D1", midterm: "D4", review: "D5", closing: "D8" };
import { delivTo } from "../cockpit/navTree.js";
import Workbench from "./Workbench.jsx";
import { BENCHES, benchTabs } from "../bench/benches.js";
import { useFinal } from "../bench/useFinal.js";
import PlanRoadmap from "./PlanRoadmap.jsx";
import PolicyPack from "./PolicyPack.jsx";
import ClientFileBench from "./ClientFileBench.jsx";
import { useReviewDeck } from "./useReviewDeck.js";
import MidBasis from "./MidBasis.jsx";
import { DelivRing } from "./StepHero.jsx";
import { NeedLinks } from "./V10Tail.jsx";   // issue 2035

// A244：取舍卡体量大，按需加载，免得主包超 G12 预算
const Tradeoffs = lazy(() => import("./Tradeoffs.jsx"));
const ReviewDeck = lazy(() => import("./ReviewDeck.jsx"));   // A246 同理

export const SLIDES = {
  "n3-slides": {
    title: "中期汇报材料", bench: "mid", from: "D4", ppt: "midtermPpt", label: "生成中期汇报 PPT", stage: "midterm", attach: true,
    desc: "从差距分析报告抽页生成；内部评审（会前 3 个工作日）签字后导出投屏",
    versions: {
      mgmt: ["管理层版", [["封面", "自动填"], ["调研开展情况", "取发现表计数"], ["总体结论", "取差距分析报告第 1 章"],
        ["差距热力图", "取发现表"], ["前 5 项风险", "取发现表高风险项"], ["分领域差距", "各域计数一页"],
        ["请您确认", "取待确认发现"], ["下一步", "固定文本"]]],
      dept: ["部门版", [["封面", "自动填"], ["调研开展情况", "取发现表计数"], ["总体结论", "取差距分析报告第 1 章"],
        ["差距热力图", "取发现表"], ["前 5 项风险", "取发现表高风险项"], ["分领域差距", "逐能力域展开，每域一页起"],
        ["请您确认", "取待确认发现"], ["下一步", "固定文本"]]],
    },
  },
  "n4-slides": {
    title: "方案评审材料", bench: "plan", from: "D5", ppt: "exportPlanReview", label: "生成评审 PPT", points: true, stage: "review",
    desc: "上会评的是目标方案 + 路线图 + 待客户决定的取舍点；制度包不上会逐条评，走批注",
    outline: [["封面", "自动填"], ["目标蓝图", "取目标方案第 1 章"], ["实施路线图", "取路线图"], ["项目包", "取四要素与追溯的差距发现"],
      ["待您决定的取舍点", "取关键方向里未定的"], ["请您评审", "固定文本"]],
  },
  "n5-slides": {
    title: "结项汇报材料", bench: "close", from: "D8", closing: true, label: "导出结项汇报 PPT",
    desc: "从客户确认版差距分析与定稿方案取要点；Agent 起草结论与预判问答，你核过后写入，内部评审签字后导出",
    outline: [["封面", "自动填"], ["结论", "你核过的结论，先行"], ["差距分析要点", "取差距分析报告客户确认版"],
      ["方案与路线图要点", "取定稿方案"], ["备用页：预判问答", "取预判问答页签"]],
  },
};

const deliv = delivTo;   // #1236：交付件工作台在所属工序页

// issue 1373（54-v4 n1-mat / n3-slides 的“工作台”页签）：在线编辑留痕、导入离线修改、导入客户批注、导出自动登记都在交付件统一工作台，这里给入口
export function WbEntry({ code, dcode, what }) {
  return (
    <section className="pnl pad" aria-label="工作台入口">
      <div className="sub">{what}的在线编辑（留痕）、导入离线修改、导入客户批注、导出（自动登记）都在{delivName(dcode)}的统一工作台里。</div>
      <RelLink to={delivTo(code, dcode)}>打开工作台 · {delivName(dcode)}</RelLink>
    </section>
  );
}

// #1231（54-v4 n3/n4/n5-slides）：不再有旧页头和页面结构清单。
// issue 1528 第 7 条：换成工作台外壳，页签按 v7 中期 / 方案 / 结项材料（一页签一份文件）；旧“材料”搬进 PPT 页签，
// 旧“工作台”入口并到 PPT 页签末尾，进页默认停在 PPT 页签；导出编辑 = 生成 PPT，定稿去来源交付件签字（定稿链从团队表取）。
const base = (code) => `/project/${encodeURIComponent(code)}`;
function GoCard({ label, text, to, link }) {
  return (
    <section className="pnl pad" aria-label={label}>
      <div className="sub">{text}</div>
      <RelLink to={to}>{link}</RelLink>
    </section>
  );
}

export default function SlidesPage({ code, seg }) {
  const c = SLIDES[seg];
  const navigate = useNavigate();
  const [msg, setMsg] = useState("");
  const fin = useFinal(code, c?.from || "");   // issue 1606：定稿按审阅分级
  const [busy, setBusy] = useState(false);
  const [ver, setVer] = useState("mgmt");
  const [members, setMembers] = useState([]);
  const [gone, setGone] = useState(null);   // issue 1952：项目 404（不存在或非成员）走统一出口，不画整页框架
  const [sp] = useSearchParams();
  const at = sp.get("tab") || "ppt";               // A244：决策卡“预判问答”入口直达本工作台预判问答页签
  const deck = useReviewDeck(code, c.bench === "plan");   // A246：评审 PPT 工作台（目录、来源、批注交给外壳）
  useEffect(() => {
    setGone(null);   // issue 1957：切项目时重置 404 状态
    Promise.resolve().then(() => api.members(code)).then((m) => setMembers(Array.isArray(m) ? m : [])).catch((e) => { if (e?.status === 404) setGone(e); setMembers([]); });
  }, [code]);
  const run = async (fn, ok = "") => {
    setBusy(true);
    setMsg("");
    try { await fn(); if (ok) setMsg(ok); } catch (e) { setMsg(e.message || "操作失败"); } finally { setBusy(false); }
  };
  const exportPpt = () => run(() => (c.closing ? api.exportPpt(code, c.from) : c.versions ? api[c.ppt](code, ver) : api[c.ppt](code)));
  const outline = c.versions ? c.versions[ver][1] : c.outline;
  const b = base(code);

  const mat = (
    <div className="grid-main">
      <div className="desk">
        <section className="pnl pad" aria-label="页结构">
          {c.versions && (
            <div className="row" aria-label="汇报版本">
              {Object.entries(c.versions).map(([k, [name]]) => (
                <button key={k} type="button" className={`u-btn sm${ver === k ? " on" : ""}`} aria-pressed={ver === k} onClick={() => setVer(k)}>{name}</button>
              ))}
            </div>
          )}
          {!c.closing && <Audience code={code} />}
          <div className="tbl-wrap">
            <table className="tbl">
              <thead><tr><th>页</th><th>内容</th><th>取数来源</th></tr></thead>
              <tbody>{outline.map(([t, src], i) => <tr key={t}><td>{i + 1}</td><td>{t}</td><td className="sub">{src}</td></tr>)}</tbody>
            </table>
          </div>
        </section>
        {c.points && <ReviewPoints code={code} />}
        <div className="sub">本材料为差距分析与整改建议，不构成测评或认证结论。</div>
      </div>
      <aside className="pnl pad" aria-label="生成与评审">
        <div className="cap">生成 → 内部评审 → 导出</div>
        <div className="sub">{c.desc}</div>
        <div className="sub">内容来源：{delivName(c.from)}{c.from === "D5" ? "、实施路线图" : ""}。改内容在来源交付件里改，材料重新生成即同步。</div>
        <button type="button" className="u-btn pri" disabled={busy} onClick={exportPpt}>{c.label}</button>
        <RelLink to={deliv(code, c.from)}>{delivName(c.from)} · 内部评审与签字</RelLink>
        <PreCheck code={code} dcode={c.from} />
        {c.attach && <Attachments code={code} />}
      </aside>
    </div>
  );
  // 结项汇报：起草与预判问答共用一份草稿，两个页签都把 ClosingDraft 放在同一位置，切页签不丢草稿
  const closing = (t, rest = null) => <div className="desk"><ClosingDraft code={code} busy={busy} run={run} tab={t} />{rest}</div>;
  const render = (k) => {
    if (k === "ppt" && c.bench === "plan") return <div className="desk"><Suspense fallback={<Loading />}><ReviewDeck code={code} deck={deck} /></Suspense>{mat}<WbEntry code={code} dcode={c.from} what={c.title} /></div>;
    if (k === "ppt") return c.closing ? closing("mat", <><PageOps onMsg={setMsg} />{mat}<WbEntry code={code} dcode={c.from} what={c.title} /></>)
      : <div className="desk">{mat}<WbEntry code={code} dcode={c.from} what={c.title} /></div>;
    if (k === "qa") return c.closing ? closing("qa") : (
      <div className="desk">
        {sp.get("card") && <div className="sub" role="note">从取舍决策卡 #{sp.get("card")} 进入：方案会前过一遍与这一项相关的问答。</div>}
        <SlidesQa code={code} stage={c.stage} title={c.title} card={sp.get("card")} />
      </div>
    );
    if (k === "facts") return <GoCard label="事实清单" text="事实清单在“中期材料 › 事实清单”逐条核对，来源只写到部门。" to={`${b}/n3-report?part=facts`} link="中期材料 › 事实清单" />;
    if (k === "facts_confirm") return <GoCard label="事实确认表" text="客户版事实确认表从事实清单导出，客户回填后导入刷新。" to={`${b}/n3-report?part=facts`} link="中期材料 › 事实清单（导出客户版）" />;
    if (k === "report") return <WbEntry code={code} dcode="D4" what="差距报告" />;
    if (k === "tradeoff") return <div className="desk"><Suspense fallback={<Loading />}><Tradeoffs code={code} qaTo={(id) => `${b}/n4-plan?part=slides&tab=qa&card=${id}`} /></Suspense><RelLink to={`${b}/n4-plan`}>方案与制度 · 关键方向</RelLink></div>;
    if (k === "target") return <WbEntry code={code} dcode="D5" what="目标方案" />;
    if (k === "roadmap") return <PlanRoadmap code={code} />;
    if (k === "policy") return <PolicyPack code={code} />;
    if (k === "list") return <GoCard label="交付件清单" text="本项目全部交付件的状态、版本与外发登记在交付管理里看。" to={`${b}/docs`} link="交付管理 › 交付件" />;
    if (k === "accept") return (
      <div className="desk">
        <ClientFileBench code={code} kind="acceptance" title="验收单" exportLabel="导出验收单" onExport={() => api.acceptanceExport(code)} />
        <RelLink to={`${b}/n5-close?tab=accept`}>收尾 · 验收对照</RelLink>
      </div>
    );
    return null;
  };

  if (gone) return <ProjectLoading code={code} error={gone} />;
  return (
    <section className="desk" aria-label={c.title}>
      {msg && <div className="sub" role="status">{msg}</div>}
      {c.closing && <NeedLinks code={code} items={[["方案会回流", "n4-meet"], ["制度包定稿", "n4-plan"]]} />}{/* issue 2035：60-v10 页头前置按钮 */}
      {c.closing && <DelivRing code={code} />}{/* issue 2008：交付件清单环与验收单模板（60-v10 p59-close-pack） */}
      <Workbench key={at} title={BENCHES[c.bench].title} tabs={benchTabs(c.bench, render, c.bench === "plan" ? { ppt: deck.extra } : {})} at={at} reopen="version"
        members={members} drafter="Agent" changeTo={`${b}/change`} guide={{ text: c.desc }}
        level={fin.level} pending={fin.pending} sections={fin.sections} bulkPassable={fin.bulkPassable} onPass={fin.onPass} selfCheck={fin.selfCheck}
        onBatchPass={fin.bulkPassable ? fin.onBatchPass : undefined} projectCode={code}
        onExport={busy ? undefined : exportPpt} onFinal={() => run(async () => { await fin.finalize(); navigate(deliv(code, c.from)); })}
        basisExtra={c.bench === "mid" ? <MidBasis code={code} /> : null} />
    </section>
  );
}

// issue 2035（60-v10 p59-close-pack 幻灯编辑条）：增页 / 删页 / 上移 / 改图表数据。结项 PPT 按大纲从来源交付件生成，
// 逐页改动在结项汇报草稿（结论、预判问答）和来源交付件里做，重新生成即同步；这里只说明去处，不另存一份页面数据
const PAGE_OPS = [["增页", "增页：在下面的结项汇报草稿里加一段结论或备用页，重新生成 PPT 即多一页"], ["删页", "删页：删掉草稿里对应的段落后重新生成；固定页（封面、结论）不可删"],
  ["上移", "上移：大纲顺序由公司母版定；草稿内的结论条目可调整先后，重新生成后生效"], ["改图表数据", "改图表数据：图表取自来源交付件（差距分析报告、定稿方案），在来源里改后重新生成"]];
function PageOps({ onMsg }) {
  return (
    <div className="row g8 wrap mb8" aria-label="幻灯逐页">
      {PAGE_OPS.map(([t, m]) => <button key={t} type="button" className="u-btn sm" onClick={() => onMsg(m)}>{t}</button>)}
    </div>
  );
}

// 汇报对象：启动会回流里已确认的 C 类汇报对象（与结项汇报同一份候选）
function Audience({ code }) {
  const [who, setWho] = useState(null);
  useEffect(() => {
    api.closingReport(code).then((x) => setWho(x.audience_candidates?.[0]?.value || "")).catch(() => setWho(""));
  }, [code]);
  if (who === null) return null;
  return <div className="sub">汇报对象：{who ? `${who}（启动会会后确认）` : "启动会回流确认“高层汇报对象”后自动带出"}</div>;
}

// 会前检查：复用导出前自动检查（客户版，同一套对外硬规则）；不适用的不放
const LEVEL = { ok: ["通过", "ok"], warn: ["提示", "warn"], block: ["不能导出", "danger"] };
function PreCheck({ code, dcode }) {
  const [v, setV] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    api.exportPrecheck(code, dcode, "client").then(setV).catch(() => setFailed(true));
  }, [code, dcode]);
  const items = (v?.items || []).filter((i) => LEVEL[i.level]);
  return (
    <section aria-label="会前检查">
      <div className="cap">会前检查</div>
      <div className="sub">导出时按对外硬规则自动拦截：不出现测评、认证结论，机密级内容不外发</div>
      {failed && <div className="sub">检查暂不可用，导出时仍会自动拦截</div>}
      {!v && !failed && <div className="sub">检查中…</div>}
      <ul className="lst">
        {items.map((i) => <li key={i.key}><StatusChip tone={LEVEL[i.level][1]}>{LEVEL[i.level][0]}</StatusChip> {i.name}：{i.detail}</li>)}
        <li>预读件导出：内部评审（会前 3 个工作日）签字后导出，自动外发登记</li>
      </ul>
    </section>
  );
}

// 附件：事实清单客户版与发现表随汇报材料附上（计数）
function Attachments({ code }) {
  const [n, setN] = useState({});
  useEffect(() => {
    api.surveyFacts(code).then((r) => setN((x) => ({ ...x, facts: (r || []).length }))).catch(() => setN((x) => ({ ...x, facts: false })));
    api.findingRows(code).then((r) => setN((x) => ({ ...x, findings: (r?.rows || []).length }))).catch(() => setN((x) => ({ ...x, findings: false })));
  }, [code]);
  // issue 1426：取数失败写“没取到”，不和 0 条混在一起
  const cnt = (k) => (n[k] === undefined ? "…" : n[k] === false ? "没取到" : `${n[k]} 条`);
  return (
    <section aria-label="附件">
      <div className="cap">附件</div>
      <ul className="lst">
        <li>事实清单客户版 · {cnt("facts")}</li>
        <li>发现表 · {cnt("findings")}</li>
      </ul>
    </section>
  );
}

// 预判问答（新手默认展开）：问一行、答（建议口径）一行，人改；草稿不落库，是汇报人的会前准备，不进客户材料
function QaList({ qa, setQa, max = 8, show = null }) {
  const set = (i, k, val) => setQa(qa.map((x, j) => (j === i ? { ...x, [k]: val } : x)));
  return (
    <div className="desk" aria-label="预判问答">
      {qa.map((x, i) => (show && !show.has(i) ? null :
        <details key={i} className="exp" open aria-label={`问答 ${i + 1}`}>
          <summary>问：{x.q || "（待填）"}</summary>
          <div className="row">
            <textarea aria-label={`问 ${i + 1}`} value={x.q} onChange={(e) => set(i, "q", e.target.value)} />
            <textarea aria-label={`答 ${i + 1}`} placeholder="答（建议口径）" value={x.a} onChange={(e) => set(i, "a", e.target.value)} />
            <button type="button" className="u-btn sm" onClick={() => setQa(qa.filter((_, j) => j !== i))}>删</button>
          </div>
        </details>
      ))}
      <div className="row">
        <button type="button" className="u-btn sm" disabled={qa.length >= max} onClick={() => setQa([...qa, { q: "", a: "" }])}>加一问</button>
      </div>
    </div>
  );
}

// issue 1816（AC-p59-plan-pack-08）：从取舍决策卡进来（card=N）问答筛本卡——问答不带卡号（一条挑战一条问答），
// 按卡标题与各选项做法的四字片段匹配问与答；没有相关的就显示全部并写明。可切“看全部”。
const grams = (t) => { const s = (t || "").replace(/[\s，。、；：“”（）()·,.;:]/g, ""); return s.length <= 4 ? (s ? [s] : []) : Array.from({ length: s.length - 3 }, (_, i) => s.slice(i, i + 4)); };
export function qaForCard(qa, card) {
  if (!card) return null;
  const keys = [card.title, ...(card.options || []).map((o) => o.text)].flatMap(grams);
  return new Set(qa.flatMap((x, i) => (keys.some((k) => `${x.q || ""}${x.a || ""}`.includes(k)) ? [i] : [])));
}

function useCard(code, id) {
  const [card, setCard] = useState(null);
  useEffect(() => {
    if (!id) return;
    api.tradeoffs(code).then((v) => setCard((v.questions || []).find((q) => String(q.id) === String(id)) || null)).catch(() => setCard(null));   // 可忽略：取不到卡就不筛，显示全部
  }, [code, id]);
  return card;
}

export function SlidesQa({ code, stage, title, card: cardId = null }) {
  const [qa, setQa] = useState(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [all, setAll] = useState(false);
  const card = useCard(code, cardId);
  const basis = useDraftBasis(code, QA_DELIV[stage]);
  const hit = qa && card ? qaForCard(qa, card) : null;
  const draft = async () => {
    setBusy(true);
    setNote("");
    try {
      const r = await api.slidesQa(code, stage);
      setQa(r.qa);
      if (r.demo || !r.qa.length) setNote("模型未接入或没有起草出问答，可以自己加。");
    } catch (e) { setNote(e.message || "起草失败"); } finally { setBusy(false); }
  };
  return (
    <section className="pnl pad" aria-label={`${title} · 预判问答`}>
      <div className="sub">按事实和口径敏感点起草，你改后会前自用；问答不进客户材料。</div>
      <AgentButton className="u-btn" disabled={busy} basis={basis} onClick={draft}>{qa ? "重新起草" : "Agent 起草预判问答"}</AgentButton>
      {note && <div className="sub" role="status">{note}</div>}
      {hit && (
        <div className="row g8" aria-label="本卡筛选">
          <span className="sub">{hit.size ? `与“${card.title}”相关 ${hit.size} 条 / 共 ${qa.length} 条` : `没有直接提到“${card.title}”的问答，显示全部 ${qa.length} 条`}</span>
          {hit.size > 0 && <button type="button" className="u-btn sm" aria-pressed={all} onClick={() => setAll(!all)}>{all ? "只看本卡" : "看全部"}</button>}
        </div>)}
      {qa && <QaList qa={qa} setQa={setQa} show={hit && hit.size && !all ? hit : null} />}
    </section>
  );
}

// 方案评审材料：关键方向里还没定的，就是“待您决定的取舍点”（评审 PPT 同一份数据）
function ReviewPoints({ code }) {
  const [v, setV] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => { api.tradeoffs(code).then(setV).catch((e) => setError(e.message || "加载失败")); }, [code]);
  if (!v) return <Loading error={error} />;
  const pending = (v.directions || []).filter((d) => d.state === "pending");
  return (
    <section className="pnl pad" aria-label="待您决定的取舍点">
      <div className="sb"><h2 className="h2">待您决定的取舍点</h2><StatusChip tone={pending.length ? "warn" : "ok"}>{pending.length} 个</StatusChip></div>
      {pending.length === 0 ? <div className="sub">关键方向都已定，评审会不需要客户现场取舍。</div> : (
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>方向</th><th>候选</th></tr></thead>
            <tbody>{pending.map((d) => <tr key={d.id}><td>方向 {d.no} {d.title}</td><td>{(d.candidates || []).join(" / ")}</td></tr>)}</tbody>
          </table>
        </div>
      )}
      <RelLink to={`/project/${encodeURIComponent(code)}/n4-plan`}>方案与制度 · 关键方向</RelLink>
    </section>
  );
}

// 结项汇报材料：汇报对象（启动会回流 C 类候选）、时长、回避话题 → Agent 起草 → 人改 → 写入
function ClosingDraft({ code, busy, run, tab }) {
  const [v, setV] = useState(null);
  const [error, setError] = useState("");
  const [audience, setAudience] = useState("");
  const [minutes, setMinutes] = useState(30);
  const [avoid, setAvoid] = useState("");
  const [d, setD] = useState(null);
  const basis = useDraftBasis(code, "D8");
  useEffect(() => {
    api.closingReport(code).then((x) => {
      setV(x);
      setMinutes(x.minutes || 30);
      setAudience(x.audience_candidates?.[0]?.value || "");
    }).catch((e) => setError(e.message || "加载失败"));
  }, [code]);
  if (!v) return <Loading error={error} />;
  const topics = avoid.split(/[，,、\n]/).map((x) => x.trim()).filter(Boolean);
  const base = { audience, minutes: Number(minutes) || 30, avoid: topics };
  const draft = () => run(async () => setD(await api.closingReportDraft(code, base)));
  const write = () => run(async () => {
    const r = await api.closingReportWrite(code, { ...base, conclusion: d.conclusion, qa: d.qa.filter((x) => x.q.trim()) });
    if (!r.written) throw new Error("内容与已写入的一致，没有改动");
  }, "已写入结项汇报，去内部评审签字后导出");
  const none = !v.counts?.gap && !v.counts?.plan;

  if (tab === "qa") {
    return (
      <section className="pnl pad" aria-label="结项汇报材料 · 预判问答">
        <div className="sub">与结论一起起草，核过后随结项汇报写入“备用页：预判问答”。</div>
        {d ? <QaList qa={d.qa} setQa={(qa) => setD({ ...d, qa })} /> : <EmptyState title="还没有起草">在“材料”页签填汇报对象、时长、回避话题后由 Agent 起草。</EmptyState>}
      </section>
    );
  }
  return (
    <section className="pnl pad" aria-label="起草结项汇报">
      <h2 className="h2">起草</h2>
      {(v.missing || []).length > 0 && (
        <ul className="lst">{v.missing.map((m) => <li key={m.code}><StatusChip tone="warn">未取</StatusChip> {delivName(m.code)}还没有签字定稿，要点暂不取</li>)}</ul>
      )}
      <div className="row">
        <label>汇报对象 <input list="closing-aud" value={audience} onChange={(e) => setAudience(e.target.value)} /></label>
        <datalist id="closing-aud">{(v.audience_candidates || []).map((a) => <option key={a.key} value={a.value}>{a.label}</option>)}</datalist>
        <label>时长（分钟） <input type="number" min={5} max={180} value={minutes} onChange={(e) => setMinutes(e.target.value)} /></label>
        <label>回避话题 <input placeholder="用顿号分隔，不进材料" value={avoid} onChange={(e) => setAvoid(e.target.value)} /></label>
      </div>
      {none ? <EmptyState title="还没有可取的要点">差距分析报告客户确认版签字或方案定稿签字后再起草。</EmptyState> : (
        <AgentButton className="u-btn" disabled={busy} basis={basis} onClick={draft}>{d ? "重新起草" : "Agent 起草结论与预判问答"}</AgentButton>
      )}
      {d && (
        <div className="desk mt8" aria-label="草稿">
          <div className="sub">约 {d.pages} 页；差距要点 {d.gap.length} 条、方案要点 {d.plan.length} 条、预判问答 {d.qa.length} 条（在“预判问答”页签改）{d.removed ? `；按回避话题剔除 ${d.removed} 条` : ""}</div>
          <label>结论（先行，一到三句）<textarea aria-label="结论" value={d.conclusion} onChange={(e) => setD({ ...d, conclusion: e.target.value })} /></label>
          <div className="row">
            <button type="button" className="u-btn pri" disabled={busy || !d.conclusion.trim()} onClick={write}>写入结项汇报</button>
          </div>
        </div>
      )}
    </section>
  );
}
