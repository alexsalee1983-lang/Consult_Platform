// 六期 E7（issue 1530，总成 v3.5 5.3 附录 B 4）：今日场次——驾驶舱与我的任务进调研助手（现场调研 › 场次，按场次类型定模式）。
// 数据只来自 GET /api/research/today（我所在项目、北京时间今天、不含已取消）；没有场次时不占位。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import RelLink from "./RelLink.jsx";

export function todayRows(items, project) {
  return (items || []).filter((x) => !project || x.project === project);
}

export default function TodaySessions({ project = "" }) {
  const [items, setItems] = useState(null);
  useEffect(() => {
    let live = true;
    api.todaySessions().then((r) => { if (live) setItems(r.items || []); }).catch(() => { if (live) setItems([]); });  // 可忽略：取不到就不出这一块
    return () => { live = false; };
  }, []);
  const rows = todayRows(items, project);
  if (!rows.length) return null;
  return (
    <section className="pnl pad mt8" aria-label="今日场次">
      <div className="row g8"><b>今日场次</b><span className="sub">{rows.length} 场 · 点进调研助手对应模式</span></div>
      <ul className="lst mt6">
        {rows.map((x) => (
          <li key={`${x.project}-${x.id}`} className="sb" data-session={x.id}>
            <span>{!project && <span className="mono">{x.project} · </span>}{x.dept || "未定部门"}{x.role_layer ? ` · ${x.role_layer}` : ""}
              {" "}<span className="u-chip c-n">{x.mode_name}</span>{" "}<span className="sub">{x.status_name}</span></span>
            <RelLink to={x.href}>进调研助手</RelLink>
          </li>
        ))}
      </ul>
    </section>
  );
}
