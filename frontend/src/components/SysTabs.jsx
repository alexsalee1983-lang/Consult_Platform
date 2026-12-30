import { useEffect, useState } from "react";
import { NavLink } from "react-router";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { tabsFor } from "../systemTabs.js";

// 六期 A142：知识运营 / 平台管理的页签条。包在原页面外面，原页面标题照旧；该角色只看得到一个页签时不出页签条。
export default function SysTabs({ tabs, label, children }) {
  const { user } = useAuth();
  const mine = tabsFor(tabs, user);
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
          {mine.map((t) => <NavLink key={t.label} to={t.to} end className={({ isActive }) => (isActive ? "on" : undefined)}>{t.label}{t.badge === "alerts" && alertN > 0 ? ` ${alertN}` : ""}</NavLink>)}
        </nav>
      )}
      {children}
    </>
  );
}
