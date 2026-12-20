// 总成附录 F.7 代理期前端（issue 1768）：账户区设起止日 + 代理人（只列同项目成员）；我的任务卡标“代 〈某人〉”；签署按钮对代理人不出现。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { proxyError, proxyTag, signBlocked } from "./proxy.js";

const stub = {};
vi.mock("./api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("./auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", displayName: "林舟", roles: ["consultant"] } }),
}));
const { default: ProxyPeriod } = await import("./components/ProxyPeriod.jsx");
const { default: MyTasks } = await import("./pages/MyTasks.jsx");
const { accountItems } = await import("./nav.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={["/my-tasks"]}><Routes><Route path="*" element={node} /></Routes></MemoryRouter>);
  });
  await tick();
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = el = null; for (const k in stub) delete stub[k]; globalThis.localStorage?.clear?.(); });

const CANDS = [{ id: 7, name: "周岚" }, { id: 9, name: "顾远" }];
const change = (node, v) => {
  const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node), "value").set;
  act(() => { set.call(node, v); node.dispatchEvent(new Event(node.tagName === "SELECT" ? "change" : "input", { bubbles: true })); });
};

test("校验：起止日必填、结束不早于开始与今天、代理人须是同项目成员", () => {
  const ok = { start: "2027-01-04", end: "2027-01-08", delegate_id: "7" };
  expect(proxyError(ok, CANDS, "2027-01-01")).toBe("");
  expect(proxyError({ ...ok, start: "" }, CANDS)).toBe("请填起止日");
  expect(proxyError({ ...ok, end: "2027-01-03" }, CANDS)).toBe("结束日不能早于开始日");
  expect(proxyError(ok, CANDS, "2027-01-09")).toBe("结束日不能早于今天");
  expect(proxyError({ ...ok, delegate_id: "" }, CANDS)).toBe("请选代理人");
  expect(proxyError({ ...ok, delegate_id: "99" }, CANDS)).toBe("代理人须是同项目成员");
});

test("卡片标记与签署不可代理", () => {
  expect(proxyTag({ proxy_for: "林舟" })).toBe("代 〈林舟〉");
  expect(proxyTag({})).toBe("");
  expect(signBlocked({ proxy_for: "林舟", signature: true })).toBe(true);
  expect(signBlocked({ proxy_for: "林舟" })).toBe(false);
  expect(signBlocked({ signature: true })).toBe(false);
});

test("账户区个人设置说明含代理期", () => {
  expect(accountItems({ roles: ["consultant"] })[0].desc).toContain("代理期");
});

test("代理期设置：下拉只列后端给的同项目成员，填齐才可保存，保存发起止日与代理人", async () => {
  const saveProxy = vi.fn(() => Promise.resolve({}));
  stub.myProxy = () => Promise.resolve({ proxy: null, candidates: CANDS });
  stub.saveProxy = saveProxy;
  const c = await render(<ProxyPeriod />);
  const box = c.querySelector('[aria-label="代理期"]');
  expect(box.textContent).toContain("未设代理期");
  expect([...box.querySelectorAll("#px-who option")].map((o) => o.textContent)).toEqual(["选同项目成员", "周岚", "顾远"]);
  const btn = [...box.querySelectorAll("button")].find((b) => b.textContent === "保存");
  expect(btn.disabled).toBe(true);
  change(box.querySelector("#px-start"), "2099-01-04");
  change(box.querySelector("#px-end"), "2099-01-08");
  change(box.querySelector("#px-who"), "9");
  expect(btn.disabled).toBe(false);
  await act(async () => { btn.click(); });
  expect(saveProxy).toHaveBeenCalledWith({ start: "2099-01-04", end: "2099-01-08", delegate_id: 9 });
});

test("已设代理期：显示当前代理人，可取消；没有同项目成员时不出表单", async () => {
  const clearProxy = vi.fn(() => Promise.resolve({}));
  stub.myProxy = () => Promise.resolve({ proxy: { start: "2099-01-04", end: "2099-01-08", delegate_id: 7, delegate_name: "周岚" }, candidates: CANDS });
  stub.clearProxy = clearProxy;
  let c = await render(<ProxyPeriod />);
  expect(c.textContent).toContain("由 周岚 代理");
  expect(c.querySelector("#px-who").value).toBe("7");
  const cancel = [...c.querySelectorAll("button")].find((b) => b.textContent === "取消代理期");
  await act(async () => { cancel.click(); });
  expect(clearProxy).toHaveBeenCalled();
  act(() => root.unmount()); el.remove();
  stub.myProxy = () => Promise.resolve({ proxy: null, candidates: [] });
  c = await render(<ProxyPeriod />);
  expect(c.querySelector("#px-who")).toBeNull();
  expect(c.textContent).toContain("没有同项目的其他成员");
});

const card = (ref_id, extra) => ({ kind: "fact", ref_id, title: `卡${ref_id}`, link: "/project/BANK-A", project_code: "BANK-A",
  impact: 1, uncertainty: 0, score: 1, blocked: false, folded: false, returnable: false, fields: [], situation: "", supplement: "",
  action: "去处理", impact_text: "", minutes: 5, layer: "today", group: "sign", domain: "project", priority: 1, know_type: "", card: [], ...extra });

test("我的任务：代理来的卡标“代 〈某人〉”；代理来的签署卡不出签署按钮，本人签署卡照常", async () => {
  stub.myTasks = () => Promise.resolve({ tasks: [
    card(1, { proxy_for: "林舟", action: "去确认" }),
    card(2, { proxy_for: "林舟", signature: true, action: "去签署" }),
    card(3, { signature: true, action: "去签署" }),
  ], kinds: {}, quota: 10, folded: 0, pending: 3, minutes: 15, auto_done: 0, member_projects: 1, week: null });
  const c = await render(<MyTasks />);
  const row = (n) => [...c.querySelectorAll('[aria-label="任务卡"]')].find((x) => x.textContent.includes(`卡${n}`));
  expect(row(1).textContent).toContain("代 〈林舟〉");
  expect(row(1).textContent).toContain("去确认");
  expect(row(2).textContent).toContain("代 〈林舟〉");
  expect(row(2).textContent).not.toContain("去签署");
  expect(row(2).textContent).toContain("签署不可代理");
  expect(row(3).textContent).not.toContain("代 〈");
  expect(row(3).textContent).toContain("去签署");
});
