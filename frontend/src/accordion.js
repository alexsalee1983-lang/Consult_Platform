// 六期 v10.2（总成 2.13 第 2 条，issue 2563）：同级 <details> 手风琴——同一父元素下的折叠卡片只展开一个，点开一个其余自动收起；
// 不同组（不同父元素）互不影响。与演示 v10.2 同一做法：在 document 上捕获 toggle 事件（toggle 不冒泡，只能捕获）。
// 只在用户点 summary（鼠标或回车 / 空格）展开时收起同级；初次渲染带 open 的卡片不互相收起，由各页自己只给当前那张 open。
let armed = null;   // 用户刚点了哪张卡片的 summary
export function onToggle(e) {
  const d = e.target;
  if (!d || d.tagName !== "DETAILS" || d !== armed) return;
  armed = null;
  if (!d.open || !d.parentNode) return;
  for (const x of d.parentNode.children) if (x !== d && x.tagName === "DETAILS" && x.open) x.open = false;
}
function onClick(e) {
  const s = e.target?.closest?.("summary");
  if (s && s.parentElement?.tagName === "DETAILS") armed = s.parentElement;
}

export function installAccordion(doc = globalThis.document) {
  if (!doc) return () => {};
  doc.addEventListener("click", onClick, true);
  doc.addEventListener("toggle", onToggle, true);
  return () => { doc.removeEventListener("click", onClick, true); doc.removeEventListener("toggle", onToggle, true); };
}
