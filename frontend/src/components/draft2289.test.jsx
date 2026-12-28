// 六期 issue 2289（总成 2.7“编辑器本地草稿；未保存离开提示”）：交付侧自由文本表单接本地草稿——
// 方案取舍（建议理由、一句理由）、记为变更、结论异议、转交。输入后卸载再挂载提示“恢复”；提交成功清草稿；有未保存登记离开提示。
// 普通档才落盘，严格保护不落盘（只登记未保存）。接口打桩，只用虚拟客户 BANK-A。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { DRAFT_PREFIX, clearDirty, hasDirty } from "../resilience.js";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "pm1" } }) }));
const { default: Tradeoffs } = await import("./Tradeoffs.jsx");
const { ChangeForm } = await import("./ChangeForm.jsx");
const { default: ConclusionDispute } = await import("./ConclusionDispute.jsx");
const { default: Handover } = await import("./Handover.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
beforeEach(() => {
  vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
  localStorage.clear(); clearDirty();
  stub.project = async () => ({ code: "BANK-A", tier: "standard" });
});
afterEach(() => { if (root) { act(() => root.unmount()); el.remove(); root = null; } for (const k in stub) delete stub[k]; });
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function mount(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  await tick(); await tick();
}
async function remount(node) { act(() => root.unmount()); el.remove(); root = null; await mount(node); }
const btn = (t) => [...el.querySelectorAll("button")].find((b) => b.textContent.includes(t));
const box = (label) => el.querySelector(`[aria-label="${label}"]`);
async function type(label, v) {
  const n = box(label);
  const proto = n.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  await act(async () => {
    Object.getOwnPropertyDescriptor(proto, "value").set.call(n, v);
    n.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
const click = async (t) => { await act(async () => { btn(t).click(); }); await tick(); };
const stored = (key) => localStorage.getItem(DRAFT_PREFIX + key);

// ---------- 方案取舍 ----------
const OPT = (key, text) => ({ key, text, cost: "", period: "", risk: "", roadmap: "" });
const VIEW = {
  constraints: [], badges: {}, rewrites: [], decided: [], appendix: [], manager: true, job: { status: "", error: "" },
  questions: [{ id: 9, title: "日志审计：自建还是采购", status: "open", recommendation: "B", reason: "受预算约束", decider: "consultant",
    options: [OPT("A", "自建"), OPT("B", "采购")] }],
};
const PV = { sections: [], roadmap_tasks: 0, appendix: ["B"], roadmap: "", badges: ["目标方案"] };

test("方案取舍·建议理由：卸载再挂载提示恢复，恢复回填；保存成功清草稿；有未保存登记离开提示", async () => {
  stub.tradeoffs = async () => VIEW;
  stub.tradeoffRecommend = async () => ({});
  await mount(<Tradeoffs code="BANK-A" />);
  await click("设为建议");
  await type("建议理由", "预算内可落地");
  expect(hasDirty()).toBe(true);
  expect(stored("tradeoff-rec:BANK-A:9")).toContain("预算内可落地");
  await remount(<Tradeoffs code="BANK-A" />);
  expect(el.textContent).toContain("未保存的建议理由");
  await click("恢复继续编辑");
  expect(box("建议理由").value).toBe("预算内可落地");
  await click("保存建议");
  expect(stored("tradeoff-rec:BANK-A:9")).toBeNull();
  expect(hasDirty()).toBe(false);
});

test("方案取舍·一句理由：恢复时重取联动预览并回填理由；确认选定后清草稿", async () => {
  stub.tradeoffs = async () => VIEW;
  stub.tradeoffPreview = async () => PV;
  stub.tradeoffChoose = async () => ({});
  await mount(<Tradeoffs code="BANK-A" />);
  await click("选定");
  await type("一句理由", "人力不足");
  expect(hasDirty()).toBe(true);
  await remount(<Tradeoffs code="BANK-A" />);
  expect(el.textContent).toContain("未保存的选定理由");
  await click("恢复继续编辑");
  expect(box("联动预览")).not.toBeNull();
  expect(box("一句理由").value).toBe("人力不足");
  await click("确认选定");
  expect(stored("tradeoff-why:BANK-A:9")).toBeNull();
  expect(hasDirty()).toBe(false);
});

test("严格保护不落盘，只登记未保存", async () => {
  stub.project = async () => ({ code: "BANK-A", tier: "strict" });
  stub.tradeoffs = async () => VIEW;
  await mount(<Tradeoffs code="BANK-A" />);
  await click("设为建议");
  await type("建议理由", "占位符理由");
  expect(hasDirty()).toBe(true);
  expect(stored("tradeoff-rec:BANK-A:9")).toBeNull();
});

// ---------- 记为变更 ----------
test("记为变更：卸载再挂载提示恢复；提交成功清草稿；有未保存登记离开提示", async () => {
  let sent = null;
  stub.registerChange = async (code, body) => { sent = body; return { reg_code: "CR-01" }; };
  const node = <ChangeForm code="BANK-A" origin="变更登记册" />;
  await mount(node);
  await type("变更说明", "客户要求增加一个分支机构");
  expect(hasDirty()).toBe(true);
  await remount(node);
  expect(el.textContent).toContain("未保存的变更说明");
  await click("恢复继续编辑");
  expect(box("变更说明").value).toBe("客户要求增加一个分支机构");
  await click("提交项目经理审批");
  expect(sent.request).toBe("客户要求增加一个分支机构");
  expect(stored("change:BANK-A:变更登记册")).toBeNull();
  expect(hasDirty()).toBe(false);
});

// ---------- 结论异议 ----------
const P = { code: "BANK-A", tier: "standard", deliverables: [{ code: "D4", title: "差距分析报告" }] };
test("结论异议：卸载再挂载提示恢复并展开表单；提交成功清草稿；有未保存登记离开提示", async () => {
  stub.clientFeedback = async () => ({});
  await mount(<ConclusionDispute p={P} />);
  await click("记录结论异议");
  await type("涉及结论", "第 3 项差距");
  await type("客户说法", "已有补偿措施");
  expect(hasDirty()).toBe(true);
  await remount(<ConclusionDispute p={P} />);
  expect(el.textContent).toContain("未保存的结论异议");
  await click("恢复继续编辑");
  expect(box("客户说法").value).toBe("已有补偿措施");
  await click("记为客户意见");
  expect(stored("dispute:BANK-A")).toBeNull();
  expect(hasDirty()).toBe(false);
});

// ---------- 转交 ----------
test("转交：交接摘要卸载再挂载提示恢复；确认转交成功清草稿；有未保存登记离开提示", async () => {
  const H = { id: 5, from_user: "c1", to_user: "c2", summary: "Agent 草稿", by_agent: true, counts: { todos: 2, deliverables: 1, interviews: 0 } };
  let got = null;
  stub.members = async () => [{ username: "pm1", display_name: "项目经理", project_role: "manager" },
    { username: "c1", display_name: "顾问甲" }, { username: "c2", display_name: "顾问乙" }];
  stub.handovers = async () => ({ items: [] });
  stub.draftHandover = async () => H;
  stub.confirmHandover = async (code, id, text) => { got = text; return { ...H, status: "done" }; };
  await mount(<Handover code="BANK-A" />);
  await act(async () => {
    for (const [l, v] of [["交出人", "c1"], ["接手人", "c2"]]) { box(l).value = v; box(l).dispatchEvent(new Event("change", { bubbles: true })); }
  });
  await click("生成交接摘要");
  await type("交接摘要正文", "Agent 草稿，补充：访谈纪要在共享区");
  expect(hasDirty()).toBe(true);
  await remount(<Handover code="BANK-A" />);
  expect(el.textContent).toContain("未保存的交接摘要");
  await click("恢复继续编辑");
  expect(box("交接摘要正文").value).toBe("Agent 草稿，补充：访谈纪要在共享区");
  await click("确认转交");
  expect(got).toBe("Agent 草稿，补充：访谈纪要在共享区");
  expect(stored("handover:BANK-A")).toBeNull();
  expect(hasDirty()).toBe(false);
});
