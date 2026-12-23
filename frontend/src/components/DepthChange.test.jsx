// #1128：改咨询档位（项目经理写理由提交，其他人只看原因）；知识取舍卡给业务负责人决定、项目经理意见附在卡上。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { DEPTHS, nodesOf } from "../cockpit/navTree.js";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: DepthChange } = await import("./DepthChange.jsx");
const { KbTradeoffs } = await import("./ApproveCards.jsx");   // issue 2071：迁到我的任务抽屉

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = null; for (const k in stub) delete stub[k]; });
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));
const OPTS = DEPTHS.map(([key, name, note]) => ({ key, name, note }));

test("档位对照条：深度档用“证据充分 · 整改可落地”，不出现检查类说法；深度档工序树多验证与月度例会", () => {
  const text = DEPTHS.map((d) => d.join(" ")).join(" ");
  expect(text).toContain("证据充分 · 整改可落地");
  expect(text).not.toMatch(/经得起检查|迎检|测评结论|认证结论/);
  const segs = (d) => nodesOf(d).flatMap(([, , kids]) => kids.map(([s]) => s));
  expect(segs("deep")).toEqual(expect.arrayContaining(["mm"]));   // issue 1595：技术验证是现场调研的场次类型，左栏不单列
  expect(segs("deep")).not.toContain("n2-verify");
  expect(segs("standard")).not.toContain("mm");
});

test("项目经理写理由才能提交改档", async () => {
  const change = vi.fn(async () => ({}));
  stub.projectDepth = async () => ({ depth: "standard", name: "标准档", note: OPTS[0].note, options: OPTS, allowed_actions: ["change"] });
  stub.changeDepth = change;
  const c = await render(<DepthChange code="BANK-A" />);
  await act(async () => c.querySelectorAll('input[type="radio"]')[1].click());
  expect(btn(c, "提交改档").disabled).toBe(true);
  const input = c.querySelector('[aria-label="改档理由"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, "客户追加整改验证");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => btn(c, "提交改档").click());
  expect(change).toHaveBeenCalledWith("BANK-A", "deep", "客户追加整改验证");
});

test("不是项目经理只看原因，没有提交按钮", async () => {
  stub.projectDepth = async () => ({ depth: "deep", name: "深度档", note: OPTS[1].note, options: OPTS, allowed_actions: [],
    blocked_reason: "改档只能由本项目项目经理在 交付管理 › 变更 提交" });
  const c = await render(<DepthChange code="BANK-A" />);
  expect(btn(c, "提交改档")).toBeUndefined();
  expect(c.textContent).toContain("只能由本项目项目经理");
});

test("业务负责人决定知识取舍，项目经理意见附在卡上", async () => {
  const decide = vi.fn(async () => ({}));
  stub.kbTradeoffDecide = decide;
  stub.kbTradeoffs = async () => [{ code: "BANK-A", service: "SOC", manager: "pm1", blocked: 2, expected_by: null, late: false,
    notes: [{ by: "pm1", text: "第 3 章可延后" }], options: [{ key: "wait", label: "等补齐" }, { key: "go", label: "不等，按勉强写" }],
    allowed_actions: ["decide"] }, { code: "GRID-B", service: "SOC", manager: "pm2", blocked: 1, expected_by: null, late: false,
    notes: [], options: [], allowed_actions: [] }];
  const c = await render(<KbTradeoffs only="BANK-A" />);
  expect(c.textContent).toContain("项目经理 pm1 补充：第 3 章可延后");
  expect(c.textContent).toContain("等补齐还是不等");   // issue 1889：总成 6.8 第 4 条按钮文案
  expect(c.textContent).not.toContain("先开工");
  expect(c.textContent).not.toContain("GRID-B");   // 抽屉里只列这张卡的项目
  await act(async () => btn(c, "不等，按勉强写").click());
  expect(decide).toHaveBeenCalledWith("BANK-A", "go");
});
