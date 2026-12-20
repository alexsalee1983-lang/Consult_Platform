// 六期 issue 1764（总成附录 F.3）：模型不可用时的 Agent 栏提示条与“让 Agent 起草”类按钮。
// 提示条统一一句话，不显示错误细节；按钮置灰、悬停说明。可用时提示条不显示、按钮照原样。
import { DOWN_TIP, downText, useModelStatus } from "../modelStatus.js";

export function ModelDownBar() {
  const { unavailable, queued } = useModelStatus();
  if (!unavailable) return null;
  return <div className="note-amber" role="status" aria-label="Agent 暂不可用">{downText(queued)}</div>;
}

// 用法同 <button>；模型不可用时 disabled 并带悬停说明
export function AgentButton({ disabled, title, ...rest }) {
  const { unavailable } = useModelStatus();
  return <button type="button" {...rest} disabled={disabled || unavailable} title={unavailable ? DOWN_TIP : title} />;
}
