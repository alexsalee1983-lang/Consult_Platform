// 六期 A179（设计稿 55-v3 A 页签）：Logo「对话之盾」——左上直角引号「（对话）+ 收成盾尖的一笔（防护）+ 中心信标点（Agent）。
// 线条跟随文字色（currentColor），信标点用 --acc（默认信标蓝）；20 像素及以下换小版（16 单位网格，笔画对齐整像素）。
// 不带对勾，不暗示测评或认证“通过”（资质边界）。左栏、项目栏、登录页统一用这里。

export const MARK_PATHS = {
  quote: "M7 17.5V6.5h10",
  shield: "M25 11.5v6.2c0 5.4-3.9 9.1-9 11.3-2.6-1.1-4.8-2.6-6.4-4.6",
};
const SMALL = {
  quote: "M3 9V3h5",
  shield: "M13 6v3c0 2.7-2 4.4-5 5.6-1.3-.6-2.4-1.3-3.3-2.3",
};

// 图形：size ≤ 20 用小版；anim 时逐笔画出（pathLength=1 配合 theme.css 的描画动效，减少动效时直接显示终态）
export function LogoMark({ size = 32, anim = false }) {
  if (size <= 20) {
    return (
      <svg className="logo-svg" data-ver="small" aria-hidden="true" width={size} height={size} viewBox="0 0 16 16" fill="none" stroke="currentColor">
        <path d={SMALL.quote} strokeWidth="2" strokeLinecap="square" />
        <path d={SMALL.shield} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        <circle className="logo-dot" cx="8.5" cy="8.5" r="1.9" stroke="none" />
      </svg>
    );
  }
  return (
    <svg className={anim ? "logo-svg mark-anim" : "logo-svg"} data-ver="std" aria-hidden="true" width={size} height={size} viewBox="0 0 32 32" fill="none" stroke="currentColor">
      <path className="s1" pathLength="1" d={MARK_PATHS.quote} strokeWidth="3" strokeLinecap="square" />
      <path className="s2" pathLength="1" d={MARK_PATHS.shield} strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
      {anim && <circle className="logo-dot s4" cx="16.5" cy="16" r="2.6" stroke="none" />}
      <circle className="logo-dot s3" cx="16.5" cy="16" r="2.6" stroke="none" />
    </svg>
  );
}

// 字标：“安全咨询”粗、“Agent”中粗 0.94 倍、“平台”常规次级色；三段之间不放空格字符，间距只靠 .wm-en 的外边距（issue 1406，按 57-v3）
export function Wordmark() {
  return (
    <span className="wm">
      <span className="wm-b">安全咨询</span><span className="wm-en">Agent</span><span className="wm-r">平台</span>
    </span>
  );
}

// 左栏 / 项目栏用的图形块：深色圆角底 + 图形（块 30 像素，图形 19 像素走小版）
export function LogoTile() {
  return <span className="logo-mark"><LogoMark size={19} /></span>;
}
