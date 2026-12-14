// 六期 A197（#1441）：项目与对象动态时间线、Agent 产出统一标识。接口打桩，只用虚拟项目。
import { afterEach, expect, test, vi } from "vitest";
import { act } from "react";
import { mount, unmount } from "./testUtils.jsx";
import MARKS from "./outputMarks.json";

const stub = {};
vi.mock("./api.js", async (orig) => (await import("./testUtils.jsx")).apiStub(orig, () => stub));
const { default: Timeline } = await import("./components/Timeline.jsx");
const { default: OutputMarks, markList } = await import("./components/OutputMarks.jsx");

afterEach(() => { unmount(); for (const k of Object.keys(stub)) delete stub[k]; });

const RULE = { code: "stage_exit", name: "阶段自动推进", version: "v1", ref: "自动推进约定（四期 A27）", why: "本阶段交付件已全部签署" };
const page1 = {
  items: [
    { id: 9, at: "2026-12-14T02:00:00Z", name: "阶段自动推进", actor: "平台", object: "", auto: true,
      detail: { from_phase: "调研", to_phase: "分析" }, rule: RULE, marks: { source: "platform" } },
    { id: 8, at: "2026-12-14T01:00:00Z", name: "撰写交付件", actor: "顾问甲", object: "D3", auto: false,
      detail: { deliverable: "D3" }, rule: null, marks: { source: "agent" } },
  ],
  next_before: 8,
};

async function open(el) {
  const d = el.querySelector("details");
  await act(async () => { d.open = true; d.dispatchEvent(new Event("toggle")); });
  await act(async () => {});
}

test("折叠时不取数；展开后列出动态，自动推进写明规则、版本与原因，来源标识用统一字典", async () => {
  const calls = [];
  stub.timeline = (code, opt) => { calls.push([code, opt]); return Promise.resolve(opt.before ? { items: [], next_before: null } : page1); };
  const el = await mount(<Timeline code="BANK-A" />);
  expect(calls).toEqual([]);
  await open(el);
  expect(calls[0]).toEqual(["BANK-A", { deliverable: "", before: null }]);
  const rule = el.querySelector('[data-rule="stage_exit"]');
  expect(rule.textContent).toContain("阶段自动推进（v1");
  expect(rule.textContent).toContain("原因：本阶段交付件已全部签署");
  expect(el.textContent).toContain("从调研 到分析");
  expect(el.querySelector('[data-mark="source:platform"]').textContent).toBe(MARKS.source.platform.label);
  expect(el.querySelector('[data-mark="source:agent"]').textContent).toBe("Agent 产出");
  expect(el.querySelectorAll('[data-step="8"] [data-rule]').length).toBe(0);   // 人做的不写规则
  const more = [...el.querySelectorAll("button")].find((b) => b.textContent === "更早的动态");
  await act(async () => { more.click(); });
  expect(calls[1][1].before).toBe(8);
});

test("对象页只取本交付件；没有动态时说明", async () => {
  stub.timeline = (code, opt) => Promise.resolve({ items: [], next_before: null, opt });
  const el = await mount(<Timeline code="BANK-A" deliverable="D4" title="本交付件动态" />);
  await open(el);
  expect(el.textContent).toContain("还没有动态");
});

test("产出标识：按来源、依据、待人确认的顺序出；不认识的代码不显示", async () => {
  expect(markList({ confirm: "pending", source: "agent", basis: "missing", x: "y" }).map((m) => m.label))
    .toEqual(["Agent 产出", "缺依据", "待人确认"]);
  expect(markList({ source: "nope" })).toEqual([]);
  const el = await mount(<OutputMarks marks={{ source: "agent", confirm: "pending" }} />);
  expect(el.querySelector('[data-mark="confirm:pending"]').className).toContain(MARKS.confirm.pending.tone);
});

test("字典每项都有中文名、配色令牌类与说明", () => {
  for (const group of Object.values(MARKS)) {
    for (const m of Object.values(group)) {
      expect(m.label).toMatch(/[一-龥]/);
      expect(m.tone).toMatch(/^c-[acgnrv]$/);
      expect(m.hint.length).toBeGreaterThan(0);
    }
  }
});
