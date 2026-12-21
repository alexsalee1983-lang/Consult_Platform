// 六期 issue 1764（总成附录 F.3）：模型不可用时的 Agent 栏提示条与“让 Agent 起草”类按钮。
// 提示条统一一句话，不显示错误细节；按钮置灰、悬停说明。可用时提示条不显示、按钮照原样。
// issue 1898（附录 C 动作表：前置 = 依据齐）：传 basis 时，依据不齐也置灰，悬停写缺什么，旁边“→ 去补齐”（RelLink 胶囊）按角色分流（同 6.8 A1）。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { basisTip, draftBasis, fillLink } from "../gate0.js";
import { DOWN_TIP, downText, useModelStatus } from "../modelStatus.js";
import RelLink from "./RelLink.jsx";

export function ModelDownBar() {
  const { unavailable, queued } = useModelStatus();
  if (!unavailable) return null;
  return <div className="note-amber" role="status" aria-label="Agent 暂不可用">{downText(queued)}</div>;
}

// 依据取后端知识预检（GET 共用缓存）；取不到按依据齐处理，不因预检失败拦起草
export function useDraftBasis(code, dcode) {
  const [pre, setPre] = useState(null);
  useEffect(() => {
    let live = true;
    setPre(null);
    if (code && dcode) Promise.resolve().then(() => api.kbPrecheck(code)).then((r) => { if (live) setPre(r); }).catch(() => {});   // 可忽略：预检取不到按依据齐处理，不拦起草
    return () => { live = false; };
  }, [code, dcode]);
  return draftBasis(pre, dcode);
}

// 用法同 <button>；模型不可用或依据不齐时 disabled 并带悬停说明
export function AgentButton({ disabled, title, basis, ...rest }) {
  const { unavailable } = useModelStatus();
  const auth = useAuth();
  const short = basis && !basis.ok;
  const tip = unavailable ? DOWN_TIP : short ? basisTip(basis) : title;
  const b = <button type="button" {...rest} disabled={disabled || unavailable || short} title={tip} />;
  if (!short) return b;
  return <>{b}<span aria-label="去补齐"><RelLink to={fillLink(basis.card, auth?.user)}>去补齐</RelLink></span></>;
}
