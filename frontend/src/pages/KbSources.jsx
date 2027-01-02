import { useCallback, useEffect, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router";
import { api } from "../api.js";
import { hasRole, useAuth } from "../auth.jsx";
import { Loading } from "../components/common.jsx";
import { Legend, StackBars } from "../components/charts.jsx";
import { onEnter } from "../components/kit.jsx";
import {
  AUTHORITY_KINDS, AUTHORITY_LEVEL_LABEL, SOURCE_STATUS, sourceActions, validateSource,
} from "../sourceRegistry.js";
import { EmptyState } from "../components/kit.jsx";
import Drawer from "../components/Drawer.jsx";
import { bjDay, fmtTime } from "../localDate.js";

// 三期 B16②：来源与采集页面（#978 起页名统一为“来源与采集”，补最近采集批次只读块；登记表单降为兜底，
// 主路径是缺口与补齐里来源确认时勾“确认时登记为候选来源”）。候选 → 试用 → 正式 → 降级 → 停用；转正式在页面上由知识管理员批准。
const FILTERS = [["", "全部"], ...Object.entries(SOURCE_STATUS).map(([k, v]) => [k, v.label])];
const EMPTY = { name: "", url: "", license: "", authority_kind: "", publisher: "", note: "" };
const fmt = (t) => fmtTime(t, { empty: "—" });

function RegisterForm({ onDone }) {
  const [f, setF] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  async function submit(e) {
    e.preventDefault();
    const pre = validateSource(f);
    if (pre) { setErr(pre); return; }
    setBusy(true);
    setErr("");
    try {
      const s = await api.kbSourceCreate(f);
      setF(EMPTY);
      onDone(s);
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form aria-label="登记来源" onSubmit={submit} className="col g10 mt10">
      <h2 className="h2">登记候选来源</h2>
      <label className="field"><span>来源名称 *</span>
        <input value={f.name} maxLength={200} onChange={set("name")} /></label>
      <label className="field"><span>来源地址 *</span>
        <input value={f.url} maxLength={500} placeholder="https://" onChange={set("url")} /></label>
      <div className="form-grid">
        <label className="field"><span>权威类别 *</span>
          <select value={f.authority_kind} onChange={set("authority_kind")}>
            <option value="">请选择</option>
            {AUTHORITY_KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
          </select></label>
        <label className="field"><span>发布机构</span>
          <input value={f.publisher} maxLength={200} onChange={set("publisher")} /></label>
      </div>
      <label className="field"><span>许可 *</span>
        <input value={f.license} maxLength={300} placeholder="能否内部引用、是否须注明出处" onChange={set("license")} /></label>
      <label className="field"><span>备注</span>
        <textarea className="inp" rows={2} value={f.note} maxLength={2000} onChange={set("note")} /></label>
      {err && <div className="err" role="alert">{err}</div>}
      <div className="row"><button type="submit" className="u-btn pri" disabled={busy}>登记为候选</button></div>
      <div className="sub">登记后为候选状态；采集机只抓试用、正式的来源。文字内容会过机密级检测，不要写口令、内网地址等。</div>
    </form>
  );
}

function Detail({ src, user, onChanged }) {
  const [events, setEvents] = useState(null);
  const [pending, setPending] = useState(null);   // 需要写理由的流转
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    setEvents(null);
    setPending(null);
    setErr("");
    api.kbSourceEvents(src.code).then(setEvents).catch((e) => setErr(e.message));
  }, [src.code, src.status]);

  async function go(to, why = "") {
    setBusy(true);
    setErr("");
    try {
      const s = await api.kbSourceStatus(src.code, to, why);
      setPending(null);
      setReason("");
      onChanged(s);
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  }

  const st = SOURCE_STATUS[src.status] || { label: src.status, cls: "c-n" };
  const acts = sourceActions(src, user);
  return (
    <section className="pnl pad g10" aria-label="来源详情">
      <div className="sb"><h2 className="h2">{src.name}</h2><span className={`u-chip ${st.cls}`}>{st.label}</span></div>
      <div className="sub mono">{src.code} · {src.host}</div>
      <div className="sb"><span className="sub">地址</span><span className="mono break-all">{src.url}</span></div>
      <div className="sb"><span className="sub">权威</span><span>{src.authority_kind} · {AUTHORITY_LEVEL_LABEL[src.authority_level] || src.authority_level}</span></div>
      <div className="sb"><span className="sub">许可</span><span>{src.license}</span></div>
      {src.publisher && <div className="sb"><span className="sub">发布机构</span><span>{src.publisher}</span></div>}
      {src.note && <div className="sub">{src.note}</div>}
      <div className="sb"><span className="sub">登记人</span><span>{src.created_by} · {fmt(src.created_at)}</span></div>
      {src.approved_by && <div className="sb"><span className="sub">批准为正式</span><span>{src.approved_by} · {fmt(src.approved_at)}</span></div>}

      <h2 className="h2 mt6">状态流转</h2>
      <div className="row wrap g6">
        {acts.map((a) => (
          <button key={a.to} type="button" className={a.to === "active" ? "u-btn pri" : "u-btn"}
            disabled={busy || a.disabled} title={a.hint || undefined}
            onClick={() => (a.needsReason ? (setPending(a), setReason("")) : go(a.to))}>{a.label}</button>
        ))}
      </div>
      {acts.filter((a) => a.hint).map((a) => <div key={a.to} className="sub">{a.label}：{a.hint}</div>)}
      {pending && (
        <div className="col g6">
          <label className="field"><span>{pending.label}理由 *</span>
            <input value={reason} maxLength={300} autoFocus onChange={(e) => setReason(e.target.value)} /></label>
          <div className="row g6">
            <button type="button" className="u-btn pri" disabled={busy || !reason.trim()}
              onClick={() => go(pending.to, reason.trim())}>确认{pending.label}</button>
            <button type="button" className="u-btn" disabled={busy} onClick={() => setPending(null)}>取消</button>
          </div>
        </div>
      )}
      {err && <div className="err" role="alert">{err}</div>}

      <h2 className="h2 mt6">事件记录</h2>
      {events === null ? <Loading inline /> : (
        <ul className="lst">
          {events.map((e, i) => (
            <li key={i} className="col g2">
              <span className="sb">
                <span>{e.from_status ? `${SOURCE_STATUS[e.from_status]?.label || e.from_status} → ` : "登记为 "}
                  {SOURCE_STATUS[e.to_status]?.label || e.to_status}</span>
                <span className="mono sub">{fmt(e.created_at)}</span>
              </span>
              <span className="sub">{e.actor}{e.reason ? `：${e.reason}` : ""}</span>
            </li>
          ))}
          {events.length === 0 && <li><EmptyState title="暂无记录">发布、停用或改版本后会自动记一条。</EmptyState></li>}
        </ul>
      )}
    </section>
  );
}

// 五期 #632：入库报警（四期 B41⑥）。我的任务里的入库报警卡点进来；只有计数和批次哈希前缀，知识管理员处理后关卡。
export function AlarmPanel({ want = 0 }) {   // #1907 AC-kact-06：want = 我的任务入库报警卡带来的 ?alarm=，那一行高亮
  const [list, setList] = useState(null);
  const [err, setErr] = useState("");
  const load = useCallback(() => { api.kbAlarms().then(setList).catch((e) => setErr(e.message)); }, []);
  useEffect(load, [load]);

  async function resolve(id) {
    setErr("");
    try {
      await api.kbAlarmResolve(id);
      setList((xs) => (xs || []).filter((x) => x.id !== id));
      load();
    } catch (ex) {
      setErr(ex.message);
    }
  }

  if (!err && (!list || list.length === 0)) return null;
  return (
    <section className="pnl pad g8" aria-label="入库报警">
      <h2 className="h2">入库报警</h2>
      <ul className="lst">
        {(list || []).map((a) => (
          <li key={a.id} className={`sb${a.id === want ? " rowsel" : ""}`} aria-current={a.id === want ? "true" : undefined}>
            {/* issue 1976：自动发布暂停 / 已恢复卡（kind pause_* / resume_*）显示抽检计数、近 20 条样本与 Agent 意见摘要 */}
            {a.kind?.startsWith("pause_") || a.kind?.startsWith("resume_") ? (
              <span><span className={`u-chip ${a.kind.startsWith("pause_") ? "c-r" : "c-g"}`}>{a.label}</span>
                {" "}最近 {a.counts?.checked ?? 0} 次抽检不通过 {a.counts?.failed ?? 0} 次（上限 {Math.round((a.counts?.fail_max ?? 0) * 100)}%）
                {a.counts?.agent && (
                  <span className="sub"> · Agent 抽检：通过 {a.counts.agent.passed}、不通过 {a.counts.agent.failed}、拿不准 {a.counts.agent.unsure}
                    {(a.counts.agent.notes || []).length > 0 && `；问题：${a.counts.agent.notes.join("；")}`}</span>
                )}
                {(a.counts?.samples || []).length > 0 && (
                  <span className="sub mono"> {a.counts.samples.map((x) => `${x.doc_id} ${x.state === "failed" ? "不通过" : "通过"}`).join(" · ")}</span>
                )}</span>
            ) : (
              <span><span className="u-chip c-r">{a.label}</span> 连续 {a.count} 批
                <span className="sub mono"> {(a.batches || []).join(" · ")}</span>
                {a.counts?.reason && <span className="sub"> · {a.counts.reason}</span>}</span>
            )}
            <button type="button" className="u-btn" onClick={() => resolve(a.id)}>已处理</button>
          </li>
        ))}
      </ul>
      {err && <div className="err" role="alert">{err}</div>}
      <div className="sub">核对来源是否改版或失效，在下方来源详情里降级、停用或修订后点“已处理”；自动发布暂停期间新入库的转人工审核，到抽检页补抽检，达标后平台自动恢复。</div>
    </section>
  );
}

// #978 AD18：最近采集批次（采集机回传经批次哈希核对的结果），只有哈希前缀与计数，不含文件名、网址
// 六期 #1151 D29：知识管理员在这里导出下发包、导入回传批次 zip（原来只能命令行），核对入库在后台进行
function CollectActions({ onImported }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  async function exportPkg() {
    setBusy(true); setMsg("");
    try { await api.kbDispatch(); setMsg("下发包已导出，交采集机，包号见下发包表"); onImported(); } catch (e) { setMsg(e.message); } finally { setBusy(false); }
  }
  async function importZip(e) {
    const f = e.target.files && e.target.files[0];
    e.target.value = "";
    if (!f) return;
    setBusy(true); setMsg("");
    try { await api.kbReturnUpload(f); setMsg("回传批次已收下，后台核对批次哈希后入库，结果见下表"); onImported(); }
    catch (er) { setMsg(er.message); } finally { setBusy(false); }
  }
  return (
    <div className="row" aria-label="采集下发与回传">
      <button type="button" className="u-btn pri" disabled={busy} onClick={exportPkg}>导出下发包</button>
      <label className="u-btn">导入回传批次
        <input type="file" accept=".zip" hidden disabled={busy} aria-label="回传批次 zip" onChange={importZip} />
      </label>
      {msg && <span className="sub" role="status">{msg}</span>}
    </div>
  );
}

// 六期 #1815（总成 6.5、F.10 AC-gap-03）：下发包表按包号逐行列出；?pack= 直达该下发包那一行（缺口与补齐“去补”带来）
// #1977 五态（总成 6.5）：已下发 / 采集中 / 已回传 / 核对通过 / 整包拒收，由回传与核对自动推进，界面只读
// issue 2617（v10.2 下发包表 下发包 / 日期 / 网址 / 状态 / 说明）：说明列并入原 批次、缺口、回传批次、核对问题数
export const packNote = (r) => [r.batch && `批次 ${r.batch}`, `缺口 ${r.gaps ?? 0}`,
  r.return_batch && `回传 ${r.return_batch}`, r.status === "rejected" && r.problems ? `${r.problems} 处问题，整包拒收已审计` : ""]
  .filter(Boolean).join(" · ");
const PACK_CHIP = { dispatched: "c-a", collecting: "c-c", returned: "c-n", passed: "c-g", rejected: "c-r" };
function PacksPanel() {
  const [rows, setRows] = useState(null);
  const [err, setErr] = useState(null);
  const [params] = useSearchParams();
  const want = params.get("pack") || "";
  const [open, setOpen] = useState("");
  useEffect(() => { api.kbPacks().then(setRows).catch(setErr); }, []);
  return (
    <section className="pnl pad g8" aria-label="下发包">
      {open && <PackDetail code={open} onClose={() => setOpen("")} />}
      <div className="sb"><h2 className="h2">下发包</h2><span className="sub">采集机只下载包内且本地白名单里的网址；白名单外整包拒收并审计</span></div>
      {!rows ? <Loading error={err} /> : rows.length === 0 ? <EmptyState title="还没有下发包">导出下发包后按包号在这里逐行列出。</EmptyState> : (
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>下发包</th><th>日期</th><th>网址</th><th>状态</th><th>说明</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.code} className="rowsel" aria-selected={r.code === want} aria-current={r.code === want ? "true" : undefined}
                  tabIndex={0} title="点开看下发包详情" onClick={() => setOpen(r.code)} onKeyDown={onEnter(() => setOpen(r.code))}>
                  <td className="k mono">{r.code}</td>
                  <td className="mono">{r.created_at ? bjDay(r.created_at).slice(5) : "—"}</td>
                  <td className="mono">{r.urls}</td>
                  <td><span className={`u-chip ${PACK_CHIP[r.status] || ""}`}>{r.status_label}</span></td>
                  <td className="sub">{packNote(r)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

// #1907 AC-kact-15（总成 6.10、60-v10 知识运营下发包）：点下发包行开详情——包内网址、核对结果；只读
export function PackDetail({ code, onClose }) {
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => { setD(null); setErr(null); api.kbPack(code).then(setD).catch(setErr); }, [code]);
  return (
    <Drawer title={`下发包 · ${code}`} onClose={onClose}>
      {!d ? <Loading error={err} /> : (
        <div className="g8">
          <div className="tbl-wrap">
          <table className="tbl" aria-label="下发包详情">
            <tbody>
              <tr><th>下发</th><td className="mono">{d.batch} · {fmt(d.created_at)} · {d.urls.length} 个网址 · 缺口 {d.gap_ids.length} 个</td></tr>
              <tr><th>核对结果</th><td><span className={`u-chip ${PACK_CHIP[d.status] || ""}`}>{d.status_label}{d.status === "rejected" && d.problems ? ` · ${d.problems} 处问题` : ""}</span>
                {d.return_batch && <span className="sub mono"> 回传批次 {d.return_batch}{d.returned_at ? ` · ${fmt(d.returned_at)}` : ""}</span>}</td></tr>
              {d.check && <tr><th>命中</th><td aria-label="核对命中">{d.check.reason}</td></tr>}
              {d.pending > 0 && <tr><th>在采</th><td>{d.status === "returned" ? "回传批次核对中" : "已回传部分网址"}，还在采 {d.pending} 个缺口</td></tr>}
              {d.redispatched && <tr><th>处理</th><td>已重新下发为 <span className="mono">{d.redispatched}</span></td></tr>}
            </tbody>
          </table>
          </div>
          <b>网址</b>
          <ul className="lst mono" aria-label="包内网址">{d.urls.map((u) => <li key={u}>{u}</li>)}</ul>
          {d.status === "rejected" && !d.redispatched && (
            <div className="sub">采集机只下载下发包内且在本地白名单里的公开网址；白名单外整包拒收。处理：把该网址加入采集机白名单，或在来源列表停用后，重新导出下发包。</div>
          )}
          <div className="sub">审计只记批次哈希、网址数与命中类别。</div>
        </div>
      )}
    </Drawer>
  );
}

// #2189（60-v10 kopsk“采集量 · 近 8 周”）：每周回传文件数按通过 / 整批拒收堆叠，详情档；结论句数拒收批次（拒收已记审计）
export function weeklyNote(ws) {
  const rb = ws.reduce((a, w) => a + w.rejected_batches, 0);
  const passed = ws.reduce((a, w) => a + w.passed, 0);
  if (rb) return `近 ${ws.length} 周 ${rb} 批整批拒收（白名单外网址、哈希不符等核对问题），已审计。`;
  return passed ? `近 ${ws.length} 周回传 ${passed} 份，全部核对通过。` : `近 ${ws.length} 周没有采集回传批次。`;
}

function WeeklyPanel() {
  const [ws, setWs] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => { api.kbReturnsWeekly().then(setWs).catch(setErr); }, []);
  const series = [
    { label: "通过", color: "var(--ok)", values: (ws || []).map((w) => w.passed) },
    { label: "整批拒收", color: "var(--crim)", values: (ws || []).map((w) => w.rejected) },
  ];
  return (
    <section className="pnl pad" aria-label="采集量近 8 周">
      <div className="sb"><h2 className="h2">采集量 · 近 8 周</h2><span className="sub">采集机只抓白名单网址；部署机核清单、哈希、白名单</span></div>
      {!ws ? <Loading error={err} /> : (
        <>
          <StackBars days={ws.map((w) => w.week)} series={series} h={340} tier="detail"
            label={`采集量近 8 周按核对结果（${ws[0]?.week}～${ws[ws.length - 1]?.week}，单位：份）`} />
          <Legend parts={series.map((s) => ({ label: s.label, color: s.color, value: s.values.reduce((a, b) => a + b, 0) }))} />
          <div className="chartnote"><b>结论：</b>{weeklyNote(ws)}</div>
        </>
      )}
    </section>
  );
}

// #2454（v10 kopsk“来源与采集”表）：按权威类别汇总——白名单网址数（正式来源）、最近采集（最近回传过的下发包）、
// 状态（那一包整包拒收记“N 条核验失败”，没回传过为“未采集”）。只读；逐来源明细在下面的来源列表。
export function SummaryPanel() {
  const [rows, setRows] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => { api.kbSourceSummary().then(setRows).catch(setErr); }, []);
  return (
    <section className="pnl pad" aria-label="来源与采集汇总">
      {!rows ? <Loading error={err} /> : (
        <div className="tbl-wrap">
        <table className="u-tbl">
          <thead><tr><th>来源</th><th>白名单网址</th><th>最近采集</th><th>状态</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.kind}>
                <td className="k">{r.kind}</td>
                <td>{r.urls}</td>
                <td>{r.last_at ? bjDay(r.last_at).slice(5) : "—"}</td>
                <td>{r.failed > 0 ? <span className="u-chip c-a">{r.failed} 条核验失败</span>
                  : r.last_at ? <span className="u-chip c-g">正常</span> : <span className="u-chip c-n">未采集</span>}</td>
              </tr>
            ))}
            {rows.length === 0 && <tr><td colSpan={4} className="sub">还没有正式来源</td></tr>}
          </tbody>
        </table>
        </div>
      )}
    </section>
  );
}

