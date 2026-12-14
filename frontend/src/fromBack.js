// 六期 A186（issue 1428，总成 2.4、54-v4“12 跳转”）：跨页跳转统一带 from=来源地址，目标页页顶写
// “来自：… ｜处理完回到 … ←”；办完用 replace 回到来源，后退不再回到已办页。纯逻辑，不引 auth.jsx，便于 node --test。
import { accountItems, crumbs, navGroups } from "./nav.js";

// 旧写法 from=tasks（任务卡深链，#919）等同于从“我的任务”来
const ALIAS = { tasks: "/my-tasks" };

// 只认站内地址：以 / 开头、不是 //（协议相对地址）、不带反斜杠，防止 from 被拿来跳到站外
function safe(v) {
  if (typeof v !== "string" || !v) return null;
  const p = ALIAS[v] || v;
  return /^\/(?![/\\])[^\\\s]*$/.test(p) ? p : null;
}
export function readFrom(search) {
  return safe(new URLSearchParams(search || "").get("from"));
}

// 来源：地址上的 from（任务卡深链，可收藏）优先；其次页内关联链接经路由 state 带来的 from（不改链接地址）
export function fromOf(location) {
  return readFrom(location?.search) || safe(location?.state?.from);
}

// 当前地址去掉 from（来源链只记一跳，免得地址越滚越长）
export function stripFrom(path) {
  const [p0, hash = ""] = String(path || "").split("#");
  const [pathname, q = ""] = p0.split("?");
  const sp = new URLSearchParams(q);
  sp.delete("from");
  const s = sp.toString();
  return `${pathname}${s ? `?${s}` : ""}${hash ? `#${hash}` : ""}`;
}

// 给站内链接带上来源；目标已带 from、站外链接、同一页内跳转（只换查询参数）不带
export function withFrom(to, here) {
  if (typeof to !== "string" || !/^\/(?!\/)/.test(to) || !here) return to;
  const [p0, hash] = to.split("#");
  const [pathname, q = ""] = p0.split("?");
  const sp = new URLSearchParams(q);
  const src = stripFrom(here);
  if (sp.has("from") || src.split(/[?#]/)[0] === pathname) return to;
  sp.set("from", src);
  return `${pathname}?${sp.toString()}${hash !== undefined ? `#${hash}` : ""}`;
}

// 来源页名：项目里按面包屑（“BANK-A › 驾驶舱”），项目外按左栏与账户区入口名，认不出写“上一页”
const ALL = { username: "", managesProjects: true,
  roles: ["consultant", "project_lead", "knowledge_expert", "knowledge_admin", "sys_admin", "security_auditor"] };
const EXTRA = [{ to: "/kb/card/version", label: "知识审核" }];
let pages = null;
const known = () => (pages ||= [...navGroups(ALL, null).flatMap((g) => g.items), ...accountItems(ALL), ...EXTRA]
  .map(({ to, label }) => ({ to: to.split("?")[0], label })));
export function fromLabel(path) {
  const pathname = String(path || "").split(/[?#]/)[0];
  const c = crumbs(pathname);
  if (c.length) return c.slice(1).map((x) => x.label).join(" › ");
  const hit = known().filter((x) => pathname === x.to || pathname.startsWith(`${x.to}/`))
    .sort((a, b) => b.to.length - a.to.length)[0];
  return hit ? hit.label : "上一页";
}

// 顶部全局图标条（54-v4 P08）：左栏四块收成“任务 / 项目 / 知识 / 系统”，按角色只出有入口的组；点组名去第一项，悬停出菜单
const SHORT = { task: "任务", proj: "项目", kb: "知识", sys: "系统" };
export function topGroups(user, todo, qualityOpen = 0) {
  return navGroups(user, todo, qualityOpen).map((g) => ({ ...g, short: SHORT[g.key] || g.name }));
}

// 关联链接带来源用路由 state（链接地址不变，复制出去也干净）；与 withFrom 同口径：同页、站外、已带 from 不带
export function fromState(to, here) {
  return withFrom(to, here) === to ? undefined : { from: stripFrom(here) };
}
