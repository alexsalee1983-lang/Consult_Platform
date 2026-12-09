import { Navigate } from "react-router";
import { useAuth } from "../auth.jsx";
import { systemHome } from "../systemTabs.js";

// 六期 A142（#952）：取消“运行与审计”中转页，旧地址 /system 按角色跳到系统块第一页。
// 系统块各角色的入口在 systemTabs.js；这里保留转出口，左栏改版前的引用照旧可用。
export { SYSTEM_PAGES, systemPagesFor } from "../systemTabs.js";

export default function SystemHub() {
  const { user } = useAuth();
  return <Navigate to={systemHome(user)} replace />;
}
