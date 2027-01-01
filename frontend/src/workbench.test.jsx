// issue 1528（A229）：工作台外壳 Workbench 前端测试——四按钮、来源色带与回跳、需更新重写 / 忽略、重开四种、逐条过翻页、定稿链从团队表取。
// 只用虚拟客户 BANK-A。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { mineOnly, paginate, reopenChoices, signChain } from "./bench/workbench.js";
import Workbench from "./components/Workbench.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
function Loc() { const l = useLocation(); return <i data-testid="loc">{l.pathname + l.search}</i>; }
async function render(node, path = "/project/BANK-A/n1-mat") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><Routes><Route path="*" element={<>{node}<Loc /></>} /></Routes></MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = el = null; });
const btn = (txt, scope = el) => [...scope.querySelectorAll("button")].find((b) => b.textContent.trim() === txt);
const click = async (b) => { await act(async () => { b.click(); }); };
const loc = () => el.querySelector("[data-testid=loc]").textContent;

const MEMBERS = [{ username: "pm1", display_name: "项目经理甲", project_role: "manager" }, { username: "c1", display_name: "顾问乙", project_role: "member" }];
const SRC = { label: "项目全景 · 范围", to: "/project/BANK-A/panorama?f=scope", what: "范围：总行 + 3 家分行" };
const STALE = { what: "范围新增信用卡中心", from: "启动会第 4 条", to: "/project/BANK-A/n1-meet" };
const doc = (n = 3) => ({
  key: "confirm", name: "范围与计划确认单", form: "doc",
  items: [
    { id: "h1", kind: "h", text: "一、范围" },
    { id: "p1", text: "本项目覆盖 BANK-A 总行。", src: SRC },
    { id: "p2", text: "调研分两批。", stale: STALE, src: SRC },
    { id: "p3", text: "交付件 6 份。", mine: true },
    ...Array.from({ length: n - 3 }, (_, i) => ({ id: `x${i}`, text: `条目 ${i + 1}` })),
  ],
  review: { comments: [{ who: "项目经理甲", text: "范围要写清分行" }], basis: [{ label: "合同第 3 条" }], versions: [{ v: "v1", note: "11-20 起草" }] },
});
const TABS = [{ key: "todo", name: "待确认事项", form: "table", columns: ["事项"], items: [{ id: "t1", cells: ["分行名单"], mine: true }] }, doc()];

test("纯逻辑：定稿链从团队表取，标准深度项目经理兼任，深度交付缺签署人不放行", () => {
  const std = signChain(MEMBERS, { depth: "standard", drafter: "顾问乙" });
  expect(std.ok).toBe(true);
  expect(std.steps.map((s) => s.role)).toEqual(["起草", "复核", "签署"]);
  expect(std.steps[2]).toMatchObject({ who: "项目经理甲", concurrent: true });
  const deep = signChain(MEMBERS, { depth: "deep" });
  expect(deep.steps.map((s) => s.role)).toEqual(["起草", "复核", "知识专家审阅", "签署"]);
  expect(deep.ok).toBe(false);
  const deep2 = signChain([...MEMBERS, { username: "s1", display_name: "签署人丙", project_role: "member", signer: true }], { depth: "deep" });
  expect(deep2.ok).toBe(true);
  expect(deep2.steps.at(-1).who).toBe("签署人丙");
});

test("纯逻辑：重开四种与范围基线、只看待我处理、分页", () => {
  expect(reopenChoices("always")).toEqual(["always"]);
  expect(reopenChoices("correction")).toEqual(["correction"]);
  expect(reopenChoices("version")).toEqual(["correction", "version"]);
  expect(reopenChoices("never")).toEqual([]);
  expect(reopenChoices("version", { baseline: true })).toEqual([]);
  expect(mineOnly(doc().items).map((i) => i.id)).toEqual(["h1", "p2", "p3"]);
  const p = paginate(Array.from({ length: 45 }, (_, i) => i), 2);
  expect([p.pages, p.page, p.rows.length, p.paged]).toEqual([3, 2, 5, true]);
  expect(paginate([1, 2]).paged).toBe(false);
});