// issue 2617（负责人 01-02 五处冲突结论：初筛按来源列，位置按演示 v10.2 在来源与采集页签）：
// 列 来源 / 新增 · 修订 / 初筛 / 结果；有待来源确认的行带“来源确认”（去来源确认卡）。
// 后端字段约定（/api/kb/batches/screen 的 by_source 逐行，#2620 线1 出）：kind 来源类别、created 新增、revised 修订、
// screen 初筛方式、result 结果、confirm 是否待来源确认；缺则显示“待后端补字段”。
export function ScreenPanel() {
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => { api.kbBatchScreen().then(setD).catch(setErr); }, []);
  const rows = d?.by_source;
  return (
    <section className="pnl pad" aria-label="初筛">
      <div className="sb"><h2 className="h2">初筛</h2><span className="sub">平台内经网关初筛；采集机不调用模型</span></div>
      {!d ? <Loading error={err} /> : (
        <div className="tbl-wrap">
          <table className="u-tbl">
            <thead><tr><th>来源</th><th>新增 / 修订</th><th>初筛</th><th>结果</th></tr></thead>
            <tbody>
              {!Array.isArray(rows) ? <tr><td colSpan={4} className="sub">待后端补字段</td></tr> : rows.map((r) => (
                <tr key={r.kind}>
                  <td className="k">{r.kind}</td>
                  <td>{[`新增 ${r.created ?? 0}`, r.revised ? `修订 ${r.revised}` : ""].filter(Boolean).join(" · ")}</td>
                  <td>{r.screen || "Agent 初筛（经网关）"}</td>
                  <td>{r.result || "—"}{r.confirm && <> <Link className="u-btn sm" to="/kb/card/source">来源确认</Link></>}</td>
                </tr>
              ))}
              {Array.isArray(rows) && rows.length === 0 && <tr><td colSpan={4} className="sub">近 30 天没有初筛</td></tr>}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function ReturnsPanel({ admin }) {
  const [rows, setRows] = useState(null);
  const [err, setErr] = useState(null);
  const load = useCallback(() => { api.kbReturns().then(setRows).catch(setErr); }, []);
  useEffect(load, [load]);
  return (
    <>
    <section className="pnl pad g8" aria-label="最近采集批次">
      <div className="sb"><h2 className="h2">最近采集批次</h2><span className="sub">资料仓同步时自动核对入库</span></div>
      {admin && <CollectActions onImported={load} />}
      {!rows ? <Loading error={err} /> : rows.length === 0 ? <EmptyState title="还没有采集回传批次">资料仓同步后回传批次会自动出现在这里。</EmptyState> : (
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>回传时间</th><th>批次</th><th>文件</th><th>补上缺口</th><th>核对结果</th></tr></thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={`${r.batch}-${i}`}>
                  <td className="mono sub">{fmt(r.at)}</td>
                  <td className="mono">{r.batch || "—"}</td>
                  <td className="mono">{r.files}</td>
                  <td className="mono">{r.closed}{r.manual ? ` · 转人工 ${r.manual}` : ""}</td>
                  <td>{r.ok ? <span className="u-chip c-g">核对通过</span>
                    : <span className="u-chip c-r">整批拒收 · {r.problems} 处问题</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
    </>
  );
}

export default function KbSources() {
  const { user } = useAuth();
  const { hash } = useLocation();
  const [status, setStatus] = useState("");
  const [list, setList] = useState(null);
  const [error, setError] = useState(null);
  const [params] = useSearchParams();
  const [sel, setSel] = useState(params.get("src") || "");   // #1790 AC-gap-03：缺口与补齐“去补”直达该来源那一行

  const load = useCallback(() => {
    api.kbSources(status).then((xs) => { setList(xs); setError(null); }).catch(setError);
  }, [status]);
  useEffect(load, [load]);

  function changed(s) {
    setSel(s.code);
    setList((xs) => {
      const rest = (xs || []).filter((x) => x.code !== s.code);
      return !status || s.status === status ? [s, ...rest] : rest;
    });
    load();
  }

  const current = (list || []).find((x) => x.code === sel);
  // issue 2617（v10.2 kopsk）：下发包是单独页签（/kb/sources#packs）；来源与采集页签按演示 采集量 → 来源表 → 初筛。
  // 入库报警（任务卡 ?alarm= 落点）有才出；回传批次、导入导出、来源明细与登记承载实际功能，按负责人 01-02 结论折叠保留。
  // ?pack= 任务卡直达该包那一行；缺口“去补”同时带 ?src= 时留在来源页签（来源明细展开），下发包表跟在后面
  if (hash === "#packs" || (params.get("pack") && !params.get("src"))) return <PacksPanel />;
  return (
    <>
      <AlarmPanel want={Number(params.get("alarm")) || 0} />
      <WeeklyPanel />
      <SummaryPanel />
      <ScreenPanel />
      <details className="pnl pad" open={!!params.get("src") || undefined} aria-label="来源明细与回传">
        <summary className="sub">来源明细、回传批次与手动操作</summary>
      <ReturnsPanel admin={hasRole(user, "knowledge_admin")} />
      <div className="grid-main">
        <section className="pnl pad g10" aria-label="来源列表">
          <div className="u-tabs" role="tablist">
            {FILTERS.map(([k, l]) => (
              <button key={k || "all"} type="button" role="tab" aria-selected={status === k}
                className={status === k ? "on" : undefined} onClick={() => setStatus(k)}>{l}</button>
            ))}
          </div>
          {!list ? <Loading error={error} /> : (
            <div className="tbl-wrap">
              <table className="tbl">
                <thead><tr><th>编号</th><th>来源</th><th>权威类别</th><th>等级</th><th>许可</th><th>状态</th></tr></thead>
                <tbody>
                  {list.map((s) => {
                    const st = SOURCE_STATUS[s.status] || { label: s.status, cls: "c-n" };
                    return (
                      <tr key={s.code} onClick={() => setSel(s.code)} aria-selected={s.code === sel} tabIndex={0} onKeyDown={onEnter(() => setSel(s.code))} className="rowsel">
                        <td className="mono">{s.code}</td>
                        <td>{s.name}<div className="sub mono">{s.host}</div></td>
                        <td>{s.authority_kind}</td>
                        <td className="mono">{s.authority_level}</td>
                        <td className="sub">{s.license}</td>
                        <td><span className={`u-chip ${st.cls}`}>{st.label}</span></td>
                      </tr>
                    );
                  })}
                  {list.length === 0 && <tr><td colSpan={6} className="sub">没有{status ? SOURCE_STATUS[status].label : ""}来源</td></tr>}
                </tbody>
              </table>
            </div>
          )}
          <div className="sub">按权威等级排序（一级法律法规与监管文件、二级标准、三级参考资料）。正式来源属已批准来源，修订后直接下发采集机，入库审核把关。</div>
        </section>
        <div className="col g14 mw0">
          {current && <Detail src={current} user={user} onChanged={changed} />}
          <details className="pnl pad">
            <summary className="sub">手动登记候选来源（兜底：平常在来源确认里勾“确认时登记为候选来源”即可）</summary>
            <RegisterForm onDone={changed} />
          </details>
        </div>
      </div>
      </details>
      {params.get("pack") && <PacksPanel />}
    </>
  );
}
