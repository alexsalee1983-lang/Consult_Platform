// 六期 #1232 第三批（收口 #1204 A109/C11 项目侧）：现场 › 访谈记录 在线记录本场——取锁/心跳、逐题点选、打码检查、结束本场。接口打桩，只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => (stub[k] || (() => new Promise(() => {})))(...a) }),
}));
const { default: OnsiteRecord } = await import("./OnsiteRecord.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  await tick();
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); for (const k in stub) delete stub[k]; });
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(t));
const click = async (b) => { await act(async () => { b.click(); }); await tick(); };
const setter = (tag) => Object.getOwnPropertyDescriptor((tag === "TEXTAREA" ? HTMLTextAreaElement : HTMLInputElement).prototype, "value").set;
const type = async (n, v) => { await act(async () => { setter(n.tagName).call(n, v); n.dispatchEvent(new Event("input", { bubbles: true })); }); };
const choose = async (n, v) => { await act(async () => { n.value = v; n.dispatchEvent(new Event("change", { bubbles: true })); }); };

const VIEW = {
  role: "风险部负责人", minutes: 60, purpose: "数据出境与分类分级",
  picks: [{ key: "yes", label: "符合" }, { key: "partial", label: "部分" }, { key: "evidence", label: "要证据" }],
  questions: [
    { qid: "Q-01", text: "是否建立数据分类分级制度", control: "DSL-21", prompts: [] },
    { qid: "Q-02", text: "出境前是否做安全评估", control: "PIP-38", prompts: [{ kind: "conflict", text: "自评与 S-07 说法不一" }] },
  ],
  observation_points: [{ qid: "Q-01", text: "现场查看：分类分级台账" }],
};

test("开始记录：先取锁再拉提纲；逐题点选、打码检查、结束本场生成内部纪要", async () => {
  const calls = [];
  stub.onsiteLock = async (code, body) => { calls.push(["lock", code, body]); return { holder: "林舟", mine: true, ttl: 300, merge_hint: "" }; };
  stub.onsiteView = async (code, role) => { calls.push(["view", code, role]); return VIEW; };
  stub.onsiteMask = async (code, text) => { calls.push(["mask", code, text]); return { text: "【此处已打码】", masked: true, categories: ["口令"] }; };
  stub.onsiteFinish = async (code, body) => { calls.push(["finish", code, body]); return { interview: "E-21", counts: { questions: 2, observations: 1, to_collection: 1, to_issues: 1 } }; };
  stub.onsiteUnlock = async () => {};
  let done = 0;
  const c = await render(<OnsiteRecord code="BANK-A" today="2026-12-17" onDone={() => { done += 1; }} />);
  expect(btn(c, "开始记录").disabled).toBe(true);   // 受访角色必填
  await type(c.querySelector('input[aria-label="受访角色"]'), "风险部负责人");
  await click(btn(c, "开始记录"));
  expect(calls.slice(0, 2)).toEqual([["lock", "BANK-A", { role: "风险部负责人", day: "2026-12-17", resume: false }], ["view", "BANK-A", "风险部负责人"]]);
  const q = c.querySelector('[aria-label="本场逐题"]');
  expect(q.textContent).toContain("Q-02");
  expect(q.textContent).toContain("自评与 S-07 说法不一");
  expect(c.textContent).toContain("记录锁在你手上");
  expect(btn(c, "结束本场").disabled).toBe(true);   // 还没点选
  await choose(c.querySelector('select[aria-label="Q-01 点选"]'), "yes");
  await choose(c.querySelector('select[aria-label="Q-02 点选"]'), "evidence");
  await type(c.querySelector('input[aria-label="Q-02 备注"]'), "评估报告待补");
  await type(c.querySelector('textarea[aria-label="现场观察"]'), "台账按三级划分\n\n");
  const extra = c.querySelector('textarea[aria-label="其他要点"]');
  await type(extra, "口令：abc123");
  await click(btn(c, "打码检查"));
  expect(extra.value).toBe("【此处已打码】");
  expect(c.textContent).toContain("已打码：口令");
  await click(btn(c, "结束本场"));
  expect(calls.at(-1)).toEqual(["finish", "BANK-A", {
    role: "风险部负责人", day: "2026-12-17",
    picks: [{ qid: "Q-01", pick: "yes", note: "" }, { qid: "Q-02", pick: "evidence", note: "评估报告待补" }],
    observations: [{ qid: "", text: "台账按三级划分" }], extra: "【此处已打码】",
  }]);
  expect(c.textContent).toContain("已生成内部纪要 E-21");
  expect(c.textContent).toContain("转资料催收 1");
  expect(done).toBe(1);
});

test("别人持锁：给出持锁提示；离线后重新上线可接管并提示合并", async () => {
  const calls = [];
  stub.onsiteLock = async (code, body) => {
    calls.push(body.resume);
    if (!body.resume) throw new Error("许晴 正在记录本场");
    return { holder: "林舟", mine: true, merge_hint: "你离线期间 许晴 接手记录过本场，以你的记录为准，请与对方的记录核对合并" };
  };
  stub.onsiteView = async () => VIEW;
  const c = await render(<OnsiteRecord code="BANK-A" today="2026-12-17" />);
  await type(c.querySelector('input[aria-label="受访角色"]'), "风险部负责人");
  await click(btn(c, "开始记录"));
  expect(c.querySelector('[role="alert"]').textContent).toContain("许晴 正在记录本场");
  await click(btn(c, "离线后重新上线接管"));
  expect(calls).toEqual([false, true]);
  expect(c.textContent).toContain("请与对方的记录核对合并");
});
