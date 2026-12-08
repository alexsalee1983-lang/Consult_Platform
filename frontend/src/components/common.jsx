import { PHASES } from "../api.js";

export function PhaseBar({ phase }) {
  return (
    <div aria-label={`阶段：${PHASES[phase]}`} style={{ display: "flex", gap: 3 }}>
      {PHASES.map((name, i) => (
        <i key={name} title={name} style={{ flex: 1, height: 4, borderRadius: 2,
          background: i < phase ? "var(--ok)" : i === phase ? "var(--amber)" : "var(--s3)" }} />
      ))}
    </div>
  );
}

// 六期 A159：全站加载态只用这里；inline 用在行内、表格格子、抽屉里，what 写“编辑器”“对照”等前缀
export const LOADING_TEXT = "加载中……";
export function Loading({ error, inline, what = "" }) {
  if (error) return <div className="pnl pad err">加载失败：{error.message || String(error)}</div>;
  if (inline) return <span className="sub">{what}{LOADING_TEXT}</span>;
  return <div className="pnl pad sub">{what}{LOADING_TEXT}</div>;
}

// 六期 A89：页头统一为公共组件 PageHeader，旧名 TopBar 保留给已有页面
export { PageHeader as TopBar } from "./kit.jsx";
