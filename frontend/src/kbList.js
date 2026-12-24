// 六期 #2163（总成 6.0 第 6 条 / 走查 C4）：知识中心公用列表的纯函数——本地搜索索引、分页 50 行、筛选进地址。
// 缺口、条目、例外清单、归档候选、待挂载池（低置信标签）共用；组件在 components/KbTable.jsx。

export const KB_PAGE = 50;   // 每页 50 行，与批量二次确认阈值（BIG_BATCH 50）一致：一页内全选不用二次确认

// 建索引：每行一次性拼好小写的可搜文本（取数后算一次，敲键时只做包含判断）
export function buildIndex(rows, text) {
  return (rows || []).map((r) => ({ r, s: String(text(r) ?? "").toLowerCase() }));
}

// 搜索：空格分词，每个词都要命中（不分大小写）；空词返回全部
export function searchIndex(index, q) {
  const terms = String(q || "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!terms.length) return index.map((x) => x.r);
  const out = [];
  for (const x of index) if (terms.every((t) => x.s.includes(t))) out.push(x.r);
  return out;
}

// 分页：页码越界夹到首末页；from / to 为本页第几条（从 1 起，空表为 0）
export function pageOf(rows, p, size = KB_PAGE) {
  const total = rows.length;
  const pages = Math.max(1, Math.ceil(total / size));
  const page = Math.min(Math.max(1, Math.floor(Number(p)) || 1), pages);
  const start = (page - 1) * size;
  return { page, pages, total, from: total ? start + 1 : 0, to: Math.min(start + size, total), rows: rows.slice(start, start + size) };
}

// 地址参数名：同一页有两张表时用前缀区分（如例外清单 eq / ef / ep）
export const listKeys = (prefix = "") => ({ q: `${prefix}q`, f: `${prefix}f`, p: `${prefix}p` });

export function readList(params, prefix = "", defaultFilter = "") {
  const k = listKeys(prefix);
  return { q: params.get(k.q) || "", f: params.get(k.f) || defaultFilter, p: params.get(k.p) || "" };
}

// 改筛选或搜索回到第 1 页；值等于默认筛选时不写进地址，地址保持干净
export function writeList(params, prefix, next, defaultFilter = "") {
  const k = listKeys(prefix);
  const n = new URLSearchParams(params);
  const put = (key, v) => { if (v) n.set(key, v); else n.delete(key); };
  if ("q" in next) { put(k.q, next.q); n.delete(k.p); }
  if ("f" in next) { put(k.f, next.f === defaultFilter ? "" : next.f); n.delete(k.p); }
  if ("p" in next) put(k.p, Number(next.p) > 1 ? String(next.p) : "");
  return n;
}
