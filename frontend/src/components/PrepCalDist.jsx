// 六期 A242（总成 v3.5 5.13.2，示意 v10 `p59-survey-prep` 的 cal / dist 页签）：调研准备 › 日程、发放。
// 日程 = 原访谈日程（InterviewPlan schedule 面）搬来，版本读保存记录（rev、状态、发确认 / 客户确认时间）；
// 延期分三段：段内本页拖动，出段去 交付管理 › 计划，超合同去 变更。
// 发放 = 三渠道（邮件发问卷 / 现场访谈 / 现场观察）计数、发放表、部门卡，流水线折行，终点链到 现场调研 › 回收。
// 只读已有接口：部门与接口人读项目全景（sources），问卷读客户自评包（selfeval），访谈读保存的日程，观察读提纲“现场要看”。
// 平台不代发邮件，只出文件与通知文本。
// issue 1802（5.13.2 动作表）：渠道“邮件发问卷”筛发放表（只写地址 ?ch=mail）；每部门 导出 Excel（无“需更新”才可点，记已发、回收台账算应收）、
// 复制通知文本（已导出才可点，只进剪贴板）；项目经理一键发放（确认框列部门与截止，逐部门同导出）。
import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { fmtTime } from "../localDate.js";
import { SELFEVAL_STATUS } from "../survey/selfeval.js";
import InterviewPlan from "./InterviewPlan.jsx";
import { askConfirm, EmptyState, RelLink, StatusChip } from "./kit.jsx";

const tryLoad = (fn, set) => Promise.resolve().then(fn).then(set).catch(() => set(null));

// issue 1825（5.13.2）：“vN · MM-DD 已导出 / vN 未导出”读外发登记（client_file.export，ref = 日程版本），不手写
export function scheduleVersion(saved, exports = []) {
  if (!saved) return "日程 未保存";
  const exp = (exports || []).find((e) => e.kind === "schedule" && String(e.ref) === String(saved.rev || 0));
  const parts = [`日程 v${saved.rev || 0}`, exp ? `${fmtTime(exp.at, { short: true })} 已导出` : "未导出", saved.status_name || ""];
  if (saved.confirmed_at) parts.push(`${fmtTime(saved.confirmed_at, { short: true })} 客户确认`);
  else if (saved.sent_at) parts.push(`${fmtTime(saved.sent_at, { short: true })} 发客户确认`);
  return parts.filter(Boolean).join(" · ");
}

// issue 2424（v10 p59-survey-prep 日程“客户确认”块）：按“上次已导出版本 → 当前”出变动通知文本，改期逐行。
// 上次外发场次读保存记录 last_export（{ rev, sessions }）；后端没给时出完整日程（后端存快照见 issue 2433）。按受访人 + 角色配对，文本只写角色不写姓名。
const NL = String.fromCharCode(10);
const WEEK = "日一二三四五六";
const md = (d) => `${String(d || "").slice(5, 10)}（周${WEEK[new Date(`${d}T00:00:00Z`).getUTCDay()] || "?"}）`;
const at = (s) => `${md(s.date)}${s.start}`;
const skey = (s) => JSON.stringify([s.name || "", s.role || ""]);
export function scheduleNotice(code, saved) {
  if (!saved?.sessions?.length) return "";
  const rev = saved.rev || 0;
  const head = `【${code} · 现场调研日程 v${rev}】`;
  const tail = "请接口人转告受访同事，谢谢。";
  const last = saved.last_export;
  if (!last?.sessions) {
    const rows = [...saved.sessions].sort((a, b) => `${a.date}${a.start}`.localeCompare(`${b.date}${b.start}`))
      .map((s) => `${md(s.date)}${s.start}～${s.end} ${s.role}访谈`);
    return [head, "完整日程如下：", ...rows, tail].join(NL);
  }
  if (String(last.rev) === String(rev)) return [head, `与已导出的 v${rev} 相同，无新变动。`].join(NL);
  const before = new Map(last.sessions.map((s) => [skey(s), s]));
  const now = new Map(saved.sessions.map((s) => [skey(s), s]));
  const lines = [];
  for (const [k, s] of now) {
    const o = before.get(k);
    if (!o) lines.push(`新增：${at(s)}～${s.end} ${s.role}访谈。`);
    else if (o.date !== s.date || o.start !== s.start || o.end !== s.end) lines.push(`改期：${at(o)} ${s.role}访谈改至 ${at(s)}。`);
  }
  for (const [k, o] of before) if (!now.has(k)) lines.push(`取消：${at(o)} ${o.role}访谈。`);
  if (!lines.length) return [head, `与 v${last.rev} 相比场次时间无变动。`].join(NL);
  return [head, `变动（v${last.rev} → v${rev}）：`, ...lines, "其余场次不变。" + tail].join(NL);
}

