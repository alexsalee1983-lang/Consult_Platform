// 总成附录 F.7 代理期前端（issue 1768）：账户区设起止日 + 代理人（只列同项目成员）；我的任务卡标“代 〈某人〉”；签署按钮对代理人不出现。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { keepActing, proxyError, proxyHeader, proxyTag, setActing, signBlocked } from "./proxy.js";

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

const CANDS = [{ user: "zhoulan", name: "周岚" }, { user: "guyuan", name: "顾远" }];
const change = (node, v) => {
  const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node), "value").set;
  act(() => { set.call(node, v); node.dispatchEvent(new Event(node.tagName === "SELECT" ? "change" : "input", { bubbles: true })); });
};

test("校验：起止日必填、结束不早于开始与今天、代理人须是同项目成员", () => {
  const ok = { start: "2027-01-04", end: "2027-01-08", proxy: "zhoulan" };
  expect(proxyError(ok, CANDS, "2027-01-01")).toBe("");
  expect(proxyError({ ...ok, start: "" }, CANDS)).toBe("请填起止日");
  expect(proxyError({ ...ok, end: "2027-01-03" }, CANDS)).toBe("结束日不能早于开始日");
  expect(proxyError(ok, CANDS, "2027-01-09")).toBe("结束日不能早于今天");
  expect(proxyError({ ...ok, proxy: "" }, CANDS)).toBe("请选代理人");
  expect(proxyError({ ...ok, proxy: "nobody" }, CANDS)).toBe("代理人须是同项目成员");
});

test("卡片标记与签署不可代理", () => {
  expect(proxyTag({ proxy_for: "linzhou", proxy_label: "代 林舟" })).toBe("代 林舟");
  expect(proxyTag({ proxy_for: "linzhou" })).toBe("代 linzhou");
  expect(proxyTag({})).toBe("");
  expect(signBlocked({ proxy_for: "linzhou", signature: true })).toBe(true);
  expect(signBlocked({ proxy_for: "linzhou", kind: "deliverable_review" })).toBe(true);
  expect(signBlocked({ proxy_for: "linzhou", kind: "fact" })).toBe(false);
  expect(signBlocked({ kind: "deliverable_review" })).toBe(false);
});

test("从代理卡去办：只对该项目非签署接口带 X-Proxy-For；本人卡清掉", () => {
  const m = new Map();
  const st = { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: (k) => m.delete(k) };
  setActing({ proxy_for: "linzhou", project_code: "BANK-A" }, st);
  expect(proxyHeader("/api/projects/BANK-A/facts/3", st)).toBe("linzhou");
  expect(proxyHeader("/api/projects/BANK-A", st)).toBe("linzhou");
  expect(proxyHeader("/api/projects/BANK-AB/facts", st)).toBe("");
  expect(proxyHeader("/api/projects/GRID-B/facts", st)).toBe("");
  expect(proxyHeader("/api/projects/BANK-A/gates/p1/sign", st)).toBe("");
  expect(proxyHeader("/api/projects/BANK-A/deliverables/D1/signoff/sign", st)).toBe("");
  setActing({ project_code: "BANK-A" }, st);
  expect(proxyHeader("/api/projects/BANK-A/facts/3", st)).toBe("");
});

test("账户区个人设置说明含代理期", () => {
  expect(accountItems({ roles: ["consultant"] })[0].desc).toContain("代理期");
});

test("代理期设置：下拉只列后端给的同项目成员，填齐才可保存，保存发起止日与代理人", async () => {
  const saveProxy = vi.fn(() => Promise.resolve({}));
  stub.myProxy = () => Promise.resolve({ mine: null, covering: [], candidates: CANDS });
  stub.saveProxy = saveProxy;
  const c = await render(<ProxyPeriod />);
  const box = c.querySelector('[aria-label="代理期"]');
  expect(box.textContent).toContain("未设代理期");
  expect([...box.querySelectorAll("#px-who option")].map((o) => o.textContent)).toEqual(["选同项目成员", "周岚", "顾远"]);
  const btn = [...box.querySelectorAll("button")].find((b) => b.textContent === "保存");
  expect(btn.disabled).toBe(true);
  change(box.querySelector("#px-start"), "2099-01-04");
  change(box.querySelector("#px-end"), "2099-01-08");
  change(box.querySelector("#px-who"), "guyuan");
  expect(btn.disabled).toBe(false);
  await act(async () => { btn.click(); });
  expect(saveProxy).toHaveBeenCalledWith({ proxy: "guyuan", start: "2099-01-04", end: "2099-01-08" });
});

