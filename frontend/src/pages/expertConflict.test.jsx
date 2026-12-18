// 六期 issue 1586（总成 6.0 第 5 条）：专家工作台冲突处理卡改左右并排——左已有条目，右本条
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test } from "vitest";
import { ConflictCard } from "./ExpertBench.jsx";

let root;
let el;
afterEach(() => { act(() => root.unmount()); el.remove(); });
const render = (node) => {
  el = document.createElement("div");
  document.body.appendChild(el);
  root = createRoot(el);
  act(() => root.render(node));
  return el;
};

const CARD = { doc_id: "KB-PRA-0101", version: 2, title: "数据安全考核指标写法", summary: "按季度考核数据共享审批完成率", body: "正文" };
const CONFLICT = { reason: "与 KB-PRA-0042 重复", items: [{ doc_id: "KB-PRA-0042", version: 3, title: "考核指标示例", summary: "按年度考核审批完成率" }] };

test("冲突卡左右并排：左已有条目、右本条，各带编号版本与摘要", () => {
  const c = render(<ConflictCard conflict={CONFLICT} card={CARD} />);
  const left = c.querySelector('[aria-label="已有条目"]');
  const right = c.querySelector('[aria-label="本条"]');
  expect(left.textContent).toContain("KB-PRA-0042 v3");
  expect(left.textContent).toContain("按年度考核审批完成率");
  expect(right.textContent).toContain("KB-PRA-0101 v2");
  expect(right.textContent).toContain("按季度考核数据共享审批完成率");
  expect(c.textContent).toContain("Agent 的理由：与 KB-PRA-0042 重复");
});

test("本条没摘要时取正文前 200 字；没找到已有条目时只给提示", () => {
  const c = render(<ConflictCard conflict={{ reason: "", items: [] }} card={{ ...CARD, summary: "", body: "甲".repeat(300) }} />);
  expect(c.querySelector('[aria-label="本条"]').textContent).toContain("甲".repeat(200));
  expect(c.querySelector('[aria-label="本条"]').textContent).not.toContain("甲".repeat(201));
  expect(c.textContent).toContain("没找到对应的已有条目");
});
