// 六期 A130：驻场日报与离线确认表的纯函数（便于 node --test）。

// 场次累计线：计划累计与已访累计共用一条纵轴（0～总场次），返回两条 polyline 的点串
export function cumLines(series = [], w = 560, h = 150, pad = 8) {
  if (!series.length) return null;
  const max = Math.max(1, ...series.map((s) => Math.max(s.planned, s.done)));
  const x = (i) => (series.length === 1 ? w / 2 : pad + (i * (w - 2 * pad)) / (series.length - 1));
  const y = (v) => h - pad - (v / max) * (h - 2 * pad);
  const pts = (k) => series.map((s, i) => `${x(i).toFixed(1)},${y(s[k]).toFixed(1)}`).join(" ");
  return { planned: pts("planned"), done: pts("done"), max };
}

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
