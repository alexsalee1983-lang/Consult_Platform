// 六期 A220（issue 1516）严格保护五步页：五步进度、未审签停在第 ② 步、保留期 6 个月提示、标准保护项目不显示五步。
// 对照演示 v10 strict 页（总成 5.11）。接口打桩，只用虚拟客户 GRID-B。
import { afterEach, expect, test, vi } from "vitest";
import { mount, unmount } from "../testUtils.jsx";

const stub = {};
vi.mock("../api.js", async (orig) => (await import("../testUtils.jsx")).apiStub(orig, () => stub));
const { StrictPage } = await import("./StrictPage.jsx");
afterEach(() => { unmount(); for (const k in stub) delete stub[k]; });

const proj = { code: "GRID-B", tier: "strict", retention_months: 6, deletion_due_on: null,
  deliverables: [{ code: "D1", status: "drafting" }] };
const card = (code, extra = {}) => ({ code, item: "值班制度", withdrawn: false, client_reviewed_on: "2026-12-03", client_sign_ref: "QZ-01", ...extra });
const states = (el) => [...el.querySelectorAll("[data-state]")].map((n) => n.dataset.state);

test("五步进度与保留期提示", async () => {
  stub.project = async () => proj;
  stub.consents = async () => [{ id: 1, revoked: false, signed_on: "2026-12-02" }];
  stub.summaryCards = async () => [card("S-01"), card("S-02")];
  const el = await mount(<StrictPage code="GRID-B" />, { path: "/" });
  expect(el.textContent).toContain("五步进度");
  for (const n of ["① 现场记录", "② 客户同意与逐份审签", "③ 上传摘要卡", "④ 占位符写稿", "⑤ 现场换回真名"]) expect(el.textContent).toContain(n);
  expect(states(el)).toEqual(["done", "done", "done", "mine", "wait"]);
  expect(el.textContent).toContain("真名版不回平台");
  expect(el.textContent).toContain("结项后 6 个月删除");
  expect(el.textContent).toContain("黄金样例");
});

test("有卡未经对接人审签：停在第 ② 步，后续不进入", async () => {
  stub.project = async () => proj;
  stub.consents = async () => [{ id: 1, revoked: false, signed_on: "2026-12-02" }];
  stub.summaryCards = async () => [card("S-01"), card("S-02", { client_reviewed_on: null, client_sign_ref: "" })];
  const el = await mount(<StrictPage code="GRID-B" />, { path: "/" });
  expect(states(el)).toEqual(["done", "mine", "wait", "wait", "wait"]);
  expect(el.textContent).toContain("待审签");
});

test("标准保护项目：不显示五步", async () => {
  stub.project = async () => ({ ...proj, code: "BANK-A", tier: "standard" });
  stub.consents = async () => [];
  stub.summaryCards = async () => [];
  const el = await mount(<StrictPage code="BANK-A" />, { path: "/" });
  expect(el.textContent).toContain("本项目是标准保护");
  expect(states(el)).toEqual([]);
});

test("取数失败：显示重试", async () => {
  stub.project = async () => { throw new Error("404"); };
  stub.consents = async () => [];
  stub.summaryCards = async () => [];
  const el = await mount(<StrictPage code="GRID-B" />, { path: "/" });
  expect(el.textContent).toContain("这部分没取到");
});
