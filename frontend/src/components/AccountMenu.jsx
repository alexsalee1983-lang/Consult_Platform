// 六期 A139 底部账户区（总成 2.1 第 5 条，示意 52）：头像、姓名、角色，点开菜单（个人设置、规则与阈值、保留期，按角色）+ 退出登录。
// 账户区菜单与头像菜单同一实现：别处要头像菜单直接用本组件。菜单在按钮上方弹出；点外面、按 Esc、换页都收起。
// 六期 G12（BS28）：菜单末尾显示版本（前端构建号，与后端不同时并列后端提交号）；前后端不一致时账户按钮上出“请刷新”。
// 总成附录 F.6（issue 1732）：菜单里“通知勿扰”可改个人时段与周末；issue 1822 起存个人设置（服务端），换设备一致。
// 六期 A136（总成 2.3，54-v4 acc54）：菜单头部头像、姓名、角色；末尾“帮助与快捷键”（点开就地列出）与“退出登录”。系统状态一行在 Sidebar。
import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { api } from "../api.js";
import { ROLE_NAMES, useAuth } from "../auth.jsx";
import { ACCOUNT_ICON, accountItems } from "../nav.js";
import { DEFAULT_QUIET, quietOf, quietPrefs } from "../quiet.js";
import { KEYS } from "../hotkeys.js";
import { FRONTEND_SHA, shortSha, versionMismatch } from "../version.js";
import Icon from "./Icon.jsx";
import { StatusChip } from "./kit.jsx";

export default function AccountMenu() {
  const { user, logout, savePrefs } = useAuth();
  const [open, setOpen] = useState(false);
  const [help, setHelp] = useState(false);
  const [quietOpen, setQuietOpen] = useState(false);
  const saved = quietOf(user?.prefs);
  const [quiet, setQuiet] = useState(saved);
  const [quietErr, setQuietErr] = useState("");
  const savedKey = `${saved.from}|${saved.to}|${saved.weekend}`;
  useEffect(() => setQuiet(quietOf(user?.prefs)), [savedKey]);   // eslint-disable-line react-hooks/exhaustive-deps
  const putQuiet = (q) => {
    setQuiet(q);
    setQuietErr("");
    Promise.resolve(savePrefs?.(quietPrefs(q))).catch((e) => { setQuiet(saved); setQuietErr(e?.message || "没保存上，请重试"); });
  };
  const [ver, setVer] = useState(null);   // 六期 G12 版本自证：后端 /api/version
  const box = useRef(null);
  useEffect(() => { api.version().then(setVer).catch(() => setVer(null)); }, []);
  const stale = versionMismatch(FRONTEND_SHA, ver?.sha);
  const { pathname } = useLocation();
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => { if (!open) { setHelp(false); setQuietOpen(false); } }, [open]);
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
            <span className="mw0"><b className="d-b">{name}</b><span className="sub">{roles}</span></span>
          </div>
          {accountItems(user).map((it) => (
            <Link key={it.label} role="menuitem" to={it.to}>
              <span>{it.label}</span>{it.desc && <span className="sub">{it.desc}</span>}
            </Link>
          ))}
          <button type="button" role="menuitem" className="acct-help" aria-expanded={quietOpen} onClick={() => setQuietOpen((v) => !v)}>
            <span>通知勿扰</span><span className="sub">{quiet.from === quiet.to ? "不设时段" : `${quiet.from}～${quiet.to}`}{quiet.weekend ? "，周末" : ""}（北京时间）</span>
          </button>
          {quietOpen && (
            <div className="acct-quiet sub" aria-label="勿扰时段">
              <label htmlFor="q-from">开始</label><input id="q-from" type="time" value={quiet.from} onChange={(e) => e.target.value && putQuiet({ ...quiet, from: e.target.value })} />
              <label htmlFor="q-to">结束</label><input id="q-to" type="time" value={quiet.to} onChange={(e) => e.target.value && putQuiet({ ...quiet, to: e.target.value })} />
              <label htmlFor="q-wk">周末</label><span><input id="q-wk" type="checkbox" checked={quiet.weekend} onChange={(e) => putQuiet({ ...quiet, weekend: e.target.checked })} /> 全天勿扰</span>
              <span>勿扰只不弹提示条，计数照常；主问、记录人进行中场次自动勿扰。设置随账号保存，换设备一致。</span>
              {quietErr && <span role="alert">{quietErr}</span>}
              <button type="button" className="u-btn sm" onClick={() => putQuiet({ ...DEFAULT_QUIET })}>恢复默认</button>
            </div>
          )}
          <button type="button" role="menuitem" className="acct-help" aria-expanded={help} onClick={() => setHelp((v) => !v)}>帮助与快捷键</button>
          {help && (
            <>
              <dl className="acct-keys sub" aria-label="快捷键">
                {KEYS.map(([k, v]) => [<dt key={`k:${k}`}><kbd>{k}</kbd></dt>, <dd key={`v:${k}`}>{v}</dd>])}
              </dl>
              <Link role="menuitem" className="acct-help" to="/help">帮助页（含练习项目）</Link>{/* issue 2071：练习项目入口 */}
            </>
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
        <span className="who acct-who">
          <span className="d-b ell">{name}</span>
          <span className="sub d-b">{roles}</span>
        </span>
        {stale && <span role="status" title="平台已升级，刷新页面后再继续"><StatusChip tone="warn">请刷新</StatusChip></span>}
        <span className="sub" aria-hidden="true"><Icon name={ACCOUNT_ICON} /></span>
      </button>
    </div>
  );
}
