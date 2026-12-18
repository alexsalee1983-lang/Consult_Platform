// 六期 A230（issue 1529）：信息源地图与五条同步规则（演示 v7 p59-sources、“停用部门：… · 先看影响”弹框）。
// 13 类主数据各一个源头；改前看影响；改后三种传法（级联 / 需更新 / 只提示）；停用不删除。
// 一色一义：级联绿、需更新琥珀、只提示灰、保留青。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { SvgLabel } from "./charts.jsx";
import { StatusChip } from "./kit.jsx";

export const MODE_TONE = { cascade: "ok", stale: "warn", notify: "muted", keep: "info" };
const MODE_NAME = { cascade: "级联", stale: "需更新", notify: "只提示", keep: "保留" };

function RuleSteps({ rules }) {
  const w = 980, n = rules.length || 1, step = w / n;
  return (
    <svg viewBox={`0 0 ${w} 84`} className="w-full" role="img" aria-label="五条同步规则">
      <line x1={step / 2} y1="22" x2={w - step / 2} y2="22" stroke="var(--ln)" strokeWidth="2" />
      {rules.map((r, i) => (
        <g key={r.name} transform={`translate(${step * i + step / 2},0)`}>
          <circle cx="0" cy="22" r="13" fill="var(--s2)" stroke="var(--ok)" strokeWidth="2" />
          <text x="0" y="27" textAnchor="middle" fill="var(--tx)" fontSize="13" fontWeight="700">{i + 1}</text>
          <SvgLabel x={0} y={56} fs={13} maxW={step - 8} max={1} textAnchor="middle" fill="var(--tx)" fontWeight="600">{r.name}</SvgLabel>
          <SvgLabel x={0} y={74} fs={11} maxW={step - 8} max={1} textAnchor="middle" fill="var(--tx3)">{r.text}</SvgLabel>
        </g>
      ))}
    </svg>
  );
}

export function ModeChips({ modes }) {
  return (modes || []).map((m) => <StatusChip key={m} tone={MODE_TONE[m]}>{MODE_NAME[m] || m}</StatusChip>);
}

// 影响清单：预览与确认后的结果同一张表（计数一致）
export function ImpactTable({ impacts, label = "影响" }) {
  return (
    <div className="tbl-wrap">
      <table className="tbl" aria-label={label}>
        <thead><tr><th>影响</th><th>几处</th><th>怎么传</th><th>处理</th></tr></thead>
        <tbody>
          {(impacts || []).map((x) => (
            <tr key={x.kind} data-kind={x.kind}>
              <td>{x.label}</td><td className="mono">{x.count}</td>
              <td><StatusChip tone={MODE_TONE[x.mode]}>{x.mode_name || MODE_NAME[x.mode]}</StatusChip></td>
              <td className="sub">{x.text}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RetireDialog({ code, name, onClose, onDone }) {
  const [pv, setPv] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);
  useEffect(() => {
    api.departmentImpact(code, name).then(setPv, (e) => setErr(e?.message || "没有取到影响"));
  }, [code, name]);
  const confirm = () => {
    setBusy(true); setErr("");
    api.retireDepartment(code, name, pv.revision)
      .then((b) => { setDone(b); onDone?.(); })
      .catch((e) => setErr(e.status === 409 ? "干系人已被别人改过，请关闭后刷新再停用" : (e?.message || "没有停用")))
      .finally(() => setBusy(false));
  };
  return (
    <div className="pnl pad mt8" role="dialog" aria-label={`停用部门：${name} · 先看影响`}>
      <div className="row g8"><b>停用部门：{name} · 先看影响</b><span className="f1" /><button type="button" className="u-btn sm ghost" onClick={onClose}>关闭</button></div>
      <div className="sub mt8">改的是 <b>项目全景 › 干系人</b>（唯一源头），确认后全平台跟着变。已收记录保留，标“来源部门已退出调研”；停用不删除，修订记录可查。</div>
      {err && <div className="err" role="alert">{err}</div>}
      {!pv && !err && <div className="sub mt8">正在算影响…</div>}
      {pv && <ImpactTable impacts={done ? done.impacts : pv.impacts} label="停用影响" />}
      {pv && !done && (
        <div className="row g8 mt8"><span className="f1" />
          <button type="button" className="u-btn sm" onClick={onClose}>取消</button>
          <button type="button" className="u-btn pri sm" disabled={busy} onClick={confirm}>确认停用</button>
        </div>
      )}
      {done && <div className="sub mt8" role="status">{name} 已停用：全景 › 干系人 记“已退出调研”；场次取消、问卷作废、相关段落出“需更新”</div>}
    </div>
  );
}

export function SourceMapPanel({ code, data, onChanged }) {
  const [retire, setRetire] = useState("");
  if (!data) return null;
  const deps = data.departments || [];
  return (
    <section aria-label="信息源地图">
      <div className="pnl pad mb8">
        <div className="sb"><span className="cap">五条同步规则</span><span className="sub">一处为源、就地可改、改前看影响、改后自动传、停用不删除</span></div>
        <RuleSteps rules={data.rules || []} />
      </div>
      <div className="pnl pad mb8" aria-label="干系人部门">
        <div className="sb"><span className="cap">客户部门与接口人</span><span className="sub">调研准备矩阵的列从这里读；启动会回流写入</span></div>
        {!deps.length && <div className="sub mt8">还没有部门：在“干系人 › 客户部门与接口人”一行填一个“部门｜接口人”，或确认启动会回流</div>}
        <ul className="lst mt8">
          {deps.map((d) => (
            <li key={d.name} className="row g8" data-dept={d.name}>
              <b>{d.name}</b><span className="sub">{d.contact || "接口人待补"}</span>
              {d.active ? <StatusChip tone="ok">参与调研</StatusChip> : <StatusChip tone="muted">{d.note || "已退出调研"}</StatusChip>}
              <span className="f1" />
              {d.active && <button type="button" className="u-btn sm" onClick={() => setRetire(d.name)}>停用</button>}
            </li>
          ))}
        </ul>
        {retire && <RetireDialog key={retire} code={code} name={retire} onClose={() => setRetire("")} onDone={onChanged} />}
      </div>
      <div className="pnl pad">
        <div className="sb"><span className="cap">信息源地图</span><span className="sub">{(data.classes || []).length} 类主数据</span></div>
        <div className="tbl-wrap">
          <table className="tbl" aria-label="13 类主数据">
            <thead><tr><th>主数据</th><th>唯一源头</th><th>还能在哪改（回写源头）</th><th>谁跟着变</th><th>怎么传</th></tr></thead>
            <tbody>
              {(data.classes || []).map((c) => (
                <tr key={c.name}>
                  <td><b>{c.name}</b></td><td>{c.source}</td><td className="sub">{c.edit_at || "—"}</td>
                  <td className="sub">{c.downstream}</td>
                  <td><span className="row g6"><ModeChips modes={c.modes} />{c.note && <span className="sub">{c.note}</span>}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
