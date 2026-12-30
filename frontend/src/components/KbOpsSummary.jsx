// #2443（v10 kopsk 页头）：知识运营各页签之上常驻“进展汇总 · 只读”四数。取数复用 /api/kb/stats 与健康总览对账，
// 不加接口；口径同运营指标页签（护栏抽检与自动发布暂停门禁同源，依据层可用率为健康总览默认组合）。
// #2454：本周入库副行带最近一个入库批次（入库批次页签同一编号 = 任务号；批次表只限知识管理员，取不到只写“近 7 天发布”）。
// 专家一致率口径未定，与运营指标、指标看板一致标“口径待定”，不编数字。取不到只显示“—”，不挡页签。
import { useEffect, useState } from "react";
import { api } from "../api.js";

const pct = (n, d) => (d ? `${Math.round((n / d) * 1000) / 10}%` : "—");

export default function KbOpsSummary() {
  const [s, setS] = useState({});
  const [ov, setOv] = useState({});
  const [batch, setBatch] = useState(null);
  useEffect(() => {
    api.kbBatches().then((xs) => setBatch((xs || []).find((b) => b.job_id && b.status === "done")?.job_id ?? null))
      .catch(() => setBatch(null));
    api.kbOpsMetrics().then(setS).catch(() => setS({}));
    api.kbHealthOverview().then(setOv).catch(() => setOv({}));
  }, []);
  const g = s?.guard_spot;
  const tiles = [
    ["本周入库", s?.published_7d ?? "—", batch ? `近 7 天发布 · 批次 ${batch}` : "近 7 天发布"],
    ["护栏抽检不通过率", g?.checked ? pct(g.failed, g.checked) : "—", "近 30 天"],
    ["依据层可用率", ov?.basis_rate == null ? "—" : `${ov.basis_rate}%`, "与健康总览同一口径"],
    ["专家一致率", "—", "口径待定"],
  ];
  return (
    <section className="mb8" aria-label="进展汇总">
      <div className="cap">进展汇总 · 只读</div>
      <div className="kpis">
        {tiles.map(([cap, n, d]) => (
          <div key={cap} className="u-kpi"><span className="cap">{cap}</span><span className="n">{n}</span><span className="d">{d}</span></div>
        ))}
      </div>
    </section>
  );
}