test("三栏与页签：页签按给定依赖顺序，角标待处理数与需更新，首次作业指导默认展开", async () => {
  await render(<Workbench title="启动材料" tabs={TABS} members={MEMBERS} guide={{ text: "先核待确认事项。", to: "/project/BANK-A/n1-mat?guide=1" }} />);
  const tabs = [...el.querySelectorAll("[role=tab]")];
  expect(tabs.map((t) => t.textContent.replace(/\s+/g, ""))).toEqual(["待确认事项1", "范围与计划确认单1"]);
  expect(tabs[1].querySelector("[aria-label=需更新]")).not.toBeNull();
  expect(el.querySelector("[aria-label=目录]")).not.toBeNull();
  expect(el.querySelector("[aria-label=编辑区] table")).not.toBeNull();
  expect(el.querySelector("[aria-label='审阅 · 依据 · 版本']")).not.toBeNull();
  expect(el.querySelector("details.wb-guide").open).toBe(true);
  // issue 2583：同演示 v10.2 工作台不另起标题（节点名在页头），标题只作区域名
  expect(el.querySelector("h2")).toBeNull();
  expect(el.querySelector("[aria-label='工作台 · 启动材料']")).not.toBeNull();
  // issue 2583：外壳同演示 v10.2 用 .wb，不是面板卡片（否则版面对比把里面第一个标题当成多出的面板）
  expect(el.querySelector("[aria-label='工作台 · 启动材料']").matches(".wb:not(.pnl)")).toBe(true);
});

test("页头四按钮：只看待我处理写地址、导出编辑、导入刷新（未接时置灰）、定稿弹定稿链", async () => {
  const onExport = vi.fn(), onFinal = vi.fn();
  await render(<Workbench title="启动材料" tabs={[doc()]} members={MEMBERS} drafter="顾问乙" onExport={onExport} onFinal={onFinal} />);
  await click(btn("只看待我处理"));
  expect(loc()).toContain("mine=1");
  expect(el.querySelector("[data-item=p1]")).toBeNull();
  expect(el.querySelector("[data-item=p3]")).not.toBeNull();
  await click(btn("导出编辑"));
  expect(onExport).toHaveBeenCalledWith(expect.objectContaining({ key: "confirm" }));
  expect(btn("导入刷新").disabled).toBe(true);
  await click(btn("定稿"));
  const dlg = el.querySelector("dialog[aria-label='定稿 · 启动材料']");
  expect(dlg.textContent).toContain("签署 · 项目经理甲（项目经理兼任）");
  await click(btn("确认定稿", dlg));
  expect(onFinal).toHaveBeenCalledWith(expect.objectContaining({ ok: true }), "sign");
});

test("导入刷新接上统一导入页后可点", async () => {
  const onImport = vi.fn();
  await render(<Workbench tabs={[doc()]} onImport={onImport} />);
  await click(btn("导入刷新"));
  expect(onImport).toHaveBeenCalled();
});

// issue 1532（v10 全量点击走查）：工作台没单独接导入时，“导入刷新”打开页头“导入”同一个抽屉（演示 v10“导入 · 同一个抽屉”），不再常灰
test("导入刷新没单独接时打开统一导入抽屉", async () => {
  await render(<Workbench tabs={[doc()]} projectCode="BANK-A" />);
  expect(btn("导入刷新").disabled).toBe(false);
  await click(btn("导入刷新"));
  expect(el.querySelector("[aria-label='导入面板']")).not.toBeNull();
});

test("来源色带：点开“这段来自”可回跳上游；改到它时问是否写回项目全景", async () => {
  const onEdit = vi.fn();
  await render(<Workbench tabs={[doc()]} onEdit={onEdit} />);
  const p1 = el.querySelector("[data-item=p1]");
  expect(p1.className).toContain("wb-src");
  await click(btn("来自 项目全景 · 范围", p1));
  const d = el.querySelector("dialog[aria-label='这段来自 项目全景 · 范围']");
  expect(d.textContent).toContain("范围：总行 + 3 家分行");
  await click(d.querySelector("a.rel"));
  expect(loc()).toBe("/project/BANK-A/panorama?f=scope");
});

test("改上游段落：选“同时改项目全景”回写，普通段落直接保存", async () => {
  const onEdit = vi.fn();
  await render(<Workbench tabs={[doc()]} onEdit={onEdit} />);
  const p1 = el.querySelector("[data-item=p1]");
  await click(btn("改", p1));
  const ta = p1.querySelector("textarea");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "本项目覆盖 BANK-A 总行与 3 家分行。");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click(btn("保存", p1));
  expect(onEdit).not.toHaveBeenCalled();
  await click(btn("同时改项目全景（新修订）"));
  expect(onEdit).toHaveBeenCalledWith(expect.objectContaining({ key: "confirm" }), expect.objectContaining({ id: "p1" }), "本项目覆盖 BANK-A 总行与 3 家分行。", true);
});

