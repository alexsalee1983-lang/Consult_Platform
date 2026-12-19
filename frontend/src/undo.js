// issue 1731（总成 v3.5 附录 F.4“撤销”）：乐观更新类操作（格子、状态、单条删除）后底部 10 秒撤销条。
// offerUndo({ text, undo, commit })：undo = 点“撤销”时执行；commit = 10 秒到期（或被下一条顶替、页面关闭）才真正提交，
// 单条删除用 commit 延后真删、撤销即不删；格子、状态已提交的用 undo 改回原值。签署、外发、关口放行、删除约定、完成收尾不给撤销。
export const UNDO_MS = 10000;
export const UNDO_EVENT = "app-undo";
export const CONFLICT_EVENT = "api-conflict";

export function offerUndo({ text, undo, commit, ms = UNDO_MS }) {
  globalThis.window?.dispatchEvent?.(new CustomEvent(UNDO_EVENT, { detail: { text, undo, commit, ms } }));
}

// 保存冲突（后端 409 detail.conflict，或带 If-Match 的修改被拒）：不覆盖对方，交给冲突条
export function conflictOf(method, headers, status, detail) {
  if (status !== 409 || method === "GET") return null;
  if (detail?.conflict || headers?.["If-Match"]) {
    return {
      summary: typeof detail === "string" ? detail : detail?.summary || "这一条已被别人改过",
      current: detail?.current_rev ?? null, base: detail?.base_rev ?? null,
      by: detail?.by || detail?.updated_by || "", at: detail?.at || detail?.updated_at || "",
      fields: Array.isArray(detail?.fields) ? detail.fields : [],
    };
  }
  return null;
}
