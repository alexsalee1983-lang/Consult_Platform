// 导航图标（左栏全局导航、图标条、项目栏、账户区共用一套）。六期 A124（示意 54-v4）：一图一义，一个图标只表示一件事，
// 名字与入口的对应见 nav.js；手画线性 SVG，线宽 1.75，不引图标库；颜色跟随文字色（currentColor）。
export const ICONS = {
  // 全局导航
  task: <><rect x="5" y="4" width="14" height="17" rx="2" /><path d="M9 4V3h6v1M8.5 11l1.5 1.5 3-3M8.5 16.5h7" /></>,          // 我的任务
  proj: <><path d="M3 7h18v13H3z" /><path d="M8 7V4h8v3" /></>,                                                                 // 我的项目
  book: <><path d="M4 5c2.5-1.3 5.5-1.3 8 0v15c-2.5-1.3-5.5-1.3-8 0z" /><path d="M12 5c2.5-1.3 5.5-1.3 8 0v15c-2.5-1.3-5.5-1.3-8 0" /></>, // 知识中心
  map: <><path d="M3 6l6-2 6 2 6-2v14l-6 2-6-2-6 2z" /><path d="M9 4v14M15 6v14" /></>,                                         // 知识全景
  pulse: <path d="M3 12h4l2-5 4 10 2-5h6" />,                                                                                    // 健康总览
  gap: <><path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5" /><path d="M12 9v6M9 12h6" /></>,                                      // 缺口与补齐
  inbox: <><path d="M3 13l3-8h12l3 8v6H3z" /><path d="M3 13h5l1.5 2.5h5L16 13h5" /></>,                                         // 投料箱
  server: <><rect x="4" y="4" width="16" height="6" rx="1.5" /><rect x="4" y="14" width="16" height="6" rx="1.5" /><path d="M8 7h.01M8 17h.01" /></>, // 系统（分组）
  chart: <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />,                                                                         // 指标看板
  flag: <path d="M5 21V4M5 4h12l-2 4 2 4H5" />,
  gantt: <path d="M3 4v16h18M7 8h8M10 12h8M6 16h6" />,                                                                          // 项目总览（issue 2071，项目与关口甘特）                                                                                  // 质量事件
  bell: <><path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z" /><path d="M10 20.5a2 2 0 0 0 4 0" /></>,                         // 通知中心（六期 A198）
  layers: <><path d="M12 3l9 5-9 5-9-5z" /><path d="M3 13l9 5 9-5" /></>,                                                       // 知识运营
  audit: <><path d="M6 3h9l4 4v14H6z" /><path d="M9 10h6M9 14h3" /><circle cx="15" cy="16.5" r="2" /><path d="M16.5 18l1.5 1.5" /></>, // 审计日志（不用盾牌，免得与 Logo 撞形）
  console: <><rect x="3" y="4" width="18" height="14" rx="1.5" /><path d="M7 9l3 2.5L7 14M12 14h5M9 21h6" /></>,                // 平台管理
  gear: <><circle cx="12" cy="12" r="3" /><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9L7 7M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1" /></>, // 账户区（个人设置）
  // 项目栏
  lock: <><rect x="5" y="11" width="14" height="9" rx="1.5" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></>,
  plus: <path d="M12 5v14M5 12h14" />,                                                                                           // 新建项目
  dash: <><rect x="3" y="3" width="7" height="7" /><rect x="14" y="3" width="7" height="7" /><rect x="3" y="14" width="7" height="7" /><rect x="14" y="14" width="7" height="7" /></>, // 驾驶舱
  doc: <><path d="M6 3h8l4 4v14H6z" /><path d="M14 3v4h4M9 12h6M9 16h6" /></>,                                                  // 启动包
  field: <><path d="M4 20V8l8-5 8 5v12" /><path d="M9 20v-6h6v6" /></>,                                                         // 调研助手
  deliv: <><path d="M7 3h10v4H7z" /><path d="M5 7h14v14H5z" /><path d="M9 12h6M9 16h6" /></>,                                    // 交付管理
  sliders: <path d="M4 7h10M18 7h2M4 17h2M10 17h10M16 5v4M8 15v4" />,                                                            // 交付设置
  trash: <path d="M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13M10 11v6M14 11v6" />,                                                  // 资料删除（只读）
  // 首页（#1406，57-v3）：快捷入口与四类待办
  chat: <><path d="M4.5 6.5a2 2 0 0 1 2-2h11a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H11l-4.5 3.5v-3.5a2 2 0 0 1-2-2z" /><path d="M8.5 10.5h7" /></>, // 问顾问助手
  sign: <><path d="M4 19c3-.3 4.5-2 5.5-5 .8-2.6 2.5-3.8 3.6-2.6 1.4 1.5-2.2 4.6-.6 5.3 1.1.5 2.4-1.4 3.4-1.4.8 0 .6 1.4 1.6 1.6.7.1 1.5-.4 2.5-1" /><path d="M4 21.5h16" /></>, // 签署与确认
  approve: <><rect x="4" y="4" width="16" height="16" rx="4" /><path d="m8.5 12 2.5 2.5 4.5-5" /></>,                         // 审批认可
  exc: <><path d="M12 4 21 19.5H3z" /><path d="M12 10v4.2M12 17v.1" /></>,                                                     // 例外与处置
  fill: <><path d="M14 3.5H7a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8.5z" /><path d="M14 3.5v5h5M12 11.5v5M9.5 14h5" /></>, // 补资料
  arrow: <path d="M5 12h14M13 6l6 6-6 6" />,                                                                                  // 任务卡进处理页（issue 1999）
};

const FALLBACK = <circle cx="12" cy="12" r="4" />;   // 未知图标名：画一个小圆点，不留空白

export default function Icon({ name }) {
  return (
    <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinejoin="round" strokeLinecap="round">
      {ICONS[name] || FALLBACK}
    </svg>
  );
}
