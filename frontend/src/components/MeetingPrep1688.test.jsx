// issue 1688（v10 第 3339、3340 行）：中期会分工落库、月度例会议题确认排序后保存（接口打桩，只用虚拟客户 BANK-A）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
let prep;
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    meetingPrep: async (code, kind) => { calls.push(["get", kind]); return prep; },
    saveMeetingRoles: async (code, kind, roles) => { calls.push(["roles", kind, roles]); return { ...prep, roles, at: "t1" }; },
    saveMeetingAgenda: async (code, kind, items) => {
      calls.push(["agenda", kind, items]);
      return { ...prep, agenda: items, agenda_saved: true, by: "pm", at: "t2" };
    },
  },
}));
const { MeetingPrep, moveItem } = await import("./MeetingStages.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; calls.length = 0; });
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(props) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MeetingPrep code="BANK-A" m={null} onStart={() => {}} {...props} />); });
  await tick();
  return el;
}
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.includes(t));
const MEMBERS = [{ username: "pm1", name: "林舟", role: "manager" }, { username: "c2", name: "孟雪", role: "member" }];
const base = (over = {}) => ({ roles: { lead: "", scribe: "", timer: "" }, members: MEMBERS, agenda: [], agenda_saved: false, by: "", at: "", ...over });

test("中期会分工：主讲 / 记录台 / 计时与异议登记，只能选本项目成员，确定后落库", async () => {
  prep = base({ roles: { lead: "pm1", scribe: "", timer: "" } });
  const c = await render({ title: "中期汇报会" });
  expect(calls).toEqual([["get", "midterm"]]);
  const sels = [...c.querySelectorAll('[aria-label="分工"] select')];
  expect(sels.map((x) => x.getAttribute("aria-label"))).toEqual(["分工：主讲", "分工：记录台", "分工：计时与异议登记"]);
  expect(sels[0].value).toBe("pm1");
  expect([...sels[1].options].map((o) => o.textContent)).toEqual(["（未定）", "林舟", "孟雪"]);
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set.call(sels[1], "c2");
    sels[1].dispatchEvent(new Event("change", { bubbles: true }));
  });
  await act(async () => btn(c, "确定分工").click());
  await tick();
  expect(calls.at(-1)).toEqual(["roles", "midterm", { lead: "pm1", scribe: "c2", timer: "" }]);
  expect(c.textContent).toContain("分工已定，写入会前清单");
});

test("月度例会议题：草稿从台账与风险拼，取消一条、调换顺序后确认保存", async () => {
  prep = base({ agenda: [{ text: "本月进展", source: "计划" }, { text: "回收逾期：R-73", source: "回收台账" },
    { text: "变更 BG-02（待项目经理确认）", source: "变更登记册" }] });
  const c = await render({ title: "月度例会", light: true });
  const box = c.querySelector('[aria-label="议题确认"]');
  expect(box.textContent).toContain("草稿：按台账与风险拼出");
  expect(box.textContent).toContain("变更登记册");
  expect(c.querySelector('[aria-label="参会与分工"]')).not.toBeNull();   // issue 2035：60-v10 p59-monthly 月度例会也有参会与分工
  expect(c.textContent).not.toContain("导出会议 PPT");
  await act(async () => box.querySelector('input[aria-label="上会：回收逾期：R-73"]').click());
  await act(async () => box.querySelector('button[aria-label="上移：变更 BG-02（待项目经理确认）"]').click());
  await act(async () => btn(box, "确认议题").click());
  await tick();
  expect(calls.at(-1)).toEqual(["agenda", "monthly", [{ text: "本月进展", source: "计划" },
    { text: "变更 BG-02（待项目经理确认）", source: "变更登记册" }]]);
  expect(c.querySelector('[aria-label="议题确认"]').textContent).toContain("已确认 · pm");
});

test("moveItem 越界不动", () => {
  expect(moveItem([1, 2, 3], 0, -1)).toEqual([1, 2, 3]);
  expect(moveItem([1, 2, 3], 2, -1)).toEqual([1, 3, 2]);
});
