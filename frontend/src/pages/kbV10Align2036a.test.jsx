// issue 2036 A 类（60-v10 kpano / kprod / kdom 对齐）：与 e2e/v10-diff.spec.js 同口径——区块 h3、页签、切换项、表头、按钮；接口打桩，只用虚拟数据
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { FORBIDDEN_WORDS } from "../kbPanorama.js";

const LAYERS = ["依据", "方法", "实践", "样例", "行业参考"];
const dom = (key, name, n) => ({ key, name, controls: 3, checkpoints: 9, in_view: null, new_30d: n,
  cells: { 依据: n * 4, 方法: n, 实践: 0, 样例: 0, 行业参考: 1 } });
const PANO = () => ({
  view: "ontology", product: null, as_of: null, layers: LAYERS,
  domains: [dom("GOV", "治理与战略", 2), dom("MON", "安全监测与运营", 5)],
  totals: { items: 30, controls: 6, checkpoints: 18, mounted_rate: 87, new_30d: 7, unmounted: 4, levels: { S1: 60, S2: 40 } },
  coverage: [{ key: "MLPS", label: "等保 2.0", rate: 92, controls: 5, clauses: 40 }],
  types: [{ label: "依据原文", n: 20 }],
  growth: [{ date: "2026-09-08", n: 10 }, { date: "2026-12-07", n: 30 }],
  reuse: { top: [{ doc_id: "KB-000009", title: "虚拟告警分级模板", citations: 37, last_cited: "2026-12-07" }], zero: 3 },
  options: { products: [{ code: "SOC", name: "SOC 运营体系设计" }, { code: "IRE", name: "IRE 事件响应" }, { code: "DSM", name: "DSM 数据安全管理体系" }],
    industries: ["银行"], regions: { CN: "中国大陆" } },
});
const ITEMS = [
  { doc_id: "KB-000001", title: "虚拟告警分级锚定", layer: "方法", domain: "MON", control_ids: ["SOC.MET.05"], current: { id: 1, version: 3, review_date: "2027-06-01" },
    retired: false, source: "公司做法", citations: 12 },
  { doc_id: "KB-000002", title: "虚拟待认可做法", layer: "实践", domain: "MON", control_ids: ["SOC.MET.05"], current: null, retired: false },
  { doc_id: "KB-000003", title: "虚拟行业参考写法", layer: "行业参考", domain: "GOV", control_ids: [], current: { id: 3, version: 1 }, retired: false },
  { doc_id: "KB-000004", title: "虚拟已归档", layer: "依据", domain: "GOV", control_ids: [], current: { id: 4, version: 1 }, retired: true },
];
// #2566：条目接口按附录 H.2 打桩——服务端筛选（status / layer / q），回 { items, offset, total }；不带 offset 的全量调用（域详情）回数组
const SERVER = { active: (x) => !x.retired, pending: (x) => !x.retired && !x.current, published: (x) => !x.retired && !!x.current,
  archive_candidate: (x) => !!x.archive_candidate, superseded: (x) => !!x.superseded };
function serverItems(q) {
  if (q.offset === undefined) return ITEMS;
  const rows = ITEMS.filter((x) => (q.layer ? x.layer === q.layer : (SERVER[q.status] || SERVER.active)(x)))
    .filter((x) => !q.q || `${x.doc_id}${x.title}`.includes(q.q));
  return { items: rows.slice(q.offset, q.offset + q.limit), offset: q.offset, total: rows.length };
}
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    kbPanorama: async () => PANO(),
    kbPanoramaDomain: async () => ({ key: "MON", name: "安全监测与运营", items: 25, checkpoints: 9, products: ["SOC"],
      controls: [{ id: "SOC.MET.05", name: "告警分级与研判", products: ["SOC"], checkpoints: 3, citations: 12, state: "可写",
        clauses: { MLPS: ["8.1.5.4"], ISO: ["A.8.16"], CSF: [] }, cells: { 依据: 3, 方法: 2, 实践: 1, 样例: 0, 行业参考: 0 } }] }),
    kbItemList: async (q = {}) => serverItems(q),
    kbHealthOverview: async () => ({ cells: [{ product: "SOC", domains: { MON: { writable: 4, weak: 2, blocked: 1, undefined: 0 } } }] }),
    kbItemsBatch: async (ids) => ({ done: ids, skipped: [] }),
    kbGapAssignees: async () => ({ people: [] }),
    kbGapBoard: async () => ({ rows: [{ id: 9, need: "安全运营指标与报告 · 样例", layer: "样例", cell: "SOC:MON", state: "不能写", how: "项目起草时发现", wait: "等专家", who: "vx_exp" }] }),
    kbProduct: async () => ({
      code: "SOC", name: "SOC 运营体系设计", coverage: { rate: 76, covered: 19, total: 25 },
      baseline: { version: "v1", expert_review: "pending", pack: { version: "v1", date: "2026-12-15" } }, in_use: 1, candidates: 3,
      tabs: { scope: [{ domain: "GOV", control: "SOC.ORG.01", name: "运营组织", checkpoints: 6, required: true, layer: "产品基线" }],
        roles: [], questions: [], observe: [], docs: [], outputs: [] },
      samples: [{ key: "R1", title: "示例报告 · BANK-A（虚拟）", source: "虚拟项目 · 统筹首稿", purpose: "写法参照" }],
    }),
  },
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["knowledge_admin"] } }) }));
const { default: KbPanorama } = await import("./KbPanorama.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; });
const render = async (url) => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[url]}><KbPanorama /></MemoryRouter>); });
  await act(async () => {});
};
const txt = (sel) => [...el.querySelectorAll(sel)].map((x) => x.textContent.trim());
const btns = () => txt("button,a[href],[role=button]");
const segs = () => [...el.querySelectorAll(".u-seg")].map((g) => [...g.querySelectorAll("button")].map((b) => b.textContent.trim()).join("|"));
const ths = () => [...el.querySelectorAll("table")].map((t) => [...t.querySelectorAll("th")].map((x) => x.textContent.trim()).join("|"));

