// 六期 A163（CX22）：跨页跳转统一用“→ 关联”胶囊（设计规范 v1.2）。
// 六期 A186（issue 1428）：自动经路由 state 带 from=当前页（链接地址不变），目标页显示“来自：… ｜处理完回到 … ←”。
import { Link, useLocation } from "react-router";
import { fromState } from "../fromBack.js";

export default function RelLink({ to, onClick, children }) {
  const { pathname, search } = useLocation();
  return <Link className="rel" to={to} state={fromState(to, pathname + search)} onClick={onClick}>→ {children}</Link>;
}
