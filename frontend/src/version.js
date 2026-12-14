// 六期 G12（BS28）版本自证：前端构建号由 frontend/Dockerfile 的 GIT_SHA 注入（VITE_GIT_SHA），本机开发为 dev。
// 账号菜单显示版本；与后端 /api/version 的提交号不一致（后端已升级、页面还是旧的）时提示刷新。
export const FRONTEND_SHA = import.meta.env?.VITE_GIT_SHA || "dev";   // node --test 下没有 import.meta.env

const UNKNOWN = new Set(["", "dev", "unknown"]);

export function shortSha(sha) {
  return UNKNOWN.has(sha || "") ? sha || "dev" : String(sha).slice(0, 7);
}

// 两边都是真实提交号且不同才算不一致；本机开发、没传 GIT_SHA 的构建不提示
export function versionMismatch(front, back) {
  if (UNKNOWN.has(front || "") || UNKNOWN.has(back || "")) return false;
  return front !== back;
}
