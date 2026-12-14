// 六期 A197（#1441）：Agent 产出统一标识（来源 / 依据 / 待人确认）。字典只有 src/outputMarks.json 一份，
// 后端只出代码（app/project/timeline.py MARK_CODES，tests/test_timeline.py 对拍）；配色是固定语义：琥珀 = 要你动手。
import MARKS from "../outputMarks.json";

const ORDER = ["source", "basis", "confirm"];

// 代码 → [{ key, label, tone, hint }]，不认识的代码跳过（不在界面上显示英文代码）
export function markList(marks) {
  return ORDER.flatMap((k) => {
    const m = marks?.[k] && MARKS[k]?.[marks[k]];
    return m ? [{ key: k, code: marks[k], ...m }] : [];
  });
}

export default function OutputMarks({ marks }) {
  const list = markList(marks);
  if (!list.length) return null;
  return (
    <span className="row g6 wrap" aria-label="产出标识">
      {list.map((m) => <span key={m.key} className={`u-chip ${m.tone}`} title={m.hint} data-mark={`${m.key}:${m.code}`}>{m.label}</span>)}
    </span>
  );
}
