// 六期 B72、B73、B61：知识健康页上处理新增槽位提议、槽位删减认可、规则校准、黄金样例认可四类卡。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["knowledge_expert"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "kexp", roles } }) }));
const { default: KbRuleCards } = await import("./KbRuleCards.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["knowledge_expert"]; });
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent === text);

const DISC = {
  proposals: [{ ref_id: 11, product: "SOC", stages: ["设计"], hits: 4, title: "新增槽位提议：SOC（设计）同类检索零命中 4 次" }],
  changes: [{ ref_id: 22, key: "SOC:D6.ch2:S1", kind: "remove", label: "删减", product: "SOC",
    old: { need: 2, required: true }, new: null }],
};
const CAL = { cards: [{ ref_id: 33, chapter: "SOC.D6.ch2", direction: "lenient", n: 4, diverged: 3,
  title: "规则校准：SOC.D6.ch2 规则偏松（3/4）" }], metrics: { rate: 70, consistent: 7, judged: 10 } };

test("知识专家：三类卡都能处理，处理后重新拉取", async () => {
  stub.kbDiscovery = vi.fn(async () => DISC);
  stub.kbCalibration = vi.fn(async () => CAL);
  stub.kbDecideProposal = vi.fn(async () => ({}));
  stub.kbApproveSlotChange = vi.fn(async () => ({}));
  stub.kbDecideCalibration = vi.fn(async () => ({}));
  stub.kbGolden = vi.fn(async () => ({ cards: [] }));
  const c = await render(<KbRuleCards />);
  expect(c.textContent).toContain("零命中 4 次");
  expect(c.textContent).toContain("need 2 · 必需 → 已删除");
  expect(c.textContent).toContain("签字校准一致率 70%");
  await act(async () => c.querySelectorAll("li")[0].querySelector("button").click());
  expect(stub.kbDecideProposal).toHaveBeenCalledWith(11, "accept");
  expect(btn(c, "认可").disabled).toBe(true);                      // 认可须写理由
  const input = c.querySelector("input");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, "配置合并，已由 S2 覆盖");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => btn(c, "认可").click());
  expect(stub.kbApproveSlotChange).toHaveBeenCalledWith(22, "配置合并，已由 S2 覆盖");
  const last = [...c.querySelectorAll("li")].at(-1);
  await act(async () => [...last.querySelectorAll("button")].find((b) => b.textContent === "不采纳").click());
  expect(stub.kbDecideCalibration).toHaveBeenCalledWith(33, "dismiss");
  expect(stub.kbDiscovery.mock.calls.length).toBeGreaterThan(1);
});

test("知识管理员只看不处理；没有卡时不显示", async () => {
  roles = ["knowledge_admin"];
  stub.kbDiscovery = vi.fn(async () => DISC);
  stub.kbCalibration = vi.fn(async () => CAL);
  stub.kbGolden = vi.fn(async () => GOLD);
  const c = await render(<KbRuleCards />);
  expect(c.textContent).toContain("规则校准");
  expect(c.textContent).toContain("黄金样例认可");
  expect(c.querySelectorAll("button").length).toBe(0);
  act(() => root.unmount()); el.remove();
  stub.kbDiscovery = vi.fn(async () => ({ proposals: [], changes: [] }));
  stub.kbCalibration = vi.fn(async () => ({ cards: [], metrics: {} }));
  stub.kbGolden = vi.fn(async () => ({ cards: [] }));
  const d = await render(<KbRuleCards />);
  expect(d.textContent).toBe("");
});

const GOLD = { cards: [{ ref_id: 44, slot: "SOC.D4.ch3", score: 0.9, why: "本章已有样例 1 份，不足 3 份",
  title: "黄金样例认可：SOC.D4.ch3" }], keep_max: 3 };

test("B61：只有黄金样例认可卡时也显示，专家可认可或不认可", async () => {
  stub.kbDiscovery = vi.fn(async () => ({ proposals: [], changes: [] }));
  stub.kbCalibration = vi.fn(async () => ({ cards: [], metrics: {} }));
  stub.kbGolden = vi.fn(async () => GOLD);
  stub.kbDecideGolden = vi.fn(async () => ({}));
  const c = await render(<KbRuleCards />);
  expect(c.textContent).toContain("SOC.D4.ch3");
  expect(c.textContent).toContain("不足 3 份");
  await act(async () => btn(c, "认可").click());
  expect(stub.kbDecideGolden).toHaveBeenCalledWith(44, "accept");
  await act(async () => btn(c, "不认可").click());
  expect(stub.kbDecideGolden).toHaveBeenCalledWith(44, "dismiss");
});

test("问题 905：健康首屏只显示计数小块，不铺开长列表", async () => {
  stub.kbDiscovery = vi.fn(async () => DISC);
  stub.kbCalibration = vi.fn(async () => CAL);
  stub.kbGolden = vi.fn(async () => ({ cards: [] }));
  const c = await render(<KbRuleCards summary />);
  expect(c.textContent).toContain("3 张待认可");
  expect(c.querySelector('a[href="/my-tasks"]')).not.toBeNull();
  expect(btn(c, "采纳")).toBeUndefined();
});
