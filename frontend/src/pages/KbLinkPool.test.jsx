// #911：待挂载池、本体变更卡从我的任务点进健康页（?pool=1）时以抽屉打开，能就地处理。接口打桩，只用虚拟数据。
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
const { default: KbHealth } = await import("./KbHealth.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(url) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[url]}><KbHealth /></MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["knowledge_expert"]; });
const btn = (c, text) => [...c.querySelectorAll("button")].filter((b) => b.textContent === text);
const type = (input, v) => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, v);
  input.dispatchEvent(new Event("input", { bubbles: true }));
};

const POOL = {
  pool: { count: 2, by_product: { SOC: 2 }, oldest: null },
  entries: [{ version_id: 7, doc_id: "KB-SOC-0007", product: "SOC", title: "交接班核对", candidates: ["SOC.OPS.01", "SOC.OPS.02"] }],
  cards: [{ ref_id: 55, product: "SOC", control: "SOC.OPS.01", control_name: "值班管理", kind: "checkpoint", size: 3,
    reason: "3 条条目规则挂不上", mapping: [{ id: "SOC.OPS.01", count: 3 }], examples: ["KB-SOC-0007"], titles: ["交接班核对"],
    title: "本体变更：SOC.OPS.01 下新增检查点（3 条待挂）" }],
};

test("?pool=1 打开抽屉：逐条挂控制项、认可本体变更，处理后重新拉取", async () => {
  stub.kbLinkPool = vi.fn(async () => POOL);
  stub.kbLinkPoolItem = vi.fn(async () => ({}));
  stub.kbDecideOntologyChange = vi.fn(async () => ({}));
  const c = await render("/kb/health?pool=1");
  const d = c.querySelector("dialog");
  expect(d?.getAttribute("aria-label")).toBe("待挂载池与本体变更");
  expect(d.textContent).toContain("KB-SOC-0007");
  expect(d.textContent).toContain("本体变更：SOC.OPS.01");
  expect(d.querySelector('a[href="/my-tasks"]')).toBeTruthy();
  await act(async () => { d.querySelector('[aria-label="KB-SOC-0007 挂 SOC.OPS.02"]').click(); });
  await act(async () => { btn(d, "挂上")[0].click(); });
  expect(stub.kbLinkPoolItem).toHaveBeenCalledWith(7, ["SOC.OPS.01", "SOC.OPS.02"]);
  const accept = btn(d, "认可")[0];
  expect(accept.disabled).toBe(true);
  await act(async () => { type(d.querySelector('[aria-label="检查点目标 SOC.OPS.01"]'), "核对交接班工单闭环"); });
  await act(async () => { btn(d, "认可")[0].click(); });
  expect(stub.kbDecideOntologyChange).toHaveBeenCalledWith(55, "accept", "核对交接班工单闭环");
  await act(async () => { btn(d, "不采纳")[0].click(); });
  expect(stub.kbDecideOntologyChange).toHaveBeenCalledWith(55, "dismiss");
  expect(stub.kbLinkPool).toHaveBeenCalledTimes(4);
});

test("知识管理员：能挂条目，本体变更只看不能认可；不带 pool 参数不打开", async () => {
  roles = ["knowledge_admin"];
  stub.kbLinkPool = vi.fn(async () => POOL);
  let c = await render("/kb/health?pool=1");
  expect(btn(c, "挂上").length).toBe(1);
  expect(btn(c, "认可").length).toBe(0);
  expect(c.textContent).toContain("本体变更由知识专家认可");
  act(() => root.unmount()); el.remove();
  c = await render("/kb/health");
  expect(c.querySelector('dialog[aria-label="待挂载池与本体变更"]')).toBeNull();
});
