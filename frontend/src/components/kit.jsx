// 六期 A89 全站公共组件（平台整体设计总成第四节建议 10）：项目交付、知识中心、设置共用一套页头、任务卡、状态签、空状态、抽屉。
// 颜色只走 theme.css 令牌类（c-g / c-a / c-r / c-c / c-n；c-v 紫只给严格保护，A160），组件里不写颜色值。
import { useEffect } from "react";
import { Link } from "react-router";

export { default as Drawer } from "./Drawer.jsx";
export { default as RelLink } from "./RelLink.jsx";
export { ConfirmDialog, askConfirm } from "./ConfirmDialog.jsx";

// 语义 → 令牌类：绿完成、黄待办、红阻塞或出事、青提示、紫会议节点、灰未开始或已关闭
export const TONES = { ok: "c-g", warn: "c-a", danger: "c-r", info: "c-c", meeting: "c-c", muted: "c-n" };

export function StatusChip({ tone = "muted", title, children }) {
  return <span className={`u-chip ${TONES[tone] || TONES.muted}`} title={title}>{children}</span>;
}

// 页头：眉题 + 标题（+ 一行说明），右侧放操作；全站唯一页头（A163 删了旧别名）
export const SITE = "安全咨询 Agent 平台";

// issue 1406（57-v3）：浏览器标签页标题“页名 · 安全咨询 Agent 平台”，离开页面还原
export function usePageTitle(name) {
  useEffect(() => {
    if (!name) return undefined;
    document.title = `${name} · ${SITE}`;
    return () => { document.title = SITE; };
  }, [name]);
}

export function PageHeader({ cap, title, desc, children }) {
  usePageTitle(typeof title === "string" ? title : "");
  return (
    <div className="sb wrap">
      <div style={{ lineHeight: 1.3, minWidth: 0 }}>
        {cap && <div className="cap">{cap}</div>}
        <h1 className="h1">{title}</h1>
        {desc && <div className="sub">{desc}</div>}
      </div>
      {children && <div className="row">{children}</div>}
    </div>
  );
}

export function EmptyState({ title, children, action }) {
  return (
    <div className="empty" role="status">
      <b>{title}</b>
      {children && <span className="sub">{children}</span>}
      {action}
    </div>
  );
}

// 任务卡：放在 <ul className="lst"> 里；status 是状态签文字，tone 定颜色；blocked 写“为什么不能由你处理”
export function TaskCard({ title, status, tone = "warn", meta, to, action = "去处理", blocked, extra, children }) {
  return (
    <li className="task-card" aria-label="任务卡">
      <div className="sb">
        <span className="row g6 mw0 wrap">
          {status && <StatusChip tone={tone}>{status}</StatusChip>}
          <span>{title}</span>
        </span>
        {meta && <span className="sub mono">{meta}</span>}
      </div>
      {children && <div className="sub">{children}</div>}
      {blocked && <div className="sub task-blocked">受阻：{blocked}</div>}
      {(to || extra) && (
        <div className="row" style={{ gap: 6, justifyContent: "flex-end" }}>
          {to && <Link className="u-btn pri sm" to={to}>{action}</Link>}
          {extra}
        </div>
      )}
    </li>
  );
}

// 六期 A163：可点击表格行的键盘处理（配 tabIndex={0}）：Enter 或空格等同点击
export function onEnter(fn) {
  return (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fn(); }
  };
}
