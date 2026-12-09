// 六期 A163（CX22）：跨页跳转统一用“→ 关联”胶囊（设计规范 v1.2）。
import { Link } from "react-router";

export default function RelLink({ to, onClick, children }) {
  return <Link className="rel" to={to} onClick={onClick}>→ {children}</Link>;
}
