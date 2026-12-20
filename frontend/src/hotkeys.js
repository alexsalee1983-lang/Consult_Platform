// issue 1762（总成附录 F.5 全局）：全局快捷键的纯函数部分。键位表同时给“?”弹出的快捷键表和账户菜单“帮助与快捷键”用。
// 记录台、陪填、收工确认的键位由各自页面处理，这里不管。

export const KEYS = [
  ["Ctrl/⌘ + K", "搜索与跳转（项目、交付件、知识条目、页面）"],
  ["?", "打开本快捷键表"],
  ["/", "聚焦本页搜索"],
  ["Esc", "收起抽屉、菜单与弹窗"],
  ["G 然后 T", "去我的任务"],
  ["G 然后 P", "去我的项目"],
  ["G 然后 K", "去知识全景"],
  ["Shift + 点击", "列表里区间勾选"],
  ["Ctrl/⌘ + A", "列表里选中当前筛选结果"],
  ["Ctrl/⌘ + Enter", "写稿助手里发送"],
  ["右上角“顾问对话”", "打开顾问对话抽屉，可展开全屏"],
  ["面包屑 ⇅", "切换项目"],
];

export const GO_TO = { t: "/my-tasks", p: "/projects", k: "/kb/panorama" };
export const GO_WINDOW_MS = 1500;

// 焦点在输入框、下拉、可编辑区时全局键一律不触发
export function isTyping(t) {
  if (!t || typeof t !== "object") return false;
  const tag = String(t.tagName || "").toLowerCase();
  return tag === "input" || tag === "textarea" || tag === "select" || !!t.isContentEditable;
}

// 带修饰键（Shift 除外）的不算全局单键
export const plainKey = (e) => !e.ctrlKey && !e.metaKey && !e.altKey;
