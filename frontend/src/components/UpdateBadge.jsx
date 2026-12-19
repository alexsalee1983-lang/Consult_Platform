// 总成 6.8 A3：模板“有新版”、“知识有更新 · 重写本章”、“依据已换版”共用一个角标——琥珀小点 + 文字按钮（附录 B #1）。
export default function UpdateBadge({ label, title, onClick, disabled = false }) {
  return (
    <button type="button" className="u-btn sm" title={title} disabled={disabled} onClick={onClick}>
      <span className="dot a" aria-hidden="true" /> {label}
    </button>
  );
}
