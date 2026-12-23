// issue 2034（v10 对齐第 4 步）第 17、18 页：中期材料（p59-mid-pack）与导入刷新（p59-import）的 A 类差异逐条落地。接口打桩，只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};   // 未填的接口一直挂起
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (k === "research" || k === "collect"
    ? new Proxy({}, { get: (__, j) => (...a) => (stub[k]?.[j] || (() => new Promise(() => {})))(...a) })
    : (...a) => (stub[k] || (() => new Promise(() => {})))(...a)) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "c1", displayName: "许晴", roles: ["consultant"] }, logout: async () => {} }),
}));
vi.mock("./Deliverable.jsx", () => ({ default: ({ dcode }) => <div aria-label="交付件工作台">{dcode}</div> }));
const { ReportPage } = await import("./StepPages2.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><ReportPage code="BANK-A" /></MemoryRouter>); });
  await flush(); await flush();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const heads = (c) => [...c.querySelectorAll("h2,h3,h4")].map((h) => h.textContent);
const ths = (c) => [...c.querySelectorAll("table")].map((t) => [...t.querySelectorAll("th")].map((x) => x.textContent).join("|"));
const btn = (c, t) => [...c.querySelectorAll("button,a[href]")].find((b) => b.textContent.replace(/^→ /, "").startsWith(t));
const PROJECT = { code: "BANK-A", industry: "银行", service: "数据安全咨询", phase_name: "调研", phase: 1, tier: "standard", week: 4,
  depth: "standard", deliverables: [{ code: "D4", title: "差距分析报告", status: "drafting" }], confirmations: [] };
const FACTS = [
  { id: 1, kind: "closed", fact_status: "pending", credibility: 1, domain: "访问与日志", source: "oral", channel: "onsite", qid: "Q-08",
    label: "日志留存 90 天与 180 天不一致", respondent_role: "信息科技部", conflict: true },
  { id: 2, kind: "closed", fact_status: "confirmed", credibility: 3, domain: "分类分级", source: "document", channel: "prefill", qid: "Q-03",
    label: "已有分级标准草案", respondent_role: "数据安全领导小组办公室", text: "D-01" },
];
function base() {
  stub.project = async () => PROJECT;
  stub.surveyFacts = async () => FACTS;
  stub.collect = { digests: async () => ({
    survey: { radar: [], conflicts: [{ qid: "Q-11", control: "数据安全风险评估" }], unanswered: [{ qid: "Q-03", control: "数据处理活动清单", dept: "信息科技部" }] },
    interview: [{ checkpoint: "对外提供与共享", points: [{ code: "P-1", statement: "有审批流程，合规审查无记录", dept: "法律合规部", state_name: "有说法", leads: 1 }] }],
    observe: [{ checkpoint: "机房门禁与访客登记", counts: { meets: 4, partly: 1 } }],
  }) };
  stub.deliverable = async () => ({ code: "D4", title: "差距分析报告", status: "drafting", revision: 3, updated_by: "许晴", updated_at: "2027-01-07T08:00:00",
    totals: { evidence: 12, knowledge: 5, inferred: 2, unresolved: 0 },
    sections: [{ seq: 1, title: "治理与组织", stale: "" }, { seq: 3, title: "分类分级", stale: "事实清单 F-02 已更正" }] });
  stub.signoff = async () => ({ status: "drafting", history: [{ action: "submit", revision: 2, actor: "许晴", created_at: "2027-01-04T08:00:00" }] });
  stub.comments = async () => ({ items: [{ key: "x1", source: "expert", source_name: "知识专家", seq: 3, text: "3.3 第一句补部门台账", status: "open" }] });
  stub.members = async () => [{ username: "pm1", display_name: "林舟", project_role: "manager" }];
  stub.reviewTier = async () => ({ level: "sign" });
}

test("中期材料：页头标题、区块、四张表头、两个图表、按钮（A-17-1～A-17-5）", async () => {
  base();
  const c = await render("/project/BANK-A/n3-report");
  expect(c.querySelector("h1").textContent).toContain("中期材料");                       // A-17-1
  const hs = heads(c);
  for (const h of ["评论与批注", "依据", "项目级汇总", "版本", "评审签署链"]) expect(hs).toContain(h);   // A-17-2
  const t = ths(c);
  for (const h of ["事实|领域|来源|置信|处理", "控制项|触发|来源|去向", "控制项|要点（按部门聚合）|证据线索|客户意见", "观察|符合|部分|不符合|未看到"]) expect(t).toContain(h);   // A-17-3
  expect(c.querySelectorAll("svg[role=img]").length).toBeGreaterThanOrEqual(2);         // A-17-4 热图 + 置信度环
  expect(c.querySelector('svg[aria-label^="领域 × 来源"]')).toBeTruthy();
  expect(c.querySelector('svg[aria-label^="置信度环"]')).toBeTruthy();
  for (const b of ["定稿", "逐条确认", "去审", "去改第", "下一页"]) expect(btn(c, b), b).toBeTruthy();   // A-17-5
  expect(btn(c, "去审").textContent).toContain("第 3 章");                               // 需更新的章优先
  expect(btn(c, "逐条确认").getAttribute("href")).toBe("/project/BANK-A/n3-report?part=facts");
  expect(btn(c, "去改第").getAttribute("href")).toBe("/project/BANK-A/n3-report?part=slides");
  const txt = c.textContent;
  expect(txt).toContain("日志留存 90 天与 180 天不一致");
  expect(txt).toContain("部门间矛盾");
  expect(txt).toContain("有审批流程，合规审查无记录（法律合规部）");
  expect(txt).toContain("3.3 第一句补部门台账");
  expect(txt).toContain("复核 · 林舟");
  expect(c.querySelector('[aria-label="交付件工作台"]').textContent).toBe("D4");          // 差距报告工作台仍在
});

test("导入刷新：页签与标题、三个区块、图表、按钮；逐处对比走统一导入，应用到中期材料带接受项（A-18-1～A-18-4）", async () => {
  base();
  const calls = [];
  stub.importFile = async () => ({ batch: "b1", filename: "差距报告_客户批注版.docx", type: "edit", type_name: "材料编辑稿", target: "D4", status: "matched",
    items: [{ id: "s3", where: "第 3 章 分类分级", old: "未建立", new: "已起草未发布", source: "X-1", status: "matched" },
      { id: "s5", where: "第 5 章 对外提供", old: "", new: "补合规审查", source: "X-1", status: "matched" }] });
  stub.importApply = async (...a) => { calls.push(a); return { changed: [{ seq: 3, version: 4 }] }; };
  const c = await render("/project/BANK-A/n3-report?tab=import");
  expect([...c.querySelectorAll('[role="tab"]')].map((b) => b.textContent)).toContain("导入刷新");
  expect(c.querySelector("h1").textContent).toContain("导入刷新");                       // A-18-1
  const hs = heads(c);
  for (const h of ["逐处对比", "对不上编号的内容 · Agent 归类", "机密级检测"]) expect(hs).toContain(h);   // A-18-2
  expect(c.querySelector('svg[role=img][aria-label^="导入流水线"]')).toBeTruthy();          // A-18-3
  for (const b of ["逐处对比", "全部接受", "全部拒绝", "应用到中期材料", "接受", "拒绝", "改为意见"]) expect(btn(c, b), b).toBeTruthy();   // A-18-4
  expect(btn(c, "应用到中期材料").disabled).toBe(true);
  const input = c.querySelector('input[aria-label="选择客户批注版"]');
  const f = new File(["x"], "差距报告_客户批注版.docx");
  Object.defineProperty(input, "files", { value: [f] });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
  await flush();
  expect(c.textContent).toContain("第 3 章 分类分级");
  expect(c.textContent).toContain("已通过");
  await act(async () => { btn(c, "全部接受").click(); });
  await act(async () => { btn(c, "应用到中期材料").click(); });
  await flush();
  expect(calls[0][1]).toBe("b1");
  expect(calls[0][3]).toEqual(["s3", "s5"]);
  expect(c.textContent).toContain("已写回：第 3 章 v4");
});

test("导入刷新：机密级检测命中时只展示后端结果，整份拦截", async () => {
  base();
  stub.importFile = async () => { throw Object.assign(new Error("x"), { detail: { blocked: true, summary: "发现机密级内容：网络拓扑与 IP 规划，整份未收" } }); };
  const c = await render("/project/BANK-A/n3-report?tab=import");
  const input = c.querySelector('input[aria-label="选择客户批注版"]');
  Object.defineProperty(input, "files", { value: [new File(["x"], "a.docx")] });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
  await flush();
  const box = c.querySelector('[aria-label="机密级检测"]').textContent;
  expect(box).toContain("已拦截");
  expect(box).toContain("网络拓扑与 IP 规划");
});