test("已设代理期：显示当前代理人，可取消；没有同项目成员时不出表单", async () => {
  const clearProxy = vi.fn(() => Promise.resolve({}));
  stub.myProxy = () => Promise.resolve({ mine: { proxy: "zhoulan", proxy_name: "周岚", start: "2099-01-04", end: "2099-01-08", active: false },
    covering: [{ user: "linzhou", name: "林舟", start: "2099-01-01", end: "2099-01-09" }], candidates: CANDS });
  stub.clearProxy = clearProxy;
  let c = await render(<ProxyPeriod />);
  expect(c.textContent).toContain("由 周岚 代理");
  expect(c.querySelector("#px-who").value).toBe("zhoulan");
  expect(c.textContent).toContain("你正代理：林舟（2099-01-01～2099-01-09）");
  const cancel = [...c.querySelectorAll("button")].find((b) => b.textContent === "取消代理期");
  await act(async () => { cancel.click(); });
  expect(clearProxy).toHaveBeenCalled();
  act(() => root.unmount()); el.remove();
  stub.myProxy = () => Promise.resolve({ mine: null, covering: [], candidates: [] });
  c = await render(<ProxyPeriod />);
  expect(c.querySelector("#px-who")).toBeNull();
  expect(c.textContent).toContain("没有同项目的其他成员");
});

const card = (ref_id, extra) => ({ kind: "fact", ref_id, title: `卡${ref_id}`, link: "/project/BANK-A", project_code: "BANK-A",
  impact: 1, uncertainty: 0, score: 1, blocked: false, folded: false, returnable: false, fields: [], situation: "", supplement: "",
  action: "去处理", impact_text: "", minutes: 5, layer: "today", group: "sign", domain: "project", priority: 1, know_type: "", card: [], ...extra });

test("我的任务：代理来的卡标“代 〈某人〉”；代理来的签署卡不出签署按钮，本人签署卡照常", async () => {
  stub.myTasks = () => Promise.resolve({ tasks: [
    card(1, { proxy_for: "linzhou", proxy_label: "代 林舟", action: "去确认" }),
    card(2, { proxy_for: "linzhou", proxy_label: "代 林舟", kind: "deliverable_review", action: "去签署" }),
    card(3, { kind: "deliverable_review", action: "去签署" }),
  ], kinds: {}, quota: 10, folded: 0, pending: 3, minutes: 15, auto_done: 0, member_projects: 1, week: null });
  const c = await render(<MyTasks />);
  const row = (n) => [...c.querySelectorAll('[aria-label="任务卡"]')].find((x) => x.textContent.includes(`卡${n}`));
  expect(row(1).textContent).toContain("代 林舟");
  expect(row(1).querySelector('a.tk[title="去确认"]')).not.toBeNull();   // issue 1999：整卡可点
  expect(row(2).textContent).toContain("代 林舟");
  expect(row(2).querySelector("a.tk, button.tk")).toBeNull();
  expect(row(2).textContent).toContain("签署不可代理");
  expect(row(3).textContent).not.toContain("代 ");
  expect(row(3).querySelector('a.tk[title="去签署"]')).not.toBeNull();
});

// issue 1794：先点代理卡，再点本人卡按钮或经侧栏离开项目，修改类请求不再带 X-Proxy-For
test("离开代理卡所在项目即清标记；项目内页间走动保留", () => {
  const m = new Map();
  const st = { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: (k) => m.delete(k) };
  setActing({ proxy_for: "linzhou", project_code: "BANK-A" }, st);
  keepActing("/project/BANK-A", st);
  keepActing("/project/BANK-A/delivery", st);
  expect(proxyHeader("/api/projects/BANK-A/facts/3", st)).toBe("linzhou");
  keepActing("/project/BANK-AB", st);
  expect(proxyHeader("/api/projects/BANK-A/facts/3", st)).toBe("");
  setActing({ proxy_for: "linzhou", project_code: "BANK-A" }, st);
  keepActing("/my-tasks", st);
  expect(proxyHeader("/api/projects/BANK-A/facts/3", st)).toBe("");
});

test("我的任务：点代理卡后再点本人卡按钮（抽检），标记清掉", async () => {
  sessionStorage.clear();
  stub.myTasks = () => Promise.resolve({ tasks: [
    card(1, { proxy_for: "linzhou", proxy_label: "代 林舟" }),
    card(2, { kind: "sample", action: "去抽检" }),
  ], kinds: {}, quota: 10, folded: 0, pending: 2, minutes: 10, auto_done: 0, member_projects: 1, week: null });
  const c = await render(<MyTasks />);
  const row = (n) => [...c.querySelectorAll('[aria-label="任务卡"]')].find((x) => x.textContent.includes(`卡${n}`));
  act(() => { row(1).querySelector("a.tk").dispatchEvent(new MouseEvent("click", { bubbles: true, button: 0, cancelable: true })); });
  expect(proxyHeader("/api/projects/BANK-A/facts/3")).toBe("linzhou");
  act(() => { row(2).querySelector('button.tk[title="去抽检"]').click(); });
  expect(proxyHeader("/api/projects/BANK-A/facts/3")).toBe("");
});