function ClientConfirm({ code, saved, exports }) {
  const [copied, setCopied] = useState("");
  const text = scheduleNotice(code, saved);
  useEffect(() => setCopied(""), [text]);
  const copy = () => Promise.resolve().then(() => navigator.clipboard.writeText(text))
    .then(() => setCopied("通知文本已复制；平台不发邮件，请经公司渠道自行发送")).catch(() => setCopied("复制失败，请手动选中文本复制"));
  return (
    <section className="pnl pad mt8" aria-label="客户确认">
      <div className="row"><b>客户确认</b><span className="sp" /><span className="sub">{scheduleVersion(saved, exports)}</span></div>
      <div className="sub mt8">导出给客户确认后再改，版本 +1，需重新通知客户。平台不发邮件，复制下面的通知文本自行发送。</div>
      {text ? <pre className="notice-txt mt8">{text}</pre> : <EmptyState>先保存日程，再出通知文本</EmptyState>}
      <div className="row mt8">
        <button type="button" className="u-btn sm" disabled={!text} onClick={copy}>复制通知文本</button>
        {copied && <span className="sub">{copied}</span>}
      </div>
    </section>
  );
}

export function CalTab({ code, base }) {
  const [saved, setSaved] = useState(null);
  const [exports, setExports] = useState([]);
  const loadExports = useCallback(() => tryLoad(() => api.clientFiles(code).then((r) => r?.exports || []), setExports), [code]);
  useEffect(() => { loadExports(); }, [loadExports]);
  return (
    <>
      <div className="sb mb8" aria-label="日程版本">
        <b>{scheduleVersion(saved, exports)}</b>
        <span className="sub">保存即版本 +1；下载日程即外发登记；已发客户确认后再改，回到草稿并需重新发确认。</span>
      </div>
      <InterviewPlan code={code} view="schedule" onSaved={setSaved} onDownloaded={loadExports} />
      <ClientConfirm code={code} saved={saved} exports={exports} />
      <section className="pnl pad mt8" aria-label="延期怎么办">
        <b>延期怎么办</b>
        <ul className="lst sub">
          <li><StatusChip tone="ok">段内</StatusChip> 在本页拖动场次：日程版本 +1，提纲顺序跟着变。</li>
          <li><StatusChip tone="warn">出段</StatusChip> 拖出现场窗口、会议改期、回收顺延：统一进 <RelLink to={`${base}/plan`}>交付管理 › 计划</RelLink>。</li>
          <li><StatusChip tone="danger">超合同</StatusChip> 超出合同工期：登记 <RelLink to={`${base}/change`}>交付管理 › 变更</RelLink>，带工期影响与客户确认文本。</li>
        </ul>
      </section>
    </>
  );
}

// 角色名与部门名互相包含即算该部门（“科技部负责人”属“科技部”）
const inDept = (role, dept) => !!role && !!dept && (role.includes(dept) || dept.includes(role));

export function distRows(sources, packs, saved) {
  const live = new Map();
  for (const p of packs || []) {
    if (p.status === "superseded") continue;
    const cur = live.get(p.respondent_role);
    if (!cur || p.version > cur.version) live.set(p.respondent_role, p);
  }
  const sessions = saved?.sessions || [];
  const depts = (sources?.departments || []).filter((d) => d.active !== false);
  const rows = depts.map((d) => ({
    name: d.name, contact: d.contact || "",
    pack: [...live.values()].find((p) => inDept(p.respondent_role, d.name)) || null,
    sessions: sessions.filter((s) => inDept(s.role, d.name)).length,
  }));
  for (const p of live.values()) {   // 全景里还没登记的部门，问卷照样列出
    if (!rows.some((r) => r.pack === p)) rows.push({ name: p.respondent_role, contact: "", pack: p, sessions: sessions.filter((s) => inDept(s.role, p.respondent_role)).length });
  }
  return rows;
}

