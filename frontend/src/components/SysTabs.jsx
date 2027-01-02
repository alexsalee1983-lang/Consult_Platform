import { useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { tabsFor } from "../systemTabs.js";

// 六期 A142：知识运营 / 平台管理的页签条。包在原页面外面，原页面标题照旧；该角色只看得到一个页签时不出页签条。
export default function SysTabs({ tabs, label, children }) {
  const { user } = useAuth();
  const mine = tabsFor(tabs, user);
  const { hash } = useLocation();
  // issue 2617（v10.2 kopsk）：带 #锚点的页签（下发包 = /kb/sources#packs）与同一路由的页签按锚点分开点亮
  const hashed = new Set(mine.filter((t) => t.to.includes("#")).map((t) => t.to));
  const lit = (t, isActive) => {
    if (!isActive) return false;
    if (t.to.includes("#")) return hash === t.to.slice(t.to.indexOf("#"));
    return !hashed.has(`${t.to}${hash}`);
  };
  // v10 padmin：运行状况页签带正在触发的告警条数（0 或取不到时不显示）
  const wantAlerts = mine.some((t) => t.badge === "alerts");
  const [alertN, setAlertN] = useState(0);
  useEffect(() => {
    if (wantAlerts) api.adminAlerts().then((r) => setAlertN((r?.alerts || []).length)).catch(() => setAlertN(0));
  }, [wantAlerts]);
  return (
    <>
      {mine.length > 1 && (
        <nav className="u-tabs" aria-label={`${label}页签`}>
          {mine.map((t) => <NavLink key={t.label} to={t.to} end className={({ isActive }) => (lit(t, isActive) ? "on" : undefined)}>{t.label}{t.badge === "alerts" && alertN > 0 ? ` ${alertN}` : ""}</NavLink>)}
        </nav>
      )}
      {children}
    </>
  );
}
