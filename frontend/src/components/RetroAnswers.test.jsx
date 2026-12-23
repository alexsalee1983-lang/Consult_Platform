// issue 1339（54-v4 f-retro）：② 三问（diff 空时预填、项目经理保存只传三问）、团队补充（待填进“我的任务”、成员补一条 / 撤回）、
// ⑤ 后续机会（登记、确认转商务、删除；成员只看）。接口一律打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { RetroAnswers, Opportunities, initialAnswers } = await import("./RetroAnswers.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { if (root) { act(() => root.unmount()); el.remove(); root = null; } for (const k in stub) delete stub[k]; });

const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));
function type(node, value) {
  const proto = node.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value").set.call(node, value);
  node.dispatchEvent(new Event("input", { bubbles: true }));
}
const QS = [["diff", "哪里和预期不一样"], ["keep", "做得好、下次保持"], ["next", "下次怎么做"]];
const ANS = (over = {}) => ({
  questions: QS.map(([key, name]) => ({ key, name, text: "", by: "", at: null })),
  prefill_diff: "周期超 6 天；签字前改动率 28%", started: false,
  team: [{ username: "xuqing", text: "", at: null, done: false }], pending: ["xuqing"], mine: "",
  can_edit: true, can_supplement: false, closed: false, limit: 500, ...over });

test("initialAnswers：diff 为空时用预填，填过的照原文", () => {
  expect(initialAnswers(ANS())).toEqual({ diff: "周期超 6 天；签字前改动率 28%", keep: "", next: "" });
  const a = ANS();
  a.questions[0].text = "已改";
  expect(initialAnswers(a).diff).toBe("已改");
});

test("项目经理：三问预填可改，保存只传三问；团队待填列出", async () => {
  stub.retroAnswers = vi.fn(async () => ANS());
  stub.saveRetroAnswers = vi.fn(async () => ({}));
  const onLoaded = vi.fn();
  const c = await render(<RetroAnswers code="BANK-A" onLoaded={onLoaded} />);
  expect(onLoaded).toHaveBeenCalled();
  expect(c.querySelector('textarea[aria-label="哪里和预期不一样"]').value).toBe("周期超 6 天；签字前改动率 28%");
  expect(c.textContent).toContain("（已预填，可改）");
  expect(c.textContent).toContain("（会变成候选）");
  await act(async () => type(c.querySelector('textarea[aria-label="下次怎么做"]'), " 启动会挑明牵头部门 "));
  await act(async () => btn(c, "保存三问").click());
  expect(stub.saveRetroAnswers).toHaveBeenCalledWith("BANK-A",
    { diff: "周期超 6 天；签字前改动率 28%", keep: "", next: "启动会挑明牵头部门" });
  expect(c.querySelector('[aria-label="团队补充"]').textContent).toContain("xuqing");
  expect(c.querySelector('[aria-label="团队补充"]').textContent).toContain("待填");
});

test("成员：三问只读，补一条与撤回", async () => {
  const a = ANS({ can_edit: false, can_supplement: true, started: true, mine: "访谈提纲要提前给" });
  a.questions[2].text = "差距等级口径放进启动会";
  stub.retroAnswers = vi.fn(async () => a);
  stub.saveRetroTeam = vi.fn(async () => ({}));
  const c = await render(<RetroAnswers code="BANK-A" />);
  expect(c.querySelector('textarea[aria-label="下次怎么做"]')).toBeNull();
  expect(c.textContent).toContain("差距等级口径放进启动会");
  expect(btn(c, "保存三问")).toBeUndefined();
  expect(c.querySelector('[aria-label="团队补充"]').textContent).toContain("已进其“我的任务”");
  const t = c.querySelector('textarea[aria-label="我补一条"]');
  expect(t.value).toBe("访谈提纲要提前给");
  await act(async () => btn(c, "撤回").click());
  expect(stub.saveRetroTeam).toHaveBeenCalledWith("BANK-A", "");
});

test("复盘已提交：三问只读，不出保存", async () => {
  stub.retroAnswers = vi.fn(async () => ANS({ can_edit: false, closed: true }));
  const c = await render(<RetroAnswers code="BANK-A" />);
  expect(c.querySelectorAll("button")).toHaveLength(0);
  expect(c.textContent).toContain("三问只读");
});

const OPP = (can_edit = true) => ({ can_edit, note: "只记机会名和规模，不带客户原文", items: [
  { id: 1, name: "整改实施", scale: "约 3 个月", status: "handed", status_name: "已转商务" },
  { id: 2, name: "监管检查前预演", scale: "", status: "draft", status_name: "待确认" }] });

test("后续机会：项目经理登记、确认转商务、删除；已转商务的不出按钮", async () => {
  stub.opportunities = vi.fn(async () => OPP());
  stub.addOpportunity = vi.fn(async () => ({}));
  stub.handOverOpportunity = vi.fn(async () => ({}));
  stub.removeOpportunity = vi.fn(async () => null);
  const c = await render(<Opportunities code="BANK-A" />);
  const li = c.querySelectorAll('[aria-label="后续机会列表"] li');
  expect(li[0].textContent).toContain("整改实施（约 3 个月）");
  expect(li[0].querySelectorAll("button")).toHaveLength(0);
  await act(async () => btn(li[1], "确认转商务").click());
  expect(stub.handOverOpportunity).toHaveBeenCalledWith("BANK-A", 2);
  await act(async () => btn(c.querySelectorAll('[aria-label="后续机会列表"] li')[1], "删除").click());
  expect(stub.removeOpportunity).toHaveBeenCalledWith("BANK-A", 2);
  expect(btn(c, "登记机会").disabled).toBe(true);
  await act(async () => type(c.querySelector('input[aria-label="机会名"]'), "年度复评"));
  await act(async () => type(c.querySelector('input[aria-label="规模"]'), "2028-01"));
  await act(async () => btn(c, "登记机会").click());
  expect(stub.addOpportunity).toHaveBeenCalledWith("BANK-A", "年度复评", "2028-01");
  expect(c.textContent).toContain("不带客户原文");
});

test("后续机会：成员只看，不出登记框", async () => {
  stub.opportunities = vi.fn(async () => OPP(false));
  const c = await render(<Opportunities code="BANK-A" />);
  expect(c.querySelectorAll("button")).toHaveLength(0);
  expect(c.querySelector('input[aria-label="机会名"]')).toBeNull();
});
