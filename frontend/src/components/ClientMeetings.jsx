import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { LoadFail } from "./common.jsx";
import RelLink from "./RelLink.jsx";
import { adjustHref, workdaysBetween } from "./PlanAdjust.jsx";

// #1363 ①：客户会议表；issue 1376 按 54-v4 P6.plan（主计划含会议与里程碑）移到交付管理 › 计划 › 主计划与周报。每场会日期、与另一场合并、跳过、加一场会；
// 项目经理改，每次写一句理由，改动记计划版本并标“需客户确认”。成员只看。
const ACT_NAMES = { date: "改日期", merge: "合并", skip: "跳过", restore: "恢复默认" };
const md = (d) => (d ? d.slice(5) : "待定");

// issue 2033（60-v10 交付管理 › 计划 › 客户会议表）：会议 | 计划日 | 预读件 | 关口 | 状态（预读件、关口按会名对应，加的会为“—”）
const MEET_META = [[/启动/, "启动会 PPT、范围与计划确认单", "①"], [/中期/, "事实确认表（会前一周预读）、差距分析报告", "②"],
  [/方案|评审/, "取舍决策卡、目标方案", "可选"], [/结项|验收/, "结项 PPT、交付件清单", "③"]];
export const meetMeta = (name) => MEET_META.find(([re]) => re.test(name || "")) || [null, "—", "—"];
const ST = { done: ["已开", "c-g"], late: ["顺延", "c-a"] };
export function meetState(m) {
  if (m.arrangement === "merged" || m.arrangement === "skipped") return [arrangeText(m), "c-n"];
  const [t, c] = ST[m.status] || ["计划", "c-n"];
  return [m.slip_days > 0 ? `${t} · 顺延 ${m.slip_days} 天` : t, c];
}

export function arrangeText(m) {
  if (m.arrangement === "merged") return `与${m.merged_into}合并`;
  if (m.arrangement === "skipped") return "跳过";
  return md(m.date);
}

export default function ClientMeetings({ code }) {
  const [d, setD] = useState(null);
  const [failed, setFailed] = useState(false);
  const [edit, setEdit] = useState(null);      // { name, action, date, into, reason } 或 { add: true, name, date, reason }
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [late, setLate] = useState(null);      // 六期 A217：会议往后改，带起点跳调整计划 { from, days }
  const load = useCallback(() => api.clientMeetings(code).then((x) => { setD(x); setFailed(false); }).catch(() => setFailed(true)), [code]);
  useEffect(() => { load(); }, [load]);

  if (failed) return <LoadFail what="客户会议" onRetry={load} />;
  if (!d) return null;
  const live = d.items.filter((m) => !["merged", "skipped"].includes(m.arrangement));
  const set = (k) => (e) => setEdit({ ...edit, [k]: e.target.value });

  async function save() {
    setBusy(true); setError(""); setMsg(""); setLate(null);
    const old = !edit.add && edit.action === "date" ? d.items.find((m) => m.name === edit.name)?.date : null;
    try {
      const body = { reason: edit.reason, date: edit.date || null };
      const x = edit.add
        ? await api.addClientMeeting(code, { ...body, name: edit.name })
        : await api.changeClientMeeting(code, edit.name, { ...body, action: edit.action, into: edit.into || "" });
      setD(x); setEdit(null); setMsg("已改，计划版本 +1，待客户确认");
      if (old && edit.date > old) setLate({ from: old, days: workdaysBetween(old, edit.date) });
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }

  const ready = edit && edit.reason?.trim() && (!edit.add || edit.name?.trim())
    && (edit.action !== "date" || edit.date) && (edit.action !== "merge" || edit.into);
  return (
    <section className="pnl pad" aria-label="客户会议">
      <div className="row wrap"><h3 className="h2">客户会议表</h3><span className="sub ml6">日期以此为准，会议页与日程读这里 · 项目级 · {d.can_edit ? "项目经理可改，写一句理由" : "你是只读"}</span></div>
      <div className="tbl-wrap">
        <table className="tbl">
        <thead><tr><th>会议</th><th>计划日</th><th>预读件</th><th>关口</th><th>状态</th><th>安排</th><th>理由</th>{d.can_edit && <th />}</tr></thead>
        <tbody>
          {d.items.map((m) => (
            <tr key={m.name}>
              <td>{m.name}{m.custom && <span className="u-chip ml6">加的会</span>}</td>
              <td className="mono">{md(m.date)}</td>
              <td className="sub">{meetMeta(m.name)[1]}</td>
              <td>{meetMeta(m.name)[2]}</td>
              <td><span className={`u-chip ${meetState(m)[1]}`}>{meetState(m)[0]}</span></td>
              <td>{arrangeText(m)}</td>
              <td className="sub">{m.reason}</td>
              {d.can_edit && (
                <td>
                  {["date", "merge", "skip"].map((a) => (
                    <button key={a} type="button" className="u-btn sm" disabled={busy}
                      onClick={() => setEdit({ name: m.name, action: a, date: m.date || "", into: "", reason: "" })}>
                      {ACT_NAMES[a]}
                    </button>
                  ))}
                  {m.changed && !m.custom && (
                    <button type="button" className="u-btn sm" disabled={busy}
                      onClick={() => setEdit({ name: m.name, action: "restore", reason: "" })}>恢复默认</button>
                  )}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table></div>
      {d.can_edit && !edit && (
        <button type="button" className="u-btn sm" onClick={() => setEdit({ add: true, name: "", date: "", reason: "" })}>加一场会</button>
      )}
      {edit && (
        <div className="row wrap mt8" role="group" aria-label="改客户会议">
          {edit.add
            ? <input aria-label="会名" placeholder="会名" value={edit.name} onChange={set("name")} maxLength={32} />
            : <span>{edit.name} · {ACT_NAMES[edit.action]}</span>}
          {(edit.add || edit.action === "date") && <input type="date" aria-label="日期" value={edit.date} onChange={set("date")} />}
          {edit.action === "merge" && (
            <select aria-label="并入" value={edit.into} onChange={set("into")}>
              <option value="">并入哪场会</option>
              {live.filter((x) => x.name !== edit.name).map((x) => <option key={x.name} value={x.name}>{x.name}</option>)}
            </select>
          )}
          <input aria-label="理由" placeholder="写一句理由" value={edit.reason} onChange={set("reason")} maxLength={200} />
          <button type="button" className="u-btn sm" disabled={busy || !ready} onClick={save}>保存会议</button>
          <button type="button" className="u-btn sm" onClick={() => setEdit(null)}>取消</button>
        </div>
      )}
      {d.small_project && <div className="sub mt8">{d.hint}</div>}
      {msg && <div className="sub mt8" role="status">{msg}</div>}
      {late && <div className="sub mt6">会议往后改了 {late.days} 个工作日，后续材料、台账、任务要不要一起顺延：<RelLink to={adjustHref(code, late.from, late.days)}>调整计划</RelLink></div>}
      {error && <div className="err mt8" role="alert">{error}</div>}
    </section>
  );
}
