// #2443（v10 kopsk 页头）：知识运营各页签之上常驻“进展汇总 · 只读”四数。取数复用 /api/kb/stats 与健康总览对账，
// 不加接口；口径同运营指标页签（护栏抽检与自动发布暂停门禁同源，依据层可用率为健康总览默认组合）。
// #2454：本周入库副行带最近一个入库批次（入库批次页签同一编号 = 任务号；批次表只限知识管理员，取不到只写“近 7 天发布”）。
// #2456 B：专家一致率取 /api/kb/stats.expert_agreement.basis.rate（依据层家族 Agent 抽检与原审一致），与运营指标页签同源。
// issue 2617（v10.2 kopsk）：页头 系统 › 知识运营 · 知识管理员 + 状态条（OpsHead）；四数之后“工作区”+ 一行
// “待你处理：例外 N · 下发包异常 N · 投毒 N”（三项链到各页签）。三类计数取入库例外清单未处理项（与例外清单同源）。
// 取不到只显示“—”，不挡页签。
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { PageHeader } from "./kit.jsx";
import TimePoint from "./TimePoint.jsx";

const pct = (n, d) => (d ? `${Math.round((n / d) * 1000) / 10}%` : "—");
const excKind = (r) => r.group || (/pack/.test(r.kind || "") ? "pack" : /poison/.test(r.kind || "") ? "poison" : "exc");
export const OPS_LINKS = [["exc", "例外", "/kb/batches"], ["pack", "下发包异常", "/kb/sources#packs"], ["poison", "投毒", "/kb/poison"]];

function useExcCounts() {
  const [n, setN] = useState(null);
  useEffect(() => {
    api.kbIngestExceptions().then((d) => {
      const open = (d?.items || []).filter((r) => !r.done);
      setN(Object.fromEntries(OPS_LINKS.map(([k]) => [k, open.filter((r) => excKind(r) === k).length])));
    }).catch(() => setN(null));
  }, []);
  return n;
}

export function OpsHead() {
  const n = useExcCounts();
  return (
    <>
      <PageHeader cap="系统 · 知识管理员" title="知识运营" />
      <div className="row g8 wrap sub mb8" aria-label="状态条"><TimePoint className="u-chip c" />
        <span>{OPS_LINKS.map(([k, l]) => `${l} ${n ? n[k] : "—"}`).join(" · ")}</span></div>
    </>
  );
}

export default function KbOpsSummary() {
  const [s, setS] = useState({});
  const [ov, setOv] = useState({});
  const [batch, setBatch] = useState(null);
  const n = useExcCounts();
  useEffect(() => {
    api.kbBatches().then((xs) => setBatch((xs || []).find((b) => b.job_id && b.status === "done")?.job_id ?? null))
      .catch(() => setBatch(null));
    api.kbOpsMetrics().then(setS).catch(() => setS({}));
    api.kbHealthOverview().then(setOv).catch(() => setOv({}));
  }, []);
  const g = s?.guard_spot;
  const ea = s?.expert_agreement;
  const tiles = [
    ["本周入库", s?.published_7d ?? "—", batch ? `近 7 天发布 · 批次 ${batch}` : "近 7 天发布"],
    ["护栏抽检不通过率", g?.checked ? pct(g.failed, g.checked) : "—", "近 30 天"],
    ["依据层可用率", ov?.basis_rate == null ? "—" : `${ov.basis_rate}%`, "与健康总览同一口径"],
    ["专家一致率", ea?.basis?.rate == null ? "—" : `${ea.basis.rate}%`, `近 ${ea?.days ?? 30} 天`],
  ];
  return (
    <>
      <section className="mb8" aria-label="进展汇总">
        <div className="cap">进展汇总 · 只读</div>
        <div className="kpis">
          {tiles.map(([cap, v, d]) => (
            <div key={cap} className="u-kpi"><span className="cap">{cap}</span><span className="n">{v}</span><span className="d">{d}</span></div>
          ))}
        </div>
      </section>
      <div className="cap">工作区</div>
      <div className="row g6 wrap sub mb8" aria-label="待你处理一行">待你处理：
        {OPS_LINKS.map(([k, l, to], i) => (
          <span key={k}>{i > 0 && " · "}<Link to={to}>{l} {n ? n[k] : "—"}</Link></span>
        ))}
      </div>
    </>
  );
}
