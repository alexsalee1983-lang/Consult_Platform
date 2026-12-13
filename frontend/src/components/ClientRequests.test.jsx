// #1237 G2：客户要求与安全事件台账（交付管理 › 异常处理）。接口打桩，只用虚拟客户 BANK-A。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: ClientRequests, stateChip } = await import("./ClientRequests.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const KINDS = { local_only: "资料改为仅现场使用", to_strict: "项目改为严格档", access_log: "查看访问记录摘要",
  opt_out: "不参与经验积累", incident: "安全事件通知客户" };
const ROW = (o) => ({ id: 1, kind: "incident", kind_name: KINDS.incident, ref: "SEC-0001", received_at: "2026-12-10T02:00:00Z",
  due_at: "2026-12-11T02:00:00Z", status: "open", overdue: false, hours_left: 5.5, done_at: null, done_by: "", done_ref: "", ...o });
const data = (o) => ({ tier: "standard", manager: true, kinds: KINDS, requests: [ROW()], documents_on_server: 0, ...o });

test("项目经理：能改严格档、登记、导出访问记录摘要；安全事件显示剩余小时", async () => {
  stub.clientRequests = async () => data();
  const n = await render(<ClientRequests code="BANK-A" />);
  const txt = n.textContent;
  expect(txt).toContain("5 个工作日内落实");
  expect(txt).toContain("24 小时内通知客户");
  expect(txt).toContain("改为严格档");
  expect(txt).toContain("导出访问记录摘要");
  expect(txt).toContain("剩 5 小时");
  expect(txt).toContain("已通知客户");
  expect([...n.querySelectorAll("option")].map((o) => o.textContent)).toEqual(Object.values(KINDS));
});

test("成员只看：没有登记、改档、导出、落实控件；超期标红", async () => {
  stub.clientRequests = async () => data({ manager: false, requests: [ROW({ kind: "opt_out", kind_name: KINDS.opt_out, overdue: true })] });
  const n = await render(<ClientRequests code="BANK-A" />);
  expect(n.querySelectorAll("button").length).toBe(0);
  expect(n.querySelector(".u-chip.c-r").textContent).toBe("已超期");
});

test("严格档且服务器上还有原件：提示逐份标仅现场使用，不再出改档按钮", async () => {
  stub.clientRequests = async () => data({ tier: "strict", documents_on_server: 2, requests: [] });
  const n = await render(<ClientRequests code="BANK-A" />);
  expect(n.textContent).toContain("还有 2 份资料原件");
  expect(n.textContent).not.toContain("即时生效，不能改回");
  expect(n.textContent).toContain("还没有客户要求或安全事件");
});

test("取数失败显示“没取到 · 重试”，不当成空台账", async () => {
  stub.clientRequests = async () => { throw new Error("x"); };
  const n = await render(<ClientRequests code="BANK-A" />);
  expect(n.textContent).toContain("这部分没取到");
  expect(n.textContent).not.toContain("还没有客户要求");
});

test("状态色一色一义：已落实绿、超期红、待落实琥珀", () => {
  expect(stateChip({ status: "done" })[0]).toBe("c-g");
  expect(stateChip({ status: "open", overdue: true })[0]).toBe("c-r");
  expect(stateChip({ status: "open", overdue: false, kind: "opt_out" })).toEqual(["c-a", "待落实"]);
});

test("工作项 1237 第 7 条：误交资料按 24 小时显示剩余小时，落实按钮写“已告知客户”", async () => {
  stub.clientRequests = async () => data({ kinds: { ...KINDS, misfiled: "误交资料删除并告知客户" },
    requests: [ROW({ kind: "misfiled", kind_name: "误交资料删除并告知客户", ref: "D-03", hours_left: 20.2 })] });
  const html = (await render(<ClientRequests code="BANK-A" />)).textContent;
  expect(html).toContain("误交资料删除并告知客户");
  expect(html).toContain("剩 20 小时");
  expect(html).toContain("已告知客户");
  expect(stateChip({ status: "open", overdue: false, kind: "misfiled", hours_left: 3.9 })).toEqual(["c-a", "剩 3 小时"]);
});
