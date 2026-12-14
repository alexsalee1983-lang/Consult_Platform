import { NavLink } from "react-router";
import { useAuth } from "../auth.jsx";
import { tabsFor } from "../systemTabs.js";

// 六期 A142：知识运营 / 平台管理的页签条。包在原页面外面，原页面标题照旧；该角色只看得到一个页签时不出页签条。
export default function SysTabs({ tabs, label, children }) {
  const { user } = useAuth();
  const mine = tabsFor(tabs, user);
  return (
    <>
      {mine.length > 1 && (
        <nav className="u-tabs" aria-label={`${label}页签`}>
          {mine.map((t) => <NavLink key={t.label} to={t.to} end className={({ isActive }) => (isActive ? "on" : undefined)}>{t.label}</NavLink>)}
        </nav>
      )}
      {children}
    </>
  );
}
