// 六期 A139 底部账户区（总成 2.1 第 5 条，示意 52）：头像、姓名、角色，点开菜单（个人设置、规则与阈值、保留期，按角色）+ 退出登录。
// 账户区菜单与头像菜单同一实现：别处要头像菜单直接用本组件。菜单在按钮上方弹出；点外面、按 Esc、换页都收起。
// 六期 G12（BS28）：菜单末尾显示版本（前端构建号，与后端不同时并列后端提交号）；前后端不一致时账户按钮上出“请刷新”。
// 六期 A136（总成 2.3，54-v4 acc54）：菜单头部头像、姓名、角色；末尾“帮助与快捷键”（点开就地列出）与“退出登录”。系统状态一行在 Sidebar。
const KEYS = [["Esc", "收起抽屉、菜单与弹窗"], ["Ctrl/⌘ + Enter", "写稿助手里发送"], ["右上角“顾问对话”", "打开顾问对话抽屉，可展开全屏"], ["面包屑 ⇅", "切换项目"]];
import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { api } from "../api.js";
import { ROLE_NAMES, useAuth } from "../auth.jsx";
import { ACCOUNT_ICON, accountItems } from "../nav.js";
import { FRONTEND_SHA, shortSha, versionMismatch } from "../version.js";
import Icon from "./Icon.jsx";
import { StatusChip } from "./kit.jsx";

export default function AccountMenu() {
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const [help, setHelp] = useState(false);
  const [ver, setVer] = useState(null);   // 六期 G12 版本自证：后端 /api/version
  const box = useRef(null);
  useEffect(() => { api.version().then(setVer).catch(() => setVer(null)); }, []);
  const stale = versionMismatch(FRONTEND_SHA, ver?.sha);
  const { pathname } = useLocation();
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => { if (!open) setHelp(false); }, [open]);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (!box.current?.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);
  const name = user?.displayName || user?.username || "";
  const roles = (user?.roles || []).map((r) => ROLE_NAMES[r] || r).join("、") || user?.username;
  return (
    <div ref={box} className="acct" aria-label="账户" onKeyDown={(e) => e.key === "Escape" && setOpen(false)}>
      {open && (
        <div className="acct-menu" role="menu" aria-label="账户菜单">
          <div className="acct-head">
            <span aria-hidden="true" className="avatar">{name.slice(0, 1)}</span>
            <span style={{ minWidth: 0 }}><b style={{ display: "block" }}>{name}</b><span className="sub">{roles}</span></span>
          </div>
          {accountItems(user).map((it) => (
            <Link key={it.label} role="menuitem" to={it.to}>
              <span>{it.label}</span>{it.desc && <span className="sub">{it.desc}</span>}
            </Link>
          ))}
          <button type="button" role="menuitem" className="acct-help" aria-expanded={help} onClick={() => setHelp((v) => !v)}>帮助与快捷键</button>
          {help && (
            <dl className="acct-keys sub" aria-label="快捷键">
              {KEYS.map(([k, v]) => [<dt key={`k:${k}`}><kbd>{k}</kbd></dt>, <dd key={`v:${k}`}>{v}</dd>])}
            </dl>
          )}
          <div className="acct-ver sub" aria-label="版本" title={ver?.built_at ? `构建时间 ${ver.built_at}` : undefined}>
            版本 <span className="mono">{shortSha(FRONTEND_SHA)}</span>
            {ver && ver.sha !== FRONTEND_SHA && <> · 后端 <span className="mono">{shortSha(ver.sha)}</span></>}
            {stale && <button type="button" className="u-btn sm" onClick={() => window.location.reload()}>有新版本，刷新</button>}
          </div>
          <button type="button" role="menuitem" className="acct-out" onClick={logout}>退出登录</button>
        </div>
      )}
      <button type="button" className="row me" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <span aria-hidden="true" className="avatar">{name.slice(0, 1)}</span>
        <span className="who" style={{ lineHeight: 1.3, minWidth: 0, flex: 1, textAlign: "left" }}>
          <span style={{ display: "block", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{name}</span>
          <span className="sub" style={{ display: "block" }}>{roles}</span>
        </span>
        {stale && <span role="status" title="平台已升级，刷新页面后再继续"><StatusChip tone="warn">请刷新</StatusChip></span>}
        <span className="sub" aria-hidden="true"><Icon name={ACCOUNT_ICON} /></span>
      </button>
    </div>
  );
}
