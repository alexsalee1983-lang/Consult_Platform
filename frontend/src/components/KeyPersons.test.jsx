// 六期 A167：客户关键人（54-v4 设置 › 团队与转交）。自检：签回过的人没有改名、删除控件，只能标离任 / 换人；
// 授权书签字人指向变更登记册；普通成员没有编辑控件。接口一律打桩，只用虚拟客户与占位姓名。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: KeyPersons } = await import("./KeyPersons.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const K = (id, role, name, o = {}) => ({ id, role, name, contact: "010-****-1201", signed: false, signer: false,
  status: "active", status_name: "在任", replaced_by: null, version: 1, rule: "全部可改，可删除",
  can_edit: true, can_rename: true, can_delete: true, can_leave: true, ...o });
const DATA = (pm) => ({ manager: pm, persons: [
  K(1, "分管副行长（决策）", "【姓名1】", { signer: true, can_rename: false, can_delete: false, can_leave: false,
    rule: "联系方式、角色可改；姓名授权书签字人只能经变更登记改（变更登记册）" }),
  K(2, "科技部总经理（牵头）", "【姓名2】", { signed: true, can_rename: false, can_delete: false,
    rule: "联系方式、角色可改；已出现在签回文件里，不能删、不能改名，只能标离任 / 换人" }),
  K(3, "风险部负责人（参与）", "【姓名3】"),
] });
const row = (c, name) => [...c.querySelectorAll("tbody tr")]
  .find((r) => r.textContent.includes(name) || [...r.querySelectorAll("input")].some((i) => i.value === name));
const btn = (r, t) => [...r.querySelectorAll("button")].find((b) => b.textContent.includes(t));
const BANNED = /近期可写率|商机|⛔|够写|有短板|把握不大|够不够|D[1-8]\b/;
async function type(input, v) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, v);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

test("AC-settings-11 签回过的人与授权书签字人：不能改名、不能删；签回过的只能标离任 / 换人", async () => {
  stub.keyPersons = async () => DATA(true);
  const c = await render(<KeyPersons code="BANK-A" />);
  const signer = row(c, "【姓名1】"), signed = row(c, "【姓名2】"), free = row(c, "【姓名3】");
  for (const r of [signer, signed]) {
    expect(r.querySelector('input[placeholder="姓名"]')).toBeNull();
    expect(btn(r, "删除")).toBeUndefined();
    expect(r.querySelector('input[placeholder="联系方式"]')).toBeTruthy();   // 联系方式仍可改
  }
  expect(btn(signed, "标离任 / 换人")).toBeTruthy();
  expect(btn(signer, "标离任")).toBeUndefined();
  expect(signer.querySelector('a[href="/project/BANK-A/change"]').textContent).toContain("变更登记");
  expect(free.querySelector('input[placeholder="姓名"]')).toBeTruthy();
  expect(btn(free, "删除")).toBeTruthy();
  expect(c.textContent).not.toMatch(BANNED);
});

test("改联系方式后显示已留痕；换人带上接任人姓名", async () => {
  stub.keyPersons = vi.fn(async () => DATA(true));
  stub.editKeyPerson = vi.fn(async () => ({ version: 2 }));
  stub.leaveKeyPerson = vi.fn(async () => ({}));
  const c = await render(<KeyPersons code="BANK-A" />);
  await type(row(c, "【姓名2】").querySelector('input[placeholder="联系方式"]'), "010-****-1299");
  await act(async () => btn(row(c, "【姓名2】"), "保存").click());
  expect(stub.editKeyPerson).toHaveBeenCalledWith("BANK-A", 2, { contact: "010-****-1299" });
  expect(c.textContent).toContain("已留痕 v2");

  await act(async () => btn(row(c, "【姓名2】"), "标离任 / 换人").click());
  await type(row(c, "【姓名2】").querySelector('input[placeholder^="接任人"]'), "【姓名5】");
  await act(async () => btn(row(c, "【姓名2】"), "确认").click());
  expect(stub.leaveKeyPerson).toHaveBeenCalledWith("BANK-A", 2, { name: "【姓名5】" });
  expect(c.textContent).toContain("已换人");
});

