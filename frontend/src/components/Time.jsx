// 六期 issue 1755（总成附录 F.9）：相对时间统一显示，悬停给完整北京时间。
import { fmtTime, fmtTimeTitle } from "../fmt.js";

export default function Time({ at, className = "mono sub" }) {
  return <time className={className} dateTime={typeof at === "string" ? at : undefined} title={fmtTimeTitle(at) || undefined}>{fmtTime(at)}</time>;
}