test("A-29 kpano：h3 区块、切换项、条目表头、按钮与筛选芯片（带数）", async () => {
  await render("/kb/panorama");
  const h3 = txt("h3");
  for (const h of ["12 域 × 4 层", "标准映射", "引用与复用", "行业参考", "条目"]) expect(h3).toContain(h);
  expect(segs()).toContain("现状|对照某日");
  expect(ths().some((t) => t.endsWith("条目|标题|域|层|来源|被引用|状态"))).toBe(true);
  const b = btns();
  for (const x of ["→ 产品", "只看行业参考", "上一页", "下一页", "确认", "退回", "归档", "转派"]) expect(b).toContain(x);
  // #2566（v10.2）：条目表上方四个通用按钮删去；服务端分页后芯片只给当前筛选的条数（全部 = 未归档 3）
  for (const x of ["认可", "抽检", "裁决", "补这个"]) expect(b).not.toContain(x);
  for (const x of ["全部 3", "待认可", "已发布", "行业参考", "归档候选", "已换版"]) expect(b).toContain(x);
  expect(el.querySelector("a[href*='page=product']").getAttribute("href")).toContain("product=SOC");
  for (const w of FORBIDDEN_WORDS) expect(el.textContent).not.toContain(w);
});

test("A-29-2 对照日期写进切换项文字；A-29 筛选与页码写进地址、只看行业参考只剩一条", async () => {
  await render("/kb/panorama?mode=asof&as_of=2026-12-01");
  expect(segs()).toContain("现状|对照 2026-12-01");
  await act(async () => { [...el.querySelectorAll("button")].find((x) => x.textContent === "只看行业参考").click(); });
  const rows = el.querySelectorAll("table.tbl[aria-label='条目列表'] tbody tr");
  expect(rows.length).toBe(1);
  expect(rows[0].textContent).toContain("KB-000003");
});

test("A-31 kdom：h1 带序号域名、h3 区块、三张表头、按钮与缺口编号链接", async () => {
  await render("/kb/panorama?domain=MON");
  expect(el.querySelector("h1").textContent).toBe("02 安全监测与运营");
  const h3 = txt("h3");
  for (const h of ["4 层覆盖", "控制项状态", "控制项", "条目", "缺口"]) expect(h3).toContain(h);
  const t = ths();
  expect(t).toContain("编号|控制项|依据|方法|实践|样例|对应条款|引用|状态");
  expect(t).toContain("条目|标题|层|来源 / 认可|有效期|引用");
  expect(t).toContain("缺口|层|状态|怎么来的|卡在");
  const b = btns();
  for (const x of ["我来投料", "补经验", "看差异", "看缺口", "G-009"]) expect(b).toContain(x);
  // 本域条目只列挂在本域控制项上的两条
  expect(el.textContent).toContain("KB-000001");
  expect(el.textContent).not.toContain("KB-000003");
  expect(el.textContent).toContain("8.1.5.4");
});

test("A-30 kprod：h1 产品、六页签、产品切换项、h3 区块、表头、图表一个、去版本与审批", async () => {
  await render("/kb/panorama?view=product&product=SOC&page=product");
  expect(el.querySelector("h1").textContent).toBe("产品");
  expect(txt("[role=tab]")).toEqual(["范围", "分工", "问卷", "观察", "资料", "交付件结构"]);
  expect(segs()).toContain("SOC 运营体系设计|IRE 事件响应|DSM 数据安全管理体系");
  expect(txt(".u-seg button")).not.toContain("现状");
  const h3 = txt("h3");
  for (const h of ["三层继承", "黄金样例"]) expect(h3).toContain(h);
  const t = ths();
  expect(t).toContain("样例|来源|用途");
  expect(t).toContain("域|控制项|检查点|层");
  expect(el.querySelectorAll("svg.ch, canvas, svg[role=img], .chart svg").length).toBe(1);
  const b = btns();
  expect(b).toContain("→ 去版本与审批");
  expect(b).toContain("看差异");
  expect([...el.querySelectorAll("a")].find((a) => a.textContent === "→ 去版本与审批").getAttribute("href")).toBe("/settings/rules?tab=ver");
  // 切换产品改地址里的 product 参数后重新取数（桩返回同一份，这里只看地址）
  await act(async () => { [...el.querySelectorAll(".u-seg button")].find((x) => x.textContent.startsWith("IRE")).click(); });
  await act(async () => {});
  expect(el.querySelector("h1").textContent).toBe("产品");
});