test("普通成员只看，没有编辑控件", async () => {
  stub.keyPersons = async () => DATA(false);
  const c = await render(<KeyPersons code="BANK-A" />);
  expect(c.querySelector("input, button")).toBeNull();
  expect(c.textContent).toContain("项目经理");
  expect(c.textContent).toContain("【姓名2】");
});

test("issue 1353：态度 / 关注、上次接触两列可看可改，新增时一并提交", async () => {
  stub.keyPersons = vi.fn(async () => ({ manager: true, persons: [K(3, "风险部负责人（参与）", "【姓名3】",
    { attitude: "数据分级口径有异议", last_contact: "01-06 电话" })] }));
  stub.editKeyPerson = vi.fn(async () => ({ version: 2 }));
  stub.addKeyPerson = vi.fn(async () => ({}));
  const c = await render(<KeyPersons code="BANK-A" />);
  expect([...c.querySelectorAll("thead th")].map((th) => th.textContent)).toEqual(
    ["角色", "姓名", "联系方式", "态度 / 关注", "上次接触", "状态", "能怎么改"]);
  const r = row(c, "【姓名3】");
  expect(r.querySelector('input[placeholder="态度 / 关注"]').value).toBe("数据分级口径有异议");
  await type(r.querySelector('input[placeholder="上次接触"]'), "01-08 现场");
  await act(async () => btn(row(c, "【姓名3】"), "保存").click());
  expect(stub.editKeyPerson).toHaveBeenCalledWith("BANK-A", 3, { last_contact: "01-08 现场" });

  const add = c.querySelector('[aria-label="新增关键人"]');
  await type(add.querySelector('input[placeholder="姓名"]'), "【姓名4】");
  await type(add.querySelector('input[placeholder="态度 / 关注"]'), "支持");
  await act(async () => btn(add, "新增关键人").click());
  expect(stub.addKeyPerson).toHaveBeenCalledWith("BANK-A",
    { role: "", name: "【姓名4】", contact: "", attitude: "支持", last_contact: "" });
});

test("issue 1353：成员只读时两列显示文字，空的显示 —", async () => {
  stub.keyPersons = async () => ({ manager: false, persons: [K(3, "风险部负责人", "【姓名3】", { attitude: "支持", last_contact: "" })] });
  const c = await render(<KeyPersons code="BANK-A" />);
  const tds = [...row(c, "【姓名3】").querySelectorAll("td")].map((td) => td.textContent);
  expect(tds.slice(3, 5)).toEqual(["支持", "—"]);
});

test("issue 1731 单条删除：先藏起这一行、出 10 秒撤销条；撤销即不删，到期才真删", async () => {
  const { UndoBar } = await import("./EditBars.jsx");
  stub.keyPersons = async () => DATA(true);
  stub.deleteKeyPerson = vi.fn(async () => ({}));
  const c = await render(<><KeyPersons code="BANK-A" /><UndoBar /></>);
  vi.useFakeTimers();
  try {
    await act(async () => { btn(row(c, "【姓名3】"), "删除").click(); });
    expect(row(c, "【姓名3】")).toBeUndefined();
    expect(c.querySelector(".undo-bar").textContent).toContain("已删除关键人 【姓名3】");
    await act(async () => { btn(c.querySelector(".undo-bar"), "撤销").click(); });
    expect(row(c, "【姓名3】")).toBeTruthy();
    await act(async () => { vi.advanceTimersByTime(11000); await Promise.resolve(); });
    expect(stub.deleteKeyPerson).not.toHaveBeenCalled();
    await act(async () => { btn(row(c, "【姓名3】"), "删除").click(); });
    await act(async () => { vi.advanceTimersByTime(10000); await Promise.resolve(); await Promise.resolve(); });
    expect(stub.deleteKeyPerson).toHaveBeenCalledWith("BANK-A", 3);
  } finally { vi.useRealTimers(); }
});
