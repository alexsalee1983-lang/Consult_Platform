// issue 2427（v10 p59-survey-prep）：问卷页“预览 Excel（封面 + 填写页）”，先看后发。
// 只按已发布 D2 调研包的题目在前端渲染只读预览，版式文字与后端 app/project/client_excel.py 一致（封面与填写说明、分领域填写页），不新增接口。
export const RED_LINE = "请勿填写口令、密钥、IP 规划（地址与网络拓扑）、个人信息或业务数据样本；需要时注明“现场查看”。";
const NOTES = [
  "1. 按“填写进度”页看各领域还差几项；每个领域一页，在“回答”列填写，黄色格为必填。",
  "2. “回答”列点单元格右侧下拉选择；不清楚选 X。",
  "3. 可在“备注”列补充说明；题面有歧义可直接改题面或加行，我们导回时会逐条识别。",
  "4. 不要删除或改动隐藏列与“_编号”表，以便导回时逐题对上。",
];

// 领域取控制项中段（与后端 _domain 同规则）
export function domainOf(control) {
  const parts = String(control || "").split(/[.-]/).filter(Boolean);
  return parts.length > 2 ? parts[1] : (parts[0] || "其他");
}

function row(q, no) {
  const closed = q.kind === "closed";
  const opts = q.options || [];
  return {
    no,
    text: q.text || "",
    hint: closed ? opts.map((o) => `${o.key}：${o.label || o.text || ""}`).join("；") : "开放题：在“回答”或“备注”列写文字",
    required: closed ? "是" : "否",
    choices: closed ? opts.map((o) => o.key).filter(Boolean).join(" / ") : "",
  };
}

// 每个领域一页，只取前 first 题；total 为该页题数
export function xlsxPreview(project, pack, first = 5) {
  const by = new Map();
  for (const q of pack.questions || []) {
    const d = domainOf(q.control);
    if (!by.has(d)) by.set(d, []);
    by.get(d).push(q);
  }
  return {
    title: `${project} 调研问卷`,
    pack: `包号：${pack.code}`,
    notes: NOTES,
    redLine: RED_LINE,
    total: (pack.questions || []).length,
    sheets: [...by].map(([name, list]) => ({ name, total: list.length, rows: list.slice(0, first).map((q, i) => row(q, i + 1)) })),
  };
}
