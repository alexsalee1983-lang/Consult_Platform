// 驾驶舱四页统一版式（五期 A75，示意 design/screens/26）：输入、需求、分析、输出四页共用。
// ① 状态一行：当前关口 + 待确认 / 已确认 / 需更新 / 已冻结计数；② 待你做：只放专家要做的事，条目与左栏待办数、
// 全景“待我处理”同一来源（cockpit/view.js cockpitTodos）；③ 页面正文；④ 记录区默认折叠。Agent 与后台过程不上页面。
// 六期 A197：⑤ 项目动态默认折叠，只出结果与自动推进的规则、原因（不出 Agent 内部过程）。
import { Link } from "react-router";
import { groupSign, pmGates, segTodos, STATES } from "../cockpit/view.js";
import { LoadFail } from "./common.jsx";
import GateSign from "./GateSign.jsx";
import Timeline from "./Timeline.jsx";
import { useCockpit } from "../cockpit/useCockpit.js";

// 全景里的确认卡在全景抽屉里办：带 focus 回全景直接打开
const href = (base, t) => (t.target.startsWith("drawer:") ? `${base}?focus=${encodeURIComponent(t.target.slice(7))}` : t.target);

// own：页面已取到的数据（desk 判断台、orders 变更单、revs 修订指令），传进来就不重复取
// gates：输出页的关口合签状态（A76），同关口的待签署合成一行，签完回调 onSigned
export default function CockpitDesk({ code, seg, counts, queue, records, desk, own, gates, onSigned, children }) {
  const { items, gate, failed, retry } = useCockpit(code, undefined, { ...own, ...(desk ? { desk } : {}) });
  const { waiting, drop } = pmGates(gates);   // 六期 F1：自己签不了的关口不进“待你做”，改放状态行
  const mine = segTodos(items, seg).filter((t) => !drop.has(t.id));
  const base = `/project/${encodeURIComponent(code)}`;
  return (
    <div className="desk" data-desk={seg}>
      <div className="pnl pad sb" aria-label="状态">
        <span className="row g8">
          <span className="cap">关口</span><b>{gate ? `关口 ${gate.n} · ${gate.name}` : "—"}</b>
        </span>
        <span className="row g6 wrap">
          {STATES.map(([k, label, cls]) => (
            <span key={k} className={`u-chip ${cls}`} data-count={k}>{label} <span className="mono">{counts?.[k] || 0}</span></span>
          ))}
          {waiting.map((g) => <span key={g.phase} className="u-chip c-n" data-wait-gate={g.phase}>关口 {g.phase + 1} 待项目经理签署</span>)}
        </span>
      </div>

      <section className="pnl pad" aria-label="待你做">
        <div className="sb">
          <h2 className="h2">待你做 <span className="mono" data-n>{mine.length}</span></h2>
          <span className="sub">只列要你做的事；平台已做的不在这里</span>
        </div>
        {failed.length > 0 && <LoadFail what="待办" onRetry={retry} />}
        {queue || (
          <ol className="lst g6">
            {groupSign(mine, gates).map(({ t, g }, i) => g ? <GateSign key={`gate:${g.phase}`} code={code} g={g} i={i} onSigned={onSigned} /> : (
              <li key={t.id} className="todo" style={{ "--i": i }}>
                <span className="u-chip c-a">{t.card_type || "待办"}</span>
                <span className="f1">{t.title}</span>
                <Link className="u-btn sm" to={href(base, t)}>去处理</Link>
              </li>
            ))}
            {mine.length === 0 && failed.length === 0 && <li className="sub">这一页没有待你做的事</li>}
          </ol>
        )}
      </section>

      {children}

      {records && (
        <details className="pnl pad" aria-label={records.title}>
          <summary>{records.title} <span className="mono">{records.n}</span></summary>
          {records.body}
        </details>
      )}

      <Timeline key={code} code={code} title="项目动态" />
    </div>
  );
}
