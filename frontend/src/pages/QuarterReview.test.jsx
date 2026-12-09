// 六期 A175：季度评审一页（可写率走势对照签字前修改率、写稿用时、返工次数；只看相关，不做归因）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { QuarterReview } from "./Indicators.jsx";

const Q = {
  label: "2026 年第 3 季度", archived: false, note: "可写率走势对照签字前修改率、写稿用时、返工次数；只看相关，不做归因",
  metrics: [
    { key: "writable", name: "可写率", unit: "%", basis: "快照平均" },
    { key: "sign_edit", name: "签字前修改率", unit: "%", basis: "改动行占比" },
    { key: "draft_hours", name: "写稿用时", unit: " h", basis: "中位数" },
    { key: "rework", name: "返工次数", unit: "", basis: "退回次数" },
  ],
  quarters: [
    { label: "2026 年第 1 季度", start: "2026-01-01", writable: 52, sign_edit: 31, draft_hours: null, rework: 9 },
    { label: "2026 年第 2 季度", start: "2026-04-01", writable: 55, sign_edit: 27, draft_hours: 5.6, rework: 7 },
    { label: "2026 年第 3 季度", start: "2026-07-01", writable: 58, sign_edit: 23, draft_hours: 4.8, rework: 5 },
  ],
};

let root;
let el;
afterEach(() => { act(() => root.unmount()); el.remove(); });

function mount(q, onArchive = () => {}) {
  el = document.createElement("div");
  document.body.appendChild(el);
  root = createRoot(el);
  act(() => root.render(<QuarterReview q={q} onArchive={onArchive} />));
}

test("三个季度四项数字并排，带走势和不做归因的说明", () => {
  mount(Q);
  const t = el.textContent;
  for (const s of ["2026 年第 1 季度", "可写率", "签字前修改率", "写稿用时", "返工次数", "58%", "4.8 h", "—", "不做归因"]) {
    expect(t).toContain(s);
  }
  expect(el.querySelectorAll("polyline").length).toBe(4);
  expect(t).not.toMatch(/近期可写率|商机|⛔|够写|有短板|把握不大|够不够|D[1-8]/);
});

test("未存档点存档，已存档只显示标记", () => {
  const fn = vi.fn();
  mount(Q, fn);
  act(() => [...el.querySelectorAll("button")].find((b) => b.textContent === "存档").click());
  expect(fn).toHaveBeenCalledOnce();
  act(() => root.render(<QuarterReview q={{ ...Q, archived: true }} onArchive={fn} />));
  expect(el.querySelector("button")).toBeNull();
  expect(el.textContent).toContain("已存档");
});
