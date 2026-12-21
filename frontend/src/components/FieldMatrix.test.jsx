// 六期 A167：项目主数据按字段可改矩阵（54-v4 设置 › 团队与转交）。自检：只读字段无编辑控件、改动走变更登记。
// 接口一律打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: FieldMatrix } = await import("./FieldMatrix.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const F = (key, label, mode, can_edit = false, current = "") => ({ key, label, mode, can_edit, current,
  mode_name: { edit: "可直接改", change: "立项后只读 · 经变更登记改", locked: "只读 · 只能追加更正" }[mode],
  rule: mode === "change" ? "立项后只读，只能经变更登记改" : "可改" });
const MATRIX = (pm) => ({ manager: pm, fields: [
  F("next_milestone", "下一里程碑", "edit", pm, "启动会"),
  F("code", "项目代号", "change", false, "BANK-A"),
  F("tier", "档位", "change", false, "标准数据档"),
  F("signed", "签回文件、已外发记录、原件", "locked"),
] });
const row = (c, label) => [...c.querySelectorAll("tbody tr")].find((r) => r.textContent.startsWith(label));
const BANNED = /近期可写率|商机|⛔|够写|有短板|把握不大|够不够|D[1-8]\b/;

test("AC-docs-13、AC-settings-12 只读字段没有编辑控件，并指向变更登记册", async () => {
  stub.fieldMatrix = async () => MATRIX(true);
  const c = await render(<FieldMatrix code="BANK-A" />);
  for (const l of ["项目代号", "档位", "签回文件"]) {
    const r = row(c, l);
    expect(r.querySelector("input, textarea, select, button")).toBeNull();
  }
  expect(row(c, "项目代号").querySelector('a[href="/project/BANK-A/change"]').textContent).toContain("变更登记");
  expect(row(c, "下一里程碑").querySelector("input")).toBeTruthy();
  expect(c.textContent).not.toMatch(BANNED);
});

test("AC-settings-06 项目经理改可改字段后显示已留痕；普通成员只看", async () => {
  stub.fieldMatrix = vi.fn(async () => MATRIX(true));
  stub.patchProject = vi.fn(async () => ({ code: "BANK-A", next_milestone: "启动会 12-16" }));
  const c = await render(<FieldMatrix code="BANK-A" />);
  const input = row(c, "下一里程碑").querySelector("input");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, "启动会 12-16");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => row(c, "下一里程碑").querySelector("button").click());
  expect(stub.patchProject).toHaveBeenCalledWith("BANK-A", { next_milestone: "启动会 12-16" });
  expect(c.textContent).toContain("已留痕");

  act(() => root.unmount()); el.remove();
  stub.fieldMatrix = async () => MATRIX(false);
  const m = await render(<FieldMatrix code="BANK-A" />);
  expect(m.querySelector("tbody input, tbody button")).toBeNull();
  expect(m.textContent).toContain("项目经理");
});
