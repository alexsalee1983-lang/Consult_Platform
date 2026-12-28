// issue 2329（总成 2.12 第 2 条、2.11 自检断言第 5 条）：关口“已放行 / 已通过”只由条件实算驱动，前端不写死。
// 三种场景：回收完成关口有未闭合追问或冲突检查点不显示“已放行”；放行后条件被推翻显示“需更新”并保留放行快照；
// 节点状态（左栏 / 页头“需更新”）与关口条件一致。只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};
vi.mock("./api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => (stub[k] || (() => new Promise(() => {})))(...a) }),
}));
const { CollectGate } = await import("./components/CollectSummary.jsx");
const { default: GateChecklist } = await import("./components/GateChecklist.jsx");
const { default: GateCard, currentGate } = await import("./components/GateCard.jsx");
const { nodeState } = await import("./cockpit/nodeState.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function mount(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  await flush();
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = null; for (const k in stub) delete stub[k]; });

const cond = (key, label, ok, missing = []) => ({ key, label, ok, missing, go: "n3-collect?sub=asks" });
const COLLECT = (asks, conflicts) => [
  cond("ledger", "资料清单全部到位", true),
  cond("asks", "追问清单无未闭合（可标放弃 / 转后补）", asks, asks ? [] : ["还有 2 条追问未闭合"]),
  cond("conflicts", "无未处置的“有冲突”检查点", conflicts, conflicts ? [] : ["还有 1 个检查点有冲突"]),
];

test("场景一：回收完成关口有未闭合追问或冲突检查点，不显示“已放行 / 已满足”，即使顶层 ok 被误给 true", async () => {
  for (const [asks, conflicts] of [[false, true], [true, false], [false, false]]) {
    const gate = { name: "回收完成", ok: true, conditions: COLLECT(asks, conflicts), released: null, allowed_actions: [] };
    const c = await mount(<CollectGate gate={gate} base="/project/BANK-A" code="BANK-A" />);
    expect(c.textContent).not.toContain("已放行");
    expect(c.textContent).not.toContain("已满足");
    expect(c.textContent).toMatch(/未满足 \d 条/);
    expect(c.querySelector("button").disabled).toBe(true);
    act(() => root.unmount()); el.remove(); root = null;
  }
  const done = { name: "回收完成", ok: true, conditions: COLLECT(true, true), released: null, allowed_actions: ["release"] };
  const c = await mount(<CollectGate gate={done} base="/project/BANK-A" code="BANK-A" />);
  expect(c.textContent).toContain("已满足");
});

test("场景二：放行后条件被推翻显示“需更新”，放行快照保留（回收关口、会后关口清单、驾驶舱关口卡）", async () => {
  const rel = { by: "测试项目经理", at: "2026-12-20T02:00:00Z", hash: "abc123" };
  let c = await mount(<CollectGate gate={{ name: "回收完成", ok: true, conditions: COLLECT(false, true), released: rel, allowed_actions: [] }} base="/project/BANK-A" code="BANK-A" />);
  expect(c.textContent).toContain("已放行 · 条件被推翻，需更新");
  expect(c.querySelector("[aria-label=放行记录]").textContent).toContain("abc123");
  act(() => root.unmount()); el.remove(); root = null;

  const checks = [
    { key: "scope_signed", label: "范围与计划确认单签回", met: false, detail: "范围变更纳入后待补签", to: "n1-mat", to_label: "去补签" },
    { key: "auth_signed", label: "授权书签回", met: true, detail: "" },
  ];
  c = await mount(<GateChecklist code="BANK-A" checks={checks} released={{ by: "测试项目经理", at: "2026-12-20T02:00:00Z" }} />);
  expect(c.textContent).toContain("已放行 · 条件被推翻，需更新");
  expect(c.textContent).toContain("测试项目经理 于");
  expect(c.textContent).not.toMatch(/已放行(?! · 条件被推翻)/);
  act(() => root.unmount()); el.remove(); root = null;

  // 驾驶舱关口卡：关口 ① 已放行但被推翻，后面关口 ② 未放行——卡上先显示 ① 需更新，不跳到 ②、不报“已全部放行”
  const g0 = { checks: [{ key: "gaps", label: "缺口都有去向", met: true }], released: { by: "测试项目经理", at: "2026-12-01T02:00:00Z" } };
  const gv = { allowed_actions: ["edit_map"], gates: [
    { id: "2", name: "关口 ②", title: "中期", meeting: "n4-meet", checks: [{ key: "x", label: "中期材料", met: false }], released: null },
    { id: "1", name: "关口 ①", title: "启动", meeting: "n1-meet", checks, released: { by: "测试项目经理", at: "2026-12-10T02:00:00Z" } },
  ] };
  const g = currentGate(g0, gv);
  expect(g.id).toBe("1");
  expect(g.stale).toBe(true);
  stub.gate0 = () => Promise.resolve(g0);
  stub.gates = () => Promise.resolve(gv);
  c = await mount(<GateCard code="BANK-A" />);
  expect(c.textContent).toContain("关口 ① · 启动");
  expect(c.textContent).toContain("已放行 · 条件被推翻，需更新");
  expect(c.querySelector("[aria-label=被推翻条件]").textContent).toContain("范围与计划确认单签回");
  expect(c.textContent).not.toContain("已全部放行");
  expect(c.textContent).not.toContain("放行（去节点页）");
});

