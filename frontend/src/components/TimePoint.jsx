// issue 2311（总成 2.12 第 1 条 全局时点）：页头“时点 MM-DD”，取服务器北京时间（localDate.js serverNow）。
// 钟差校准后（CLOCK_EVENT）与每分钟各刷新一次，跨零点自动换日。
import { useEffect, useState } from "react";
import { CLOCK_EVENT, fmtTime, serverNow, timepoint } from "../localDate.js";

export default function TimePoint({ className = "mono sub" }) {
  const [, setTick] = useState(0);
  useEffect(() => {
    const f = () => setTick((t) => t + 1);
    window.addEventListener(CLOCK_EVENT, f);
    const t = setInterval(f, 60000);
    return () => { window.removeEventListener(CLOCK_EVENT, f); clearInterval(t); };
  }, []);
  const now = serverNow();
  return <span className={className} aria-label="时点" title={`${fmtTime(now)} 北京时间（服务器）`}>时点 {timepoint(now)}</span>;
}
