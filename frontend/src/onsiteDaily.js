// 六期 A130：离线确认表的纯函数（驻场日报 #1647 下线）（便于 node --test）。

// 离线确认表三种处理（后端 onsite_daily.CHOICES）
export const CHOICES = [["confirm", "按建议确认"], ["follow", "按回填"], ["pending", "仍待定"]];

// 导入后每项的默认选择取后端建议；按回填默认带客户备注
export function initialDecisions(items = []) {
  return Object.fromEntries(items.map((x) => [x.item_id, { choice: x.proposal, value: x.note || "" }]));
}

// 应用前校验：按回填必须写改后内容；返回 [请求体, 错误文案]
export function toApply(decisions = {}) {
  const rows = Object.entries(decisions).map(([id, d]) => ({ item_id: Number(id), choice: d.choice, value: (d.value || "").trim() }));
  const bad = rows.find((r) => r.choice === "follow" && !r.value);
  return [rows, bad ? "“按回填”的项要写改后内容" : ""];
}
