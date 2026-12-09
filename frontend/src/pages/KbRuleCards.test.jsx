// 六期 B72、B73、B61：知识健康页上四类卡的计数小块；六期 A156 起只留计数，处理在单卡页（KbCard.test.jsx）。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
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
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["knowledge_expert"]; });

const DISC = {
  proposals: [{ ref_id: 11, product: "SOC", stages: ["设计"], hits: 4, title: "新增槽位提议：SOC（设计）同类检索零命中 4 次" }],
  changes: [{ ref_id: 22, key: "SOC:D6.ch2:S1", kind: "remove", label: "删减", product: "SOC",
    old: { need: 2, required: true }, new: null }],
};
const CAL = { cards: [{ ref_id: 33, chapter: "SOC.D6.ch2", direction: "lenient", n: 4, diverged: 3,
  title: "规则校准：SOC.D6.ch2 规则偏松（3/4）" }], metrics: { rate: 70, consistent: 7, judged: 10 } };

test("A156：健康总览只留计数小块和去我的任务，不出处理按钮", async () => {
  stub.kbDiscovery = vi.fn(async () => DISC);
  stub.kbCalibration = vi.fn(async () => CAL);
  stub.kbGolden = vi.fn(async () => ({ cards: [{ ref_id: 44 }] }));
  const c = await render(<KbRuleCards />);
  expect(c.textContent).toContain("4 张待认可");
  expect(c.querySelector('a[href="/my-tasks"]')).not.toBeNull();
  expect(c.querySelectorAll("button").length).toBe(0);
});

test("没有卡时不显示", async () => {
  stub.kbDiscovery = vi.fn(async () => ({ proposals: [], changes: [] }));
  stub.kbCalibration = vi.fn(async () => ({ cards: [], metrics: {} }));
  stub.kbGolden = vi.fn(async () => ({ cards: [] }));
  const c = await render(<KbRuleCards />);
  expect(c.textContent).toBe("");
});