test("需更新：看变了什么（来自哪场会）、让 Agent 重写这一段、忽略", async () => {
  const onRewrite = vi.fn(), onIgnore = vi.fn();
  await render(<Workbench tabs={[doc()]} onRewrite={onRewrite} onIgnore={onIgnore} />);
  const p2 = el.querySelector("[data-item=p2]");
  await click(btn("看变了什么", p2));
  const d = el.querySelector("dialog[aria-label=变了什么]");
  expect(d.textContent).toContain("范围新增信用卡中心");
  expect(d.textContent).toContain("启动会第 4 条");
  await click(btn("关闭", d));
  await click(btn("让 Agent 重写这一段", p2));
  expect(onRewrite).toHaveBeenCalledWith(expect.objectContaining({ key: "confirm" }), expect.objectContaining({ id: "p2" }));
  await click(btn("忽略", p2));
  expect(onIgnore).toHaveBeenCalledWith(expect.objectContaining({ key: "confirm" }), expect.objectContaining({ id: "p2" }));
});

async function openReopen(props) {
  await render(<Workbench title="确认单" tabs={[doc()]} state="done" changeTo="/project/BANK-A/change" {...props} />);
  await click(btn("重开"));
  return el.querySelector("dialog[aria-label='重开 · 确认单']");
}

test("重开 · 一直可改：已定稿仍可直接改，弹框只说明", async () => {
  const d = await openReopen({ reopen: "always" });
  expect(d.textContent).toContain("一直可改，直接改即留修订");
  expect(btn("版本重开", d)).toBeUndefined();
  expect(el.querySelector("[data-item=p3] button").textContent).toBe("改");
});

test("重开 · 单条更正：只给单条更正", async () => {
  const onReopen = vi.fn();
  const d = await openReopen({ reopen: "correction", onReopen });
  expect(btn("版本重开", d)).toBeUndefined();
  await click(btn("单条更正", d));
  expect(onReopen).toHaveBeenCalledWith("correction", "");
});

test("重开 · 版本重开：原因必填", async () => {
  const onReopen = vi.fn();
  const d = await openReopen({ reopen: "version", onReopen });
  expect(btn("版本重开", d).disabled).toBe(true);
  const ta = d.querySelector("textarea[aria-label=重开原因]");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "客户新增分行");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click(btn("版本重开", el.querySelector("dialog")));
  expect(onReopen).toHaveBeenCalledWith("version", "客户新增分行");
  expect(el.querySelector("[data-item=p3] button")).toBeNull();
});

test("重开 · 不可重开与范围基线：只能走变更登记册", async () => {
  let d = await openReopen({ reopen: "never" });
  expect(d.textContent).toContain("这份文件不可重开");
  expect(d.querySelector("a.rel").getAttribute("href")).toBe("/project/BANK-A/change");
  act(() => root.unmount()); el.remove();
  d = await openReopen({ reopen: "version", baseline: true });
  expect(d.textContent).toContain("范围基线只能经变更重开");
  expect(btn("版本重开", d)).toBeUndefined();
});

test("超 20 条分页，逐条过显示第几项 / 共几项并能翻", async () => {
  await render(<Workbench tabs={[doc(45)]} />);
  expect(el.textContent).toContain("第 1 页 / 共 3 页 · 共 46 项");
  await click(btn("下一页"));
  expect(el.textContent).toContain("第 2 页 / 共 3 页");
  await click(btn("逐条过"));
  expect(el.textContent).toContain("第 21 项 / 共 46 项");
  await click(btn("下一项"));
  expect(el.textContent).toContain("第 22 项 / 共 46 项");
  expect(el.querySelectorAll("[aria-label=编辑区] [data-item]").length).toBe(1);
});

test("审阅栏：口径提示（A223）与审级批量通过（A224）未接入时不显示", async () => {
  await render(<Workbench tabs={[doc()]} />);
  expect(el.querySelector("[aria-label=口径提示]")).toBeNull();
  expect(btn("按审级批量通过")).toBeUndefined();
  act(() => root.unmount()); el.remove();
  const onBatchPass = vi.fn();
  await render(<Workbench tabs={[doc()]} hints={["避免“不合规”，用“差距”"]} onBatchPass={onBatchPass} />);
  expect(el.querySelector("[aria-label=口径提示]").textContent).toContain("用“差距”");
  await click(btn("按审级批量通过"));
  expect(onBatchPass).toHaveBeenCalled();
});
