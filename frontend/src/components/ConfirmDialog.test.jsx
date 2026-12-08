// 六期 A159：确认弹窗——取消返回 false、必填理由 ≥2 字、输入代号才可确认、风险说明显示。
import { act } from "react";
import { afterEach, expect, test } from "vitest";
import { askConfirm } from "./kit.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const dlg = () => document.querySelector("dialog.confirm-dlg");
const btn = (t) => [...dlg().querySelectorAll("button")].find((b) => b.textContent === t);
const type = (el, v) => {
  const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value").set;
  set.call(el, v);
  el.dispatchEvent(new Event("input", { bubbles: true }));
};
async function open(opts) {
  let p;
  await act(async () => { p = askConfirm(opts); });
  return [p];
}
afterEach(async () => { await act(async () => {}); });

test("一句话也能用，取消返回 false 并关闭", async () => {
  const [p] = await open("撤下 C-01？");
  expect(dlg().textContent).toContain("撤下 C-01？");
  await act(async () => btn("取消").click());
  expect(await p).toBe(false);
  await act(async () => {});
  expect(dlg()).toBeNull();
});

test("风险说明显示，确认返回 true", async () => {
  const [p] = await open({ title: "退回资料？", risk: "原件会被删除，不能恢复。" });
  expect(dlg().querySelector("[role=note]").textContent).toBe("原件会被删除，不能恢复。");
  await act(async () => btn("确认").click());
  expect(await p).toBe(true);
});

test("必填理由：不足 2 字不能确认，确认返回理由文字", async () => {
  const [p] = await open({ title: "下线这个版本？", reason: "下线原因" });
  const ta = dlg().querySelector("textarea");
  expect(btn("确认").disabled).toBe(true);
  await act(async () => type(ta, " 过 "));
  expect(btn("确认").disabled).toBe(true);
  await act(async () => type(ta, " 已被新版替代 "));
  expect(btn("确认").disabled).toBe(false);
  await act(async () => btn("确认").click());
  expect(await p).toBe("已被新版替代");
});

test("输入代号才可确认", async () => {
  const [p] = await open({ title: "删除项目？", code: "BANK-A-2026" });
  const inp = dlg().querySelector("input");
  await act(async () => type(inp, "BANK-A"));
  expect(btn("确认").disabled).toBe(true);
  await act(async () => type(inp, "BANK-A-2026"));
  await act(async () => btn("确认").click());
  expect(await p).toBe(true);
});
