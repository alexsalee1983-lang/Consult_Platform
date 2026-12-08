// 五期 A69 D4、D5 客户确认记录：一般档传文件、严格档只填摘要卡编号；选齐才可登记。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (async () => ({})) }),
}));
const { ClientAck } = await import("./ClientAck.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const ROLES = { security_head: "安全负责人", other: "其他客户代表" };
const SOURCES = { email: "客户确认邮件", minutes: "会议纪要", card: "去标识摘要卡（严格档）" };
const base = { applies: true, strict: false, signed: true, confirmed: false, acks: [], roles: ROLES, sources: SOURCES };
const pick = async (c, label, value) => {
  const s = c.querySelector(`[aria-label="${label}"]`);
  await act(async () => {
    const proto = s.tagName === "SELECT" ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(s, value);
    s.dispatchEvent(new Event(s.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
  });
};
const btn = (c) => [...c.querySelectorAll("button")].find((b) => b.textContent === "登记客户确认");

test("一般档：选角色、选文件后登记，列出已登记记录", async () => {
  let st = base;
  stub.clientAcks = async () => st;
  stub.addClientAck = vi.fn(async () => {
    st = { ...base, confirmed: true, acks: [{ id: 1, confirmed_on: "2026-12-01", role_name: "安全负责人", source_name: "客户确认邮件", card: "", scope: "全文" }] };
    return {};
  });
  const c = await render(<ClientAck code="BANK-A" dcode="D4" tick="x" />);
  expect(c.textContent).toContain("签署后登记客户确认");
  expect(btn(c).disabled).toBe(true);
  await pick(c, "确认人角色", "security_head");
  const f = new File(["BANK-A 确认"], "确认.eml");
  const input = c.querySelector('[aria-label="客户确认文件"]');
  await act(async () => {
    Object.defineProperty(input, "files", { value: [f] });
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(btn(c).disabled).toBe(false);
  await act(async () => { btn(c).click(); });
  expect(stub.addClientAck).toHaveBeenCalledWith("BANK-A", "D4", expect.objectContaining({ source: "email", role: "security_head", scope: "全文" }), f);
  expect(c.textContent).toContain("客户已确认本版");
  expect(c.textContent).toContain("安全负责人 · 客户确认邮件");
});

test("严格档：没有文件框，只填摘要卡编号", async () => {
  stub.clientAcks = async () => ({ ...base, strict: true });
  stub.addClientAck = vi.fn(async () => ({}));
  const c = await render(<ClientAck code="BANK-A" dcode="D5" tick="x" />);
  expect(c.querySelector('[aria-label="客户确认文件"]')).toBeNull();
  expect(c.textContent).toContain("只填客户审阅过的去标识摘要卡编号");
  await pick(c, "确认人角色", "other");
  await pick(c, "摘要卡编号", "S-01");
  await act(async () => { btn(c).click(); });
  expect(stub.addClientAck).toHaveBeenCalledWith("BANK-A", "D5", expect.objectContaining({ card: "S-01", role: "other" }), null);
});

test("非 D4、D5 不显示", async () => {
  stub.clientAcks = async () => ({ ...base, applies: false });
  const c = await render(<ClientAck code="BANK-A" dcode="D3" tick="x" />);
  expect(c.textContent).toBe("");
});

test("未签署时只显示一行预告：签署后需客户确认（issue 965 CS22）", async () => {
  stub.clientAcks = async () => ({ ...base, signed: false });
  const c = await render(<ClientAck code="BANK-A" dcode="D4" tick="drafting-1" />);
  const note = c.querySelector('[aria-label="客户确认预告"]');
  expect(note.textContent).toContain("签署后需客户确认");
  expect(c.querySelector('[aria-label="客户确认记录"]')).toBeNull();
});
