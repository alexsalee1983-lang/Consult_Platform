// 六期 A141 知识全景（docs/知识中心整体架构.md 第三屏，示意 53）的纯逻辑；不引 React，便于 node --test 直接跑。
// 只表数量不表好坏：格子单色深浅随条数，不标红绿；能不能写看健康总览。

export const NO_BASIS = "只提示，不作依据";
// 资质边界：页面不得出现测评、认证结论类字样（页面测试用）
export const FORBIDDEN_WORDS = ["测评结论", "密评结论", "认证结论", "通过测评", "符合等保"];

// 0 条不着色；其余 12%～90% 的青色混合比例
export function shade(n, max) {
  if (!n || !max) return 0;
  return Math.round(12 + 78 * Math.min(n, max) / max);
}

export function healthLink(view, product, domain) {
  return view === "product" && product ? `/kb/health?cell=${encodeURIComponent(`${product}:${domain}`)}` : "/kb/health";
}

// #1150 D22：能看缺口与补齐的角色（负责人、知识管理员、知识专家）“看缺口”直达缺口与补齐（产品视图带格子）
export function gapsLink(view, product, domain) {
  return view === "product" && product ? `/kb/gaps?cell=${encodeURIComponent(`${product}:${domain}`)}` : "/kb/gaps";
}

export function linePoints(growth, w, h) {
  if (!growth?.length) return "";
  const max = Math.max(1, ...growth.map((g) => g.n));
  const step = growth.length > 1 ? w / (growth.length - 1) : 0;
  return growth.map((g, i) => `${Math.round(i * step)},${Math.round(h - (g.n / max) * h)}`).join(" ");
}

export function ringDash(rate, r) {
  const circ = 2 * Math.PI * r;
  return [circ * Math.max(0, Math.min(100, rate || 0)) / 100, circ];
}

export function panoramaQuery({ view = "ontology", product, industry, region, asOf } = {}) {
  const q = [["view", view]];
  if (view === "product" && product) q.push(["product", product]);
  if (industry) q.push(["industry", industry]);
  if (region) q.push(["region", region]);
  if (asOf) q.push(["as_of", asOf]);
  return new URLSearchParams(q).toString();
}

// issue 1586（v10 域详情）：各层条数 = 本域控制项该层条数合计，层序跟全景 layers 走（四层合并后自动跟上）
export function domainLayers(controls, layers) {
  return layers.map((layer) => ({ layer, n: controls.reduce((s, c) => s + (c.cells?.[layer] || 0), 0) }));
}

// issue 1586（v10 域详情“控制项状态”环）：取健康总览本域各产品章节状态合计（可写 / 勉强 / 不能写，未定义不计）；没有该域返回 null
export function domainChapters(overview, dkey) {
  const rows = (overview?.cells || []).map((r) => r.domains?.[dkey]).filter(Boolean);
  if (!rows.length) return null;
  const sum = (k) => rows.reduce((s, c) => s + (c[k] || 0), 0);
  return { writable: sum("writable"), weak: sum("weak"), blocked: sum("blocked") };
}
