// 总成附录 F.7 代理期（请假代理，v3.5 默认）：前端规则集中在这里，界面只调用。
// 后端约定（issue 1767）：GET /api/me/proxy → { proxy: { start, end, delegate_id, delegate_name } | null, candidates: [{ id, name }] }
// （candidates 只列与本人同项目的成员）；PUT 同址 { start, end, delegate_id }；DELETE 同址取消。
// 我的任务卡：代理来的卡带 proxy_for（被代理人显示名）；签署步卡带 signature: true，代理人不出签署按钮。

// 校验代理期表单；返回错误文案，空串表示可保存。start、end 为 YYYY-MM-DD（北京时间日）。
export function proxyError({ start, end, delegate_id } = {}, candidates = [], today = "") {
  if (!start || !end) return "请填起止日";
  if (end < start) return "结束日不能早于开始日";
  if (today && end < today) return "结束日不能早于今天";
  if (!delegate_id) return "请选代理人";
  if (!candidates.some((c) => String(c.id) === String(delegate_id))) return "代理人须是同项目成员";
  return "";
}

// 卡片上的代理标记：“代 〈某人〉”
export const proxyTag = (t) => (t?.proxy_for ? `代 〈${t.proxy_for}〉` : "");

// 签署不可代理：代理来的签署步卡不出签署按钮
export const signBlocked = (t) => Boolean(t?.proxy_for && t?.signature);
