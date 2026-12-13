import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";

// 六期 B72、B73、B61：新增槽位提议、槽位删减 / 降级、规则校准、黄金样例认可四类卡的计数小块，放在知识健康页。
// 六期 A156（走查 EX1、EX2）：健康总览只留计数，不再承担处理；每张卡从我的任务直达单卡处理页（pages/KbCard.jsx）。
// 只显示计数，不含检索原文和交付件正文；都没有时不显示。
export default function KbRuleCards() {
  const [n, setN] = useState(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    Promise.all([api.kbDiscovery(), api.kbCalibration(), api.kbGolden()])
      .then(([disc, cal, gold]) => setN((disc.proposals || []).length + (disc.changes || []).length
        + (cal.cards || []).length + (gold.cards || []).length))
      .catch((e) => setErr(e.message));
  }, []);
  if (err) return <div className="pnl pad err">{err}</div>;
  if (!n) return null;
  return (
    <div className="pnl pad sb" aria-label="需求与规则校准">
      <span className="sub">需求与规则校准：{n} 张待认可</span>
      <Link className="u-btn sm" to="/my-tasks">去我的任务</Link>
    </div>
  );
}
