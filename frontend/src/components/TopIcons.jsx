// 六期 A186（issue 1428，总成 2.4、54-v4 P08）：顶部全局图标条“任务 / 项目 / 知识 / 系统”，回首页三条路之一。
// 分组与可见性同左栏（nav.js → visibility.js），只出本角色有入口的组；点组名去该组第一项，悬停或键盘聚焦出菜单。
import { Link } from "react-router";
import { useAuth } from "../auth.jsx";
import { topGroups } from "../fromBack.js";
import Icon from "./Icon.jsx";

export default function TopIcons() {
  const { user } = useAuth();
  const groups = topGroups(user, null);
  if (!groups.length) return null;
  return (
    <nav className="tb" aria-label="全局图标条">
      {groups.map((g) => (
        <div key={g.key} className="tb-g" data-tb={g.short}>
          <Link to={g.items[0].to} aria-haspopup="menu" title={g.name}><Icon name={g.icon} /><span>{g.short}</span></Link>
          <div className="tb-mn" role="menu" aria-label={g.name}>
            {g.items.map((it) => <Link key={it.to} role="menuitem" to={it.to}>{it.label}</Link>)}
          </div>
        </div>
      ))}
    </nav>
  );
}
