// issue 1801（负责人 12-20 拍板选 A）：驾驶舱关口卡只给入口——总成附录 C 驾驶舱三行。
// “看条件”（项目成员）→ 关口清单弹框（只读，条件逐项、缺项带链接）；“放行”（项目经理）条件全满足才可点，跳对应节点页去放行，
// 否则置灰并列缺项（issue 2473：缺项逐条带“去处理”链接，悬停写去哪补，2.11）；“登记变更”（项目经理）跳交付管理 › 变更。跳转用 RelLink，自动带回跳。
// 当前关口 = 有已放行但条件被推翻的先取它（需更新）；否则关口 0 未放行取关口 0，再按 ① → ② → 可选关口 → ③ 取第一个未放行的。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import Drawer from "./Drawer.jsx";
import { gateReady } from "../gate0.js";
import GateChecklist from "./GateChecklist.jsx";
import { StatusChip } from "./kit.jsx";
import RelLink from "./RelLink.jsx";

const ORDER = ["1", "2", "opt-n4", "3"];

export function currentGate(g0, gv) {
  const g0v = g0 ? [{ id: "0", name: "关口 0", title: "立项内部放行", page: "p0-facts", checks: g0.checks || [], released: g0.released || null }] : [];
  const list = (gv?.gates || []).slice().sort((a, b) => ORDER.indexOf(a.id) - ORDER.indexOf(b.id)).map((x) => ({ ...x, page: x.meeting }));
  // issue 2329（总成 2.12 ②）：已放行但条件被推翻的关口优先显示“需更新”，不再当已过跳过
  const stale = [...g0v, ...list].find((x) => x.released && (x.checks || []).length && !gateReady(x.checks));
  if (stale) return { ...stale, stale: true };
  if (g0v.length && !g0.released) return g0v[0];
  return list.find((x) => !x.released) || null;
}

export default function GateCard({ code }) {
  const [g0, setG0] = useState(null);
  const [gv, setGv] = useState(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    api.gate0(code).then(setG0).catch(() => {});   // 可忽略：关口卡只是入口，取不到不显示
    api.gates(code).then(setGv).catch(() => {});   // 可忽略：同上
  }, [code]);
  const close = useCallback(() => setOpen(false), []);
  if (!g0 || !gv) return null;
  const base = `/project/${encodeURIComponent(code)}`;
  const pm = (gv.allowed_actions || []).includes("edit_map");
  const g = currentGate(g0, gv);
  const miss = (g?.checks || []).filter((c) => !c.met);
  const ready = g && !miss.length;
  return (
    <section className="pnl pad mt8" aria-label="关口卡">
      <div className="row g8">
        <b>关口：{g ? `${g.name} · ${g.title}` : "已全部放行"}</b>
        {g && <StatusChip tone={ready ? "ok" : "warn"}>{g.stale ? "已放行 · 条件被推翻，需更新" : ready ? "可放行" : `未满足 ${miss.length} 项`}</StatusChip>}
        <span className="f1" />
        {g && <button type="button" className="u-btn sm" onClick={() => setOpen(true)}>看条件</button>}
        {g && pm && !g.stale && (ready
          ? <RelLink to={`${base}/${g.page}`}>放行（去节点页）</RelLink>
          : <button type="button" className="u-btn sm" disabled title={`还差：${miss.map((c) => c.label).join("、")}；去哪补见下方缺项链接或“看条件”`}>放行</button>)}
        {pm && <RelLink to={`${base}/change`}>登记变更</RelLink>}
      </div>
      {g?.stale && <div className="sub mt6" aria-label="被推翻条件">被推翻：{miss.map((c) => c.label).join("、")} · <RelLink to={`${base}/${g.page}`}>去节点页更新</RelLink></div>}
      {g && pm && !ready && !g.stale && <div className="sub mt6" aria-label="放行缺项">还差：{miss.map((c, i) => (
        <span key={c.key}>{i ? "、" : ""}{c.label}{c.to && <> <RelLink to={`${base}/${c.to}`}>{c.to_label || "去处理"}</RelLink></>}</span>
      ))}</div>}
      <div className="sub mt6">驾驶舱只给入口：放行在对应节点页，变更在交付管理 › 变更</div>
      {open && g && (
        <Drawer title={`${g.name} · 条件`} onClose={close} more={{ to: `${base}/${g.page}`, label: "去节点页" }}>
          <GateChecklist code={code} title={`${g.name} · ${g.title}`} checks={g.checks} released={g.released} readonly />
        </Drawer>
      )}
    </section>
  );
}
