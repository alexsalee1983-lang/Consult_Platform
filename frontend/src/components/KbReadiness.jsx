// 六期 工序 v2 6.1（issue 1502）：项目全景右栏 · 知识准备度（原知识预检）。
// 交付件 × 章节热力格（绿可写 / 琥珀短板 / 猩红无知识，一色一义）+ 补齐期限时间轴（各缺口补齐期限与起草日），
// 下方只列需要顾问动手的补齐卡。数据取 /api/projects/{code}/kb-precheck，不新增接口；逐章明细在 立项 › 预检。
import { useAuth } from "../auth.jsx";
import { fillLink, fillTimeline, handCards, HEAT, heatRows } from "../gate0.js";
import { mmdd } from "../kbWritable.js";
import RelLink from "./RelLink.jsx";

const CELL = 12, GAP = 3, LEFT = 74;

function Heat({ rows }) {
  const cols = Math.max(1, ...rows.map((r) => r.cells.length));
  const w = LEFT + cols * (CELL + GAP), h = rows.length * (CELL + GAP);
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width="100%" role="img" aria-label="交付件 × 章节热力格" className="mt8 ch-main">
      {rows.map((r, i) => (
        <g key={r.deliv}>
          <text x="0" y={i * (CELL + GAP) + CELL - 2} fill="var(--tx2)" fontSize="9">{r.name}</text>
          {r.cells.map((c, j) => (
            <rect key={c.key} className="kr-cell" data-status={c.status} x={LEFT + j * (CELL + GAP)} y={i * (CELL + GAP)}
              width={CELL} height={CELL} rx="2" fill={HEAT[c.status][0]}>
              <title>{`${c.name} · ${HEAT[c.status][1]}`}</title>
            </rect>
          ))}
        </g>
      ))}
    </svg>
  );
}

function Timeline({ points }) {
  if (!points.length) return null;
  const t = points.map((p) => Date.parse(p.day));
  const lo = Math.min(...t), span = Math.max(...t) - lo || 1;
  const x = (d) => 8 + ((Date.parse(d) - lo) / span) * 184;
  return (
    <svg viewBox="0 0 200 34" width="100%" role="img" aria-label="补齐期限时间轴" className="mt8">
      <line x1="8" y1="12" x2="192" y2="12" stroke="var(--s3)" strokeWidth="2" />
      {points.map((p) => (
        <g key={p.day} className="kr-pt" data-kind={p.kind}>
          {p.kind === "draft"
            ? <rect x={x(p.day) - 4} y="8" width="8" height="8" fill="var(--tx)" />
            : <circle cx={x(p.day)} cy="12" r="4" fill="var(--tx2)" />}
          <text x={x(p.day)} y="30" textAnchor="middle" fill="var(--tx3)" fontSize="8">{mmdd(p.day)}</text>
          <title>{p.kind === "draft" ? `起草日 ${p.day}` : `${p.n} 项补齐期限 ${p.day}`}</title>
        </g>
      ))}
    </svg>
  );
}

export default function KbReadiness({ code, pre, user: userProp }) {
  const auth = useAuth();
  const user = userProp || auth?.user;
  const link = `/project/${encodeURIComponent(code)}/p0-facts?view=kb`;   // issue 2013：预检并入项目全景
  if (!pre) return <section className="pnl pad mb8" aria-label="知识准备度"><div className="cap">知识准备度</div><div className="sub mt8">正在取数…</div></section>;
  if (!pre.defined) {
    return (
      <section className="pnl pad mb8" aria-label="知识准备度"><div className="cap">知识准备度</div>
        <div className="sub mt8">本产品还没有定义章节知识需求，不计缺口。</div></section>
    );
  }
  const rows = heatRows(pre);
  const cards = handCards(pre);
  return (
    <section className="pnl pad mb8" aria-label="知识准备度">
      <div className="sb"><span className="cap">知识准备度</span><RelLink to={link}>逐章看 →</RelLink></div>
      <div className="row g6 sub mt8">
        {Object.entries(HEAT).map(([k, [c, n]]) => (
          <span key={k} className="row g6"><svg width="10" height="10" aria-hidden="true"><rect width="10" height="10" rx="2" fill={c} /></svg>{n}</span>
        ))}
      </div>
      <Heat rows={rows} />
      <Timeline points={fillTimeline(pre)} />
      <div className="sub">圆点 = 补齐期限，方块 = 起草日</div>
      {cards.length > 0 && (
        <ul className="lst mt8" aria-label="需要你动手的补齐">
          {cards.map((c) => <li key={c.key} data-key={c.key}><b>{c.name}</b> <span className="sub">{c.status && <span data-testid="gap-status">{c.status} · </span>}{c.what}{c.by ? `，${mmdd(c.by)} 前` : ""}</span> <RelLink to={fillLink(c, user)}>去补齐</RelLink></li>)}
        </ul>
      )}
    </section>
  );
}
