// 六期 issue 1785（总成 v3.5 附录 F.8）：打印页眉“项目代号 · 部门 · 区域”。
// 页眉页脚用 @page 页边框（theme.css）印，页码 counter(page) / counter(pages) 由浏览器算；
// 这里只把当前页的代号、部门、区域写成 <html> 上的 --print-head 字符串，各层各写各的键，卸载时清掉自己那一键。
import { useEffect } from "react";

const KEYS = ["code", "dept", "area"];
const parts = {};

const quote = (s) => `"${String(s).replace(/[\\"]/g, "\\$&").replace(/[\r\n]+/g, " ")}"`;

export function printHeadText() {
  return KEYS.map((k) => parts[k]).filter(Boolean).join(" · ");
}

function apply() {
  const t = printHeadText();
  const st = document.documentElement.style;
  if (t) st.setProperty("--print-head", quote(t));
  else st.removeProperty("--print-head");
}

export function setPrintPart(key, value) {
  if (!KEYS.includes(key)) return;
  if (value) parts[key] = String(value);
  else delete parts[key];
  apply();
}

export function usePrintPart(key, value) {
  useEffect(() => {
    setPrintPart(key, value);
    return () => setPrintPart(key, "");
  }, [key, value]);
}
