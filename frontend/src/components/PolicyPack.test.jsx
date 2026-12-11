// 六期 A116 制度包清单（#1196 接上 policy-pack 接口）：逐份状态与批注、超合同份数提示、加删改名、冲突批注人定、导入批注 Word；只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: PolicyPack } = await import("./PolicyPack.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const VIEW = {
  deliverable: "D6", built: true, pending: [{ id: 5, action: "新建", title: "数据共享管理办法" }],
  library: [{ file_key: "P09", tier: "办法", title: "数据出境管理办法", action: "保留", reason: "" }],
  contract: { limit: 2, count: 3, over: true, change_order: 7, text: "本次制度 3 份，超出合同约定 2 份，已起变更单候选，项目经理在需求页提交客户" },
  files: [
    { id: 1, file_key: "P01", tier: "总则", title: "数据安全管理总则", action: "新建", source: "制度库", status: "revised",
      status_name: "按批注回改待你审", section: 1, comments: { total: 3, revised: 3, conflict: 0 }, conflicts: [], four_piece: null },
    { id: 2, file_key: "P02", tier: "办法", title: "数据分类分级管理办法", action: "新建", source: "制度库", status: "conflict",
      status_name: "批注待你定", section: 2, comments: { total: 2, revised: 1, conflict: 1 },
      conflicts: [{ id: "c1", text: "变更时限改为 10 个工作日", state: "conflict", conflict: { deliverable: "D7", current: "5 个工作日", ask: "10 个工作日" } }],
      four_piece: { required: true, missing: ["RACI 矩阵"], ok: false } },
  ],
};
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent === t);
async function type(input, v) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, v);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

test("清单：逐份状态、批注数、四件套缺项、超合同份数提示、待确认项", async () => {
  stub.policyPack = async () => VIEW;
  const c = await render(<PolicyPack code="BANK-A" />);
  const t = c.textContent;
  expect(t).toContain("数据安全管理总则");
  expect(t).toContain("按批注回改待你审");
  expect(t).toContain("2 条 · 冲突 1");
  expect(t).toContain("缺 RACI 矩阵");
  expect(t).toContain("超合同份数");
  expect(t).toContain("合同约定 2 份");
  expect(t).toContain("新建《数据共享管理办法》");
  expect(t).toContain("与 D7 冲突：现写 5 个工作日，客户要 10 个工作日");
  expect(c.querySelector("a").getAttribute("href")).toBe("/project/BANK-A/deliverables/D6");
});

test("回改已审、冲突批注按客户改都调对应接口并刷新", async () => {
  stub.policyPack = vi.fn(async () => VIEW);
  stub.policyPackFile = vi.fn(async () => ({ id: 1, status: "reviewed" }));
  stub.policyPackDecide = vi.fn(async () => ({ id: 2, comment: "c1", state: "revising" }));
  const c = await render(<PolicyPack code="BANK-A" />);
  await act(async () => btn(c, "回改已审").click());
  expect(stub.policyPackFile).toHaveBeenCalledWith("BANK-A", 1, "mark", { state: "reviewed" });
  await act(async () => btn(c, "按客户改").click());
  expect(stub.policyPackDecide).toHaveBeenCalledWith("BANK-A", 2, "c1", "client");
  expect(stub.policyPack).toHaveBeenCalledTimes(3);
});

test("删一份必须写理由；从制度库加提交定制项", async () => {
  stub.policyPack = async () => VIEW;
  stub.policyPackFile = vi.fn(async () => ({ items: [{ id: 9, action: "删除", title: "数据安全管理总则" }] }));
  stub.policyPackAdd = vi.fn(async () => ({ items: [{ id: 10, action: "修订", title: "数据出境管理办法" }], contract: VIEW.contract }));
  const c = await render(<PolicyPack code="BANK-A" />);
  await act(async () => btn(c, "删").click());
  expect(btn(c, "提交删除").disabled).toBe(true);
  await type(c.querySelector('[aria-label="删除理由"]'), "客户已有同类制度");
  await act(async () => btn(c, "提交删除").click());
  expect(stub.policyPackFile).toHaveBeenCalledWith("BANK-A", 1, "remove", { reason: "客户已有同类制度" });
  const sel = c.querySelector('[aria-label="从制度库加"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set.call(sel, "P09");
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(stub.policyPackAdd).toHaveBeenCalledWith("BANK-A", { file_key: "P09" });
  expect(c.textContent).toContain("项目经理确认后生效");
});

test("接口报错（D6 不是制度包）时显示原因", async () => {
  stub.policyPack = async () => { throw new Error("本项目的 D6 不是制度包（产品没有配制度文件基线）"); };
  const c = await render(<PolicyPack code="BANK-A" />);
  expect(c.textContent).toContain("D6 不是制度包");
});
