// 六期 #1586（总成 v3.5 6.0 第 1 条）：知识中心各页第二层“待你处理（N）”。只给本人；卡点开同我的任务；
// 无待办写“无事可做 · 下一步：…”；取不到时一行提示 + 重试（F.2），不挡本页主体。
// issue 2370（总成 6.0 第 1 条）：领域页传入本域缺口（只读引用 kbGapBoard / domainGaps，不新算），追加“本域缺口 N”，最多 5 条。
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { pendingFor } from "../kbPending.js";
import RelLink from "./RelLink.jsx";

const GAP_MAX = 5;
function DomainGapsBlock({ gaps }) {
  if (!gaps?.length) return null;
  const more = gaps.length - GAP_MAX;
  return (
    <div className="mt8" data-testid="pending-dgaps">
      <strong>本域缺口 {gaps.length}</strong>
      <ul className="lst mt8">
        {gaps.slice(0, GAP_MAX).map((g, i) => (
          <li key={g.id} className="todo" style={{ "--i": i }}>
            <Link to={`/kb/gaps?gap=${g.id}&scope=all`}>G-{String(g.id).padStart(3, "0")} {g.need}{g.layer ? ` · ${g.layer}` : ""}</Link>
            {g.what?.length > 0 && <span className="sub mono"> {g.what.join(" ")}</span>}
          </li>
        ))}
      </ul>
      {more > 0 && <div className="mt8"><RelLink to="/kb/gaps">还有 {more} 张</RelLink></div>}
    </div>
  );
}

export default function KbPending({ page, domainGaps }) {
  const [tasks, setTasks] = useState(undefined);
  const load = useCallback(() => {
    setTasks(undefined);
    Promise.resolve().then(() => api.myTasks({ brief: true })).then((d) => setTasks(d?.tasks || [])).catch(() => setTasks(null));
  }, []);
  useEffect(load, [load]);
  if (tasks === undefined) return <section className="pnl pad mb8 kb-pending" aria-label="待你处理" aria-busy="true"><span className="sub">待你处理 …</span></section>;
  if (tasks === null) {
    return (
      <section className="pnl pad mb8 kb-pending" aria-label="待你处理">
        <span className="sub">待你处理暂时取不到</span> <button type="button" className="u-btn sm" onClick={load}>重试</button>
        <DomainGapsBlock gaps={domainGaps} />
      </section>
    );
  }
  const p = pendingFor(page, tasks);
  if (!p) return domainGaps?.length ? <section className="pnl pad mb8 kb-pending" aria-label="待你处理"><DomainGapsBlock gaps={domainGaps} /></section> : null;
  return (
    <section className="pnl pad mb8 kb-pending" aria-label="待你处理">
      <div className="sb wrap">
        <strong>待你处理（{p.total}）</strong>
        {p.groups.length > 0 && <span className="sub">{p.groups.map((g) => `${g.name} ${g.count}`).join(" · ")}</span>}
        {p.total > 0 && p.label && <span className="sub">{p.label}</span>}
      </div>
      {p.total === 0 ? <div className="sub mt8">无事可做 · 下一步：{p.next}</div> : (
        <ul className="lst mt8">
          {p.shown.map((t, i) => (
            <li key={`${t.kind}-${t.ref_id}`} className="todo" style={{ "--i": i }}>
              <Link to={t.link || "/my-tasks"}>{t.title}</Link>
              {t.count > 1 && <span className="sub">共 {t.count} 条</span>}
            </li>
          ))}
        </ul>
      )}
      {p.more > 0 && <div className="mt8"><RelLink to="/my-tasks">还有 {p.more} 张</RelLink></div>}
      <DomainGapsBlock gaps={domainGaps} />
    </section>
  );
}