const SENDABLE = new Set(["issued", "sent"]);
const mmdd = (d) => (d ? d.slice(5) : "—");

// 通知文本：与后端 selfeval.mail_text 同口径，Excel 版；不含姓名、联系方式
export function notifyText(row) {
  const p = row.pack;
  return `您好：\n\n附件是本次安全咨询的客户自评问卷（${p.code} 第 ${p.version} 版，受访部门：${row.name}，共 ${p.questions} 题）。\n`
    + `请在 ${p.due_date} 前填写完毕（只填“回答”“备注”两列，不要改题号和第一行），把填好的 Excel 作为附件回复本邮件。\n`
    + "请不要在问卷中填写口令、密钥、IP 地址、网络拓扑、个人信息或业务数据样本。\n";
}

function PackChip({ pack }) {
  if (!pack) return <StatusChip tone="muted">未生成</StatusChip>;
  const [name, cls] = SELFEVAL_STATUS[pack.status] || [pack.status, ""];
  return <StatusChip tone={cls === "c-g" ? "ok" : "warn"}>{name}</StatusChip>;
}

export function DistTab({ code, base, observe, children }) {
  const [sources, setSources] = useState(null);
  const [packs, setPacks] = useState(null);
  const [saved, setSaved] = useState(null);
  const [isManager, setIsManager] = useState(false);
  const [msg, setMsg] = useState({});
  const [params, setParams] = useSearchParams();
  const { user } = useAuth();
  const mailOnly = params.get("ch") === "mail";
  useEffect(() => {
    Promise.resolve().then(() => api.members(code))
      .then((ms) => setIsManager((ms || []).some((m) => m.username === user?.username && m.project_role === "manager")))
      .catch(() => setIsManager(false));
  }, [code, user?.username]);
  const load = useCallback(() => {
    tryLoad(() => api.sourceMap(code), setSources);
    tryLoad(() => api.selfevalPacks(code), setPacks);
    tryLoad(() => api.interviewSaved(code), setSaved);
  }, [code]);
  useEffect(load, [load]);
  const rows = distRows(sources, packs, saved);
  const sent = rows.filter((r) => r.pack).length;
  const back = rows.filter((r) => r.pack?.status === "imported").length;
  const itv = saved?.sessions?.length || 0;
  const shown = mailOnly ? rows.filter((r) => r.pack) : rows;
  const sendable = rows.filter((r) => r.pack && SENDABLE.has(r.pack.status));
  const toggleMail = () => {
    const n = new URLSearchParams(params);
    if (mailOnly) n.delete("ch"); else n.set("ch", "mail");
    setParams(n);
  };
  const run = (fn) => Promise.resolve().then(fn)
    .then((f) => { setMsg({ ok: `已导出 ${f?.name || "文件"}，问卷记为已发，回收台账已算应收` }); tryLoad(() => api.selfevalPacks(code), setPacks); })
    .catch((e) => setMsg({ err: e.message || "导出失败" }));
  const exportOne = (r) => run(() => api.selfevalDispatch(code, r.pack.code));
  const copy = (r) => Promise.resolve().then(() => navigator.clipboard.writeText(notifyText(r)))
    .then(() => setMsg({ ok: `已复制${r.name}的通知文本，请自行粘贴到邮件发送` }))
    .catch(() => setMsg({ err: "复制失败，浏览器不允许访问剪贴板" }));
  const sendAll = async () => {
    const list = sendable.map((r) => `${r.name}（截止 ${mmdd(r.pack.due_date)}）`).join("、");
    if (!(await askConfirm({ title: `一键发放 ${sendable.length} 个部门的问卷？`, risk: `逐部门导出 Excel 并记为已发：${list}`, okText: "一键发放" }))) return;
    run(() => api.selfevalDispatchAll(code));
  };
  return (
    <>
      <section className="pnl pad mb8" aria-label="发放流水线">
        <div className="sb"><b>发放流水线 · 三个渠道</b><span className="sub">平台不代发邮件：只出文件与通知文本，你自行发送</span></div>
        <div className="dist-pipe mt6">
          <div className="dist-st"><b>来源</b><span className="sub">项目全景 · 组织架构 {rows.length} 部门 · 接口人</span></div>
          <span className="dist-ar" aria-hidden="true">→</span>
          <div className="dist-ch">
            <button type="button" className="dist-st" aria-label="邮件发问卷渠道" aria-pressed={mailOnly} onClick={toggleMail}><b>邮件发问卷 {sent} 份</b><span className="sub">生成 Excel 与通知文本，你自行发送；已回 {back}</span></button>
            <Link className="dist-st" to="?tab=cal" aria-label="现场访谈渠道"><b>现场访谈 {itv} 场</b><span className="sub">提纲随场次生成 · 看日程页签</span></Link>
            <Link className="dist-st" to="?tab=guide" aria-label="现场观察渠道"><b>现场观察 {observe == null ? "—" : observe} 项</b><span className="sub">观察表随离线包带走，只记文字 · 看提纲与观察表</span></Link>
          </div>
          <span className="dist-ar" aria-hidden="true">→</span>
          <div className="dist-st end"><b>回收</b><span className="sub">统一导入 · 台账 · 追问 <RelLink to={`${base}/n2-run?tab=collect`}>去回收</RelLink></span></div>
        </div>
      </section>
      <div className="row g14 od-top">
        <section className="pnl pad f1 mw0" aria-label="发放表区">
          <div className="sb wrap"><b>发放表</b><span className="sub">部门与接口人读项目全景，一处维护{mailOnly ? " · 只看问卷行" : ""}</span>
            {isManager && <button type="button" className="u-btn" disabled={!sendable.length} title={sendable.length ? "" : "没有可发放的问卷"} onClick={sendAll}>一键发放（全部部门）</button>}
          </div>
          {msg.ok && <div className="sub ok-msg mt6" role="status">{msg.ok}</div>}
          {msg.err && <div className="err sub mt6" role="alert">{msg.err}</div>}
          {shown.length ? (
            <div className="tbl-wrap">
              <table className="tbl" aria-label="发放表">
                <thead><tr><th align="left">部门</th><th align="left">接口人</th><th align="left">问卷</th><th align="left">截止</th><th align="left">状态</th><th align="left">访谈</th><th align="left">发放</th></tr></thead>
                <tbody>
                  {shown.map((r) => (
                    <tr key={r.name}>
                      <td>{r.name}</td>
                      <td>{r.contact || <span className="sub">未登记</span>}</td>
                      <td>{r.pack ? `问卷 v${r.pack.version} · ${r.pack.questions} 题` : "—"}</td>
                      <td className="mono">{r.pack?.due_date ? r.pack.due_date.slice(5) : "—"}</td>
                      <td><PackChip pack={r.pack} /></td>
                      <td>{r.sessions ? `访谈 ${r.sessions} 场` : "—"}</td>
                      <td className="row g8">
                        <button type="button" className="u-btn sm" disabled={!r.pack || !SENDABLE.has(r.pack.status)}
                          title={r.pack ? "" : "该部门还没有问卷"} onClick={() => exportOne(r)}>导出 Excel</button>
                        <button type="button" className="u-btn sm" disabled={!r.pack || r.pack.status === "issued"}
                          title="导出后才可复制" onClick={() => copy(r)}>复制通知文本</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <EmptyState title="还没有部门">先在项目全景 › 组织架构登记客户部门与接口人。</EmptyState>}
        </section>
        <section className="mw0 prep-side" aria-label="部门卡区">
          <div className="sb"><b>部门卡</b><RelLink to={`${base}/p0-facts`}>改接口人（项目全景）</RelLink></div>
          <div className="dist-cards mt6">
            {rows.map((r) => (
              <div key={r.name} className="pnl pad" aria-label={`部门卡 ${r.name}`}>
                <b>{r.name}</b>
                <div className="sub">接口人 {r.contact || "未登记"}</div>
                <div className="row g10 mt6"><PackChip pack={r.pack} /><span className="sub">访谈 {r.sessions} 场</span></div>
              </div>
            ))}
          </div>
        </section>
      </div>
      <div className="mt8">{children}</div>
    </>
  );
}
