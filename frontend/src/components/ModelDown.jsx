// 六期 issue 1764（总成附录 F.3）：模型不可用时的 Agent 栏提示条与“让 Agent 起草”类按钮。
// 提示条统一一句话，不显示错误细节；按钮置灰、悬停说明。可用时提示条不显示、按钮照原样。
// issue 1898（附录 C 动作表：前置 = 依据齐）：传 basis 时，依据不齐也置灰，悬停写缺什么，旁边“→ 去补齐”（RelLink 胶囊）按角色分流（同 6.8 A1）。
import { DOWN_TIP, downText, useModelStatus } from "../modelStatus.js";
import RelLink from "./RelLink.jsx";

export function ModelDownBar() {
  const { unavailable, queued } = useModelStatus();
  if (!unavailable) return null;
  return <div className="note-amber" role="status" aria-label="Agent 暂不可用">{downText(queued)}</div>;
}

// 用法同 <button>；模型不可用或依据不齐时 disabled 并带悬停说明
export function AgentButton({ disabled, title, basis, ...rest }) {
  const { unavailable } = useModelStatus();
  const short = basis && !basis.ok;
  const b = <button type="button" {...rest} disabled={disabled || unavailable || short} title={unavailable ? DOWN_TIP : short ? basis.tip : title} />;
  return short ? <>{b}<span aria-label="去补齐"><RelLink to={basis.to}>去补齐</RelLink></span></> : b;
}
