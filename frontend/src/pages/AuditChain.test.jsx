// 六期 D37：业务负责人只读看哈希链状态与失败条目摘要。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (async () => ({})) }),
}));
const { default: AuditChain } = await import("./AuditChain.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const AT = "2027-01-10T02:00:00Z";

test("校验失败：显示失败条目摘要，没有修改按钮", async () => {
  stub.auditChainStatus = async () => ({ auto: { at: AT, ok: false, actor: "system", checked: 10 },
    alert: { at: AT, ok: false, actor: "system", checked: 10, head_id: 9, error_id: 4242 } });
  const c = await render(<AuditChain />);
  expect(c.querySelector('[role="alert"]').textContent).toContain("第 4242 条记录起对不上");
  expect(c.textContent).toContain("发现问题");
  expect(c.querySelectorAll("button").length).toBe(0);
});

test("链完整：不出红条", async () => {
  stub.auditChainStatus = async () => ({ auto: { at: AT, ok: true, actor: "system", checked: 12 }, alert: null });
  const c = await render(<AuditChain />);
  expect(c.querySelector('[role="alert"]')).toBeNull();
  expect(c.textContent).toContain("链上 12 条");
});