test("场景三：节点状态与关口条件一致——条件都满足才“已全部放行 / 已定稿”，被推翻的条件指向的子项在节点状态里标需更新", () => {
  const ok = [{ key: "a", label: "甲", met: true }];
  const rel = { by: "测试项目经理", at: "2026-12-01T02:00:00Z" };
  const g0 = { checks: ok, released: rel };
  // 全部放行且条件都满足 → 关口卡无当前关口；子项全定稿 → 节点灯“done”
  expect(currentGate(g0, { gates: [{ id: "1", checks: ok, released: rel, meeting: "n1-meet" }] })).toBe(null);
  expect(nodeState([{ state: "done" }, { state: "done" }])).toBe("done");
  // 关口 0 已放行但条件被推翻 → 关口卡取关口 0 需更新（不再当已过）
  const g = currentGate({ checks: [{ key: "a", label: "甲", met: false, to: "p0-facts" }], released: rel }, { gates: [] });
  expect(g).toMatchObject({ id: "0", stale: true, page: "p0-facts" });
  // 未放行的关口不论条件如何都不能算已放行
  expect(currentGate({ checks: ok, released: null }, { gates: [] })).toMatchObject({ id: "0" });
  expect(currentGate({ checks: ok, released: null }, { gates: [] }).stale).toBeUndefined();
  // 后端口径同源：关口 ① “范围与计划确认单签回”被推翻时去处理指向 n1-mat，与 node_states 的需更新子项同一个
  const be = readFileSync(join(process.cwd(), "..", "backend", "app", "project", "gates.py"), "utf8");
  const ns = readFileSync(join(process.cwd(), "..", "backend", "app", "project", "node_states.py"), "utf8");
  expect(be).toMatch(/"to": scope_ripple\.RESIGN_SEG if resign/);
  expect(ns).toMatch(/stale\.setdefault\(scope_ripple\.RESIGN_SEG/);
});

test("全站断言：关口相关组件里“已放行 / 已通过”只出现在由条件实算（ready / ok）驱动的分支里，不写死", () => {
  const files = ["GateChecklist.jsx", "GateCard.jsx", "CollectSummary.jsx", "MeetingGate.jsx", "GateSign.jsx"];
  for (const f of files) {
    const src = readFileSync(join(process.cwd(), "src", "components", f), "utf8");
    for (const line of src.split("\n")) {
      if (/^\s*\/\//.test(line)) continue;
      if (!/"已放行|"已通过|>已放行|>已通过/.test(line)) continue;
      expect(line, `${f}：${line.trim()}`).toMatch(/(ready|ok|stale) \? "已放行/);
    }
  }
});
