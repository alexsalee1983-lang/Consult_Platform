// 六期 A163（CX22）：跨页跳转统一用“→ 关联”胶囊（设计规范 v1.2）。
// 六期 A186（issue 1428）：自动带 from=当前页，目标页显示“来自：… ｜处理完回到 … ←”。
import { Link, useLocation } from "react-router";
import { withFrom } from "../fromBack.js";

export default function RelLink({ to, onClick, children }) {
  const { pathname, search } = useLocation();
  return <Link className="rel" to={withFrom(to, pathname + search)} onClick={onClick}>→ {children}</Link>;
}
