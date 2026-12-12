// issue 1335（54-v4 m1-offline）：离线确认表逐项卡片——清单编号、“将刷新：…”、导入后 1 / 2 / 3 选当前卡、J / K 上下。
// 接口打桩，只用虚拟客户 BANK-A
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
const items = [
  { id: 11, code: "C-11", ref: "C4", category: "C", category_name: "接口人", label: "高层汇报对象", suggested: "分管副行长", impact: "通讯录、催收计划" },
  { id: 12, code: "C-12", ref: "D1", category: "D", category_name: "调研", label: "受访角色与人员", suggested: "14 人", impact: "主计划、催收计划" },
];
const back = {
  missing: [], added: 0,
  items: [
    { item_id: 11, ref: "C4", label: "高层汇报对象", category_name: "接口人", suggested: "分管副行长", has_suggestion: true,
      answer: "按备注修改", note: "分管副行长 + 首席风险官列席", proposal: "follow", impact: "通讯录、催收计划" },
    { item_id: 12, ref: "D1", label: "受访角色与人员", category_name: "调研", suggested: "14 人", has_suggestion: true,
      answer: "", note: "", proposal: "pending", impact: "主计划、催收计划" },
  ],
};
vi.mock("./ClientFileBench.jsx", () => ({ default: ({ children }) => <div>{children}</div> }));
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    meetingOffline: async () => ({ meeting_id: 7, strict: false, items }),
    meetingOfflineImport: async () => back,
    meetingOfflineApply: async (code, mid, rows) => { calls.push(rows); return { applied: 1, kept: 1 }; },
  },
}));
const { default: OfflineConfirm } = await import("./OfflineConfirm.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { act(() => root.unmount()); el.remove(); calls.length = 0; });
const render = async () => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<OfflineConfirm code="BANK-A" mid={7} />); });
};
const key = async (target, k) => {
  await act(async () => { target.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true })); });
};
const importFile = async () => {
  const input = el.querySelector('input[type="file"]');
  Object.defineProperty(input, "files", { value: [new File(["x"], "back.xlsx")], configurable: true });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
};

test("issue 1335 导入前逐项卡片：清单编号与将刷新提示", async () => {
  await render();
  const list = el.querySelector('[aria-label="待回填项"]');
  expect(list.querySelectorAll(".fbc")).toHaveLength(2);
  expect(list.textContent).toContain("C4");
  expect(list.textContent).toContain("将刷新：通讯录、催收计划");
});

test("issue 1335 导入后快捷键：J / K 换当前卡，1 / 2 / 3 选处理，应用按所选提交", async () => {
  await render();
  await importFile();
  const box = el.querySelector('[aria-label="逐项核对"]');
  const cards = () => [...box.querySelectorAll(".fbc")];
  expect(cards()[0].className).toContain("cur");
  expect(cards()[0].querySelector('[aria-pressed="true"]').textContent).toContain("按回填");
  await key(box, "1");                                  // 当前卡 C4 → 按建议确认
  expect(cards()[0].querySelector('[aria-pressed="true"]').textContent).toContain("按建议确认");
  await key(box, "j");
  expect(cards()[1].className).toContain("cur");
  await key(box, "3");
  expect(cards()[1].querySelector('[aria-pressed="true"]').textContent).toContain("仍待定");
  await key(box, "k");
  expect(cards()[0].className).toContain("cur");
  const apply = [...el.querySelectorAll("button")].find((b) => b.textContent === "应用回流");
  await act(async () => { apply.click(); });
  expect(calls[0].map((r) => [r.item_id, r.choice])).toEqual([[11, "confirm"], [12, "pending"]]);
});
