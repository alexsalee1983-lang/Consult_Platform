import { useEffect, useState } from "react";
import { api } from "../api.js";

// 六期 #1152 D36：团队负载（54-v4 我的项目页底部面板，只给咨询业务负责人；可见性见 visibility.js teamLoad）。
// 平台没有按人人日记录，按平台内记录估算：进行中项目数 + 近 7 天人工审阅知识条目数；超常值标红并给一句分派建议。
function detail(r) {
  const parts = [];
  if (r.projects) parts.push(`项目 ${r.projects}${r.managing ? `（任项目经理 ${r.managing}）` : ""}`);
  if (r.reviews) parts.push(`本周审阅 ${r.reviews} 份`);
  return parts.join(" · ");
}

export default function TeamLoad() {
  const [data, setData] = useState(null);
  useEffect(() => { Promise.resolve().then(() => api.teamLoad()).then(setData).catch(() => setData(null)); }, []);
  if (!data) return null;
  const { rows, normal } = data;
  const over = rows.filter((r) => r.over);
  return (
    <section className="pnl" aria-label="团队负载" style={{ marginTop: 14 }}>
      <div className="row">
        <b>团队负载（本周）</b><span className="sp" />
        <span className="xs t3">按平台内记录估算，以本人确认数为准</span>
      </div>
      {rows.length === 0 && <div className="sub" style={{ marginTop: 6 }}>暂无进行中的项目或本周审阅记录。</div>}
      {rows.map((r) => (
        <div key={r.name} className="row xs" style={{ margin: "6px 0" }}>
          <span style={{ width: 96 }} className="mw0">{r.name}</span>
          <div className="bar" style={{ flex: 1, maxWidth: 420 }} role="meter" aria-valuenow={r.pct} aria-valuemin={0} aria-valuemax={100} aria-label={`${r.name} 负载`}>
            <i style={{ width: `${r.pct}%`, background: r.over ? "var(--crim)" : "var(--cyan)" }} />
          </div>
          <span className="t2 num">{detail(r)}{r.over && "（超常值）"}</span>
        </div>
      ))}
      <div className="xs t3" style={{ marginTop: 4 }}>
        {over.length
          ? `${over.map((r) => r.name).join("、")}超过常值（${normal.projects} 个项目或每周审阅 ${normal.reviews} 份），建议把新项目或审阅分给负载低的同事`
          : `常值：${normal.projects} 个进行中项目或每周审阅 ${normal.reviews} 份`}
      </div>
    </section>
  );
}
