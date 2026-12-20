// 六期 E5（issue 1514）：调研准备 › 信息源地图（取证计划的矩阵视图；总成 v3.5 5.12.2、5.13.2，附录 B #17、#18）。
// 满宽：矩阵占满子版面，行高统一、列宽均分（超过 8 个部门横向滚动、冻结首列）；列头只放部门名（接口人在发放页签）。
// 五态细条在矩阵上方，点某段即筛出对应行（写地址 ?st=）。行可标“不适用”须写理由并留痕；增删行只走全景 › 变更，
// 部门只在项目全景 › 组织架构增删（“+ 部门”跳过去，办完回跳）。
// issue 1687（演示 v10 p59MxMine / p59MxReset）：点格子轮换 主责 → 印证 → 无，人改的格存后端（Agent 版本另存，虚线框标出）；
// “查看我的改动 · N 格”逐格恢复，“一键恢复 Agent 版本”整表丢弃人改格。
// 六期 A250（总成 2.7）：有缓存先渲染、后台刷新；标不适用 / 恢复适用乐观更新，失败回滚；超过 100 行只渲染可见行。
import { memo, useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { api, peek } from "../api.js";
import { optimistic, useVirtual } from "../speed.js";
import { LoadFail, Loading } from "./common.jsx";
import { EmptyState, RelLink } from "./kit.jsx";
import { SampleEntry } from "./SampleView.jsx";

export const STATE_COLOR = { todo: "var(--tx3)", answered: "var(--cyan)", proven: "var(--ok)", conflict: "var(--crim)", followup: "var(--amber)" };
const px = (n) => `${n}px`;
const ROLE = { lead: "主责", witness: "印证" };
const CHECK = { gap: "没有部门取证", few_depts: "不足两个部门" };
const NEXT_ROLE = { "": "lead", lead: "witness", witness: "" };
const roleName = (r) => ROLE[r] || "无";

// issue 1803（附录 F.2，AC-p59-survey-prep-02）：空态“看示例（BANK-A）”用的只读示例地图。纯前端静态虚拟数据，不调后端、不进任何真实计数。
export const SAMPLE_MAP = {
  departments: ["信息科技部", "风险管理部", "运营管理部"],
  rows: [
    { control: "ORG.01", domain: "安全组织", cells: [["lead", "问谈"], ["witness", "料"], ["", ""]] },
    { control: "RSK.01", domain: "风险管理", cells: [["witness", "问"], ["lead", "谈料"], ["", ""]] },
    { control: "OPS.01", domain: "安全运维", cells: [["lead", "谈看验"], ["", ""], ["witness", "问"]] },
  ],
};
function SampleMapView() {
  return (
    <div className="tbl-wrap">
      <table className="tbl mx" aria-label="示例信息源地图">
        <thead><tr><th scope="col">控制项</th>{SAMPLE_MAP.departments.map((n) => <th key={n} scope="col">{n}</th>)}</tr></thead>
        <tbody>{SAMPLE_MAP.rows.map((r) => (
          <tr key={r.control}><th scope="row" className="mx-rh"><div className="mono">{r.control}</div><div className="sub">{r.domain}</div></th>
            {r.cells.map(([role, ways], i) => (
              <td key={SAMPLE_MAP.departments[i]} className={`mx-c ${role || "none"}`}>
                {role && <span className="mx-role">{ROLE[role]}</span>}{ways && <span className="mx-way mono">{ways}</span>}</td>))}</tr>))}
        </tbody>
      </table>
    </div>
  );
}
const sample = <SampleEntry what="信息源地图"><SampleMapView /></SampleEntry>;

export function editedCells(d) {
  return (d?.rows || []).filter((r) => !r.na).flatMap((r) => r.cells.filter((x) => x.edited).map((x) => ({ control: r.control, ...x })));
}

function MinePanel({ cells, busy, onRestore, onClose }) {
  return (
    <div className="pnl pad mt8 mb8" role="dialog" aria-label="我的改动">
      <div className="row g8"><b>我的改动 · {cells.length} 格</b><span className="f1" /><button type="button" className="u-btn sm" onClick={onClose}>关闭</button></div>
      {cells.length ? (
        <div className="mt8"><div className="tbl-wrap">
          <table className="tbl" aria-label="我的改动格">
            <thead><tr><th align="left">控制项</th><th align="left">部门</th><th align="left">Agent 版本</th><th align="left">现在</th><th /></tr></thead>
            <tbody>{cells.map((x) => (
              <tr key={`${x.control}-${x.dept}`}><td className="mono">{x.control}</td><td>{x.dept}</td><td>{roleName(x.agent_role)}</td><td>{roleName(x.role)}</td>
                <td><button type="button" className="u-btn sm" disabled={busy} onClick={() => onRestore(x.control, x.dept)}>恢复</button></td></tr>))}
            </tbody>
          </table>
        </div></div>
      ) : <div className="sub mt8">没有改过的格，矩阵就是 Agent 版本。</div>}
    </div>
  );
}

export function StateBar({ states, at, onPick }) {
  const tot = states.reduce((a, s) => a + s.n, 0);
  let x = 0;
  return (
    <div className="mx-bar" aria-label="取证计划五态">
      <svg viewBox="0 0 100 4" width="100%" height="6" preserveAspectRatio="none" role="img"
        aria-label={states.map((s) => `${s.name} ${s.n}`).join(" · ")}>
        <rect x="0" y="0" width="100" height="4" fill="var(--s3)" />
        {tot > 0 && states.filter((s) => s.n).map((s) => {
          const w = (s.n / tot) * 100;
          const el = <rect key={s.key} x={x} y="0" width={w} height="4" fill={STATE_COLOR[s.key]} />;
          x += w;
          return el;
        })}
      </svg>
      <div className="row g10 mt6">
        {states.map((s) => (
          <button key={s.key} type="button" className={`mx-seg${at === s.key ? " on" : ""}`} aria-pressed={at === s.key}
            onClick={() => onPick(at === s.key ? "" : s.key)}>
            <svg width="8" height="8" aria-hidden="true"><rect width="8" height="8" fill={STATE_COLOR[s.key]} /></svg> {s.name} {s.n}
          </button>
        ))}
      </div>
    </div>
  );
}

function RowHead({ r, busy, onNa, onUndo }) {
  const [open, setOpen] = useState(false);
  const [why, setWhy] = useState("");
  return (
    <th scope="row" className={`mx-rh${r.check ? " bad" : ""}${r.na ? " na" : ""}`}>
      <div className="mono">{r.control}</div>
      <div className="sub">{r.domain}{r.na ? "" : ` · ${r.questions} 题`}</div>
      {r.check && <div className="sub mx-warn">{CHECK[r.check]}</div>}
      {r.na ? (
        <>
          <div className="sub">不适用：{r.na_reason}</div>
          <button type="button" className="u-btn sm" disabled={busy} onClick={onUndo}>恢复适用</button>
        </>
      ) : open ? (
        <form onSubmit={(e) => { e.preventDefault(); if (why.trim()) onNa(why.trim()); }}>
          <label className="sub" htmlFor={`na-${r.control}`}>不适用理由（留痕）</label>
          <textarea id={`na-${r.control}`} className="mx-why" value={why} maxLength={200} onChange={(e) => setWhy(e.target.value)} />
          <div className="row g6">
            <button type="submit" className="u-btn sm" disabled={busy || !why.trim()}>标不适用</button>
            <button type="button" className="u-btn sm" onClick={() => setOpen(false)}>取消</button>
          </div>
        </form>
      ) : (
        <button type="button" className="u-btn sm" onClick={() => setOpen(true)}>标不适用</button>
      )}
    </th>
  );
}

// 渲染块拆分（A250）：一行一个记忆化块，乐观更新改一行时其余行不重渲染
const MapRow = memo(function MapRow({ r, busy, onMark, onCell }) {
  return (
    <tr className={r.na ? "na" : ""}>
      <RowHead r={r} busy={busy} onNa={(why) => onMark(r.control, true, why)} onUndo={() => onMark(r.control, false, "")} />
      {r.cells.map((x) => (
        <td key={x.dept} className={`mx-c ${x.role || "none"}${x.edited ? " ed" : ""}`}
          title={x.edited ? `人改过 · Agent 版本：${roleName(x.agent_role)}` : undefined}>
          <button type="button" className="mx-cb" disabled={busy || r.na} aria-label={`${r.control} ${x.dept} ${roleName(x.role)}，点击改为${roleName(NEXT_ROLE[x.role || ""])}`}
            onClick={() => onCell(r.control, x.dept, NEXT_ROLE[x.role || ""])}>
            {x.role && <span className="mx-role">{ROLE[x.role]}</span>}
            {x.ways.length > 0 && <span className="mx-way mono">{x.ways.join("")}</span>}
          </button>
        </td>
      ))}
    </tr>
  );
});

export default function EvidenceMap({ code, base }) {
  const [params, setParams] = useSearchParams();
  const [d, setD] = useState(() => peek(`/api/projects/${encodeURIComponent(code)}/survey/prep/map`) || null);
  const [bad, setBad] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const load = useCallback(() => {
    setBad(false);
    Promise.resolve().then(() => api.prepMap(code)).then(setD).catch(() => setBad(true));
  }, [code]);
  useEffect(load, [load]);
  const st = params.get("st") || "";
  const pick = (k) => { const n = new URLSearchParams(params); if (k) n.set("st", k); else n.delete("st"); setParams(n, { replace: true }); };
  // 乐观更新：该行先变，服务端返回整张图再覆盖；失败回滚到提交前
  const dRef = useRef(d);
  dRef.current = d;
  const mark = useCallback((control, na, why) => {
    setBusy(true); setErr("");
    optimistic({
      prev: dRef.current, set: setD, page: `/project/${code}/prep/map`, action: "map.na",
      commit: () => (na ? api.prepMapNa(code, control, why) : api.prepMapNaUndo(code, control)),
      apply: (x) => ({ ...x, rows: x.rows.map((r) => (r.control === control ? { ...r, na, na_reason: why } : r)) }),
    }).then((r) => { if (!r.ok) setErr(r.message); }).finally(() => setBusy(false));
  }, [code]);
  const [panel, setPanel] = useState("");
  const call = useCallback((fn) => {
    setBusy(true); setErr("");
    Promise.resolve().then(fn).then((x) => { setD(x); return x; })
      .catch((e) => setErr(e?.message || "没有保存，请重试")).finally(() => setBusy(false));
  }, []);
  const onCell = useCallback((control, dept, role) => call(() => api.prepMapCell(code, control, dept, role)), [call, code]);
  const onRestore = (control, dept) => call(() => api.prepMapCellRestore(code, control, dept));
  const rows = !d ? [] : st ? d.rows.filter((r) => !r.na && r.state === st) : d.rows;
  const v = useVirtual(rows.length, { rowH: 72, height: 640 });
  if (bad && !d) return <LoadFail onRetry={load} />;
  if (!d) return <Loading />;
  const s = d.summary;
  return (
    <section className="mx-wrap" aria-label="信息源地图">
      <StateBar states={d.states} at={st} onPick={pick} />
      <div className="row g10 mt8 mb8">
        <span className="cap">信息源地图 · 控制项 × 部门</span>
        <span className="mx-sp" />
        <button type="button" className="u-btn sm" aria-expanded={panel === "mine"} onClick={() => setPanel(panel === "mine" ? "" : "mine")}>
          查看我的改动 <em>{editedCells(d).length}</em></button>
        <button type="button" className="u-btn sm" aria-expanded={panel === "reset"} onClick={() => setPanel(panel === "reset" ? "" : "reset")}>一键恢复 Agent 版本</button>
        <RelLink to={`${base}/p0-facts`}>+ 部门（项目全景 › 组织架构）</RelLink>
        <RelLink to={`${base}/change`}>增删控制项走变更</RelLink>
      </div>
      {panel === "mine" && <MinePanel cells={editedCells(d)} busy={busy} onRestore={onRestore} onClose={() => setPanel("")} />}
      {panel === "reset" && (
        <div className="pnl pad mt8 mb8" role="dialog" aria-label="一键恢复 Agent 版本">
          <b>一键恢复 Agent 版本</b>
          <div className="note mt6">整表恢复为 Agent 定义；你改过的 {editedCells(d).length} 格丢弃。也可在“查看我的改动”里逐格恢复。</div>
          <div className="row g6 mt8">
            <button type="button" className="u-btn sm" onClick={() => setPanel("")}>取消</button>
            <button type="button" className="u-btn sm danger" disabled={busy || !editedCells(d).length}
              onClick={() => { setPanel(""); call(() => api.prepMapReset(code)); }}>整表恢复</button>
          </div>
        </div>
      )}
      {err && <div className="err sub mb8" role="alert">{err}</div>}
      {bad && <div className="sub mb8" role="status">没加载出来 · 显示上次的数据 · <button type="button" className="u-btn sm" onClick={load}>重试</button></div>}
      {!d.departments.length ? (
        <EmptyState title="还没有部门" action={<div className="row"><RelLink to={`${base}/p0-facts`}>去登记部门 →</RelLink>{sample}</div>}>
          信息源地图定每个控制项找哪些部门、用什么方式取证。先在项目全景 › 干系人登记客户部门，矩阵的列从那里读。</EmptyState>
      ) : !d.rows.length ? (
        <EmptyState title="还没有控制项" action={sample}>
          信息源地图定每个控制项找哪些部门、用什么方式取证。先在问卷页生成问卷清单，矩阵的行按题目的控制项排。</EmptyState>
      ) : (
        <div className="tbl-wrap" {...v.box}>
          <table className={`tbl mx${d.departments.length > 8 ? " wide" : ""}`} aria-label="信息源地图矩阵">
            <colgroup><col className="mx-c0" />{d.departments.map((n) => <col key={n} />)}</colgroup>
            <thead><tr><th scope="col">控制项</th>{d.departments.map((n) => <th key={n} scope="col">{n}</th>)}</tr></thead>
            <tbody>
              {v.padTop > 0 && <tr aria-hidden="true" className="vpad" style={{ "--vpad": px(v.padTop) }} />}
              {rows.slice(v.start, v.end).map((r) => <MapRow key={r.control} r={r} busy={busy} onMark={mark} onCell={onCell} />)}
              {v.padBottom > 0 && <tr aria-hidden="true" className="vpad" style={{ "--vpad": px(v.padBottom) }} />}
            </tbody>
          </table>
        </div>
      )}
      <div className="note mt8" role="status">
        实时检查：{s.rows} 个控制项{s.na ? ` · 不适用 ${s.na}` : ""}{s.edited ? ` · 人改 ${s.edited} 格` : ""}
        {s.gaps || s.few_depts
          ? <span className="mx-warn">{s.gaps ? ` · ${s.gaps} 项没有部门取证` : ""}{s.few_depts ? ` · ${s.few_depts} 项不足两个部门` : ""}</span>
          : " · 每项 ≥2 个部门、有主责"}
      </div>
      <div className="sub mt6">问 问卷 · 谈 访谈 · 看 观察 · 料 资料 · 验 技术验证。接口人与联系方式在发放页签。</div>
    </section>
  );
}
