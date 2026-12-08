// 六期 A161：态势分颜色三档（<60 红、60～79 琥珀、≥80 绿；无分灰），一色一义见 colorSemantics.test.js
export function scoreTone(score) {
  if (score == null) return "var(--tx3)";
  return score < 60 ? "var(--crim)" : score < 80 ? "var(--amber)" : "var(--ok)";
}
