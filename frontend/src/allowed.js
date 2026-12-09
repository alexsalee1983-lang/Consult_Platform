// 六期 F1（issue #960）：后端在对象上下发 allowed_actions（当前用户能做的动作）和 blocked_reason（不能做的中文原因），
// 前端统一按它隐藏或禁用按钮，不再“按钮可点、点了才 403”。对象没带 allowed_actions（旧接口、测试打桩）时按可做处理，后端仍兜底校验。
export function can(obj, action) {
  const a = obj?.allowed_actions;
  return !Array.isArray(a) || a.includes(action);
}

// 不能做时给人看的原因；能做时为空串
export function blockedReason(obj, action, fallback = "你没有这项操作的权限") {
  return can(obj, action) ? "" : obj?.blocked_reason || fallback;
}
