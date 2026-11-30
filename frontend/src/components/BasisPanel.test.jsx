// 五期 A21 签署依据面板：已签署且依据有变化时项目经理可一键生成草稿，起草中只列增量段落；非项目经理不出按钮。
// 接口一律打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: BasisPanel } = await import("./BasisPanel.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const SIGNED = {
  deliverable: "D4", status: "signed", baseline: true, signed_version: 1, is_manager: true, pending: null, increment: [],
  basis: [{ doc_id: "KB-900303", version: 3, sections: [{ section: 1, blocks: [0] }] }],
  changes: [{ doc_id: "KB-900303", version: 3, change: "updated", change_name: "已发布新版本", current_version: 4 }],
};
const btn = (c, text) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(text));

test("依据出新版：项目经理一键生成增量版，起草中只列增量段落", async () => {
  stub.basis = async () => SIGNED;
  stub.startCorrection = vi.fn(async () => ({ state: { ...SIGNED, status: "drafting", changes: [],
    pending: { kind: "increment", name: "增量版", version: 2 },
    increment: [{ section: 1, title: "现状", from_version: 1, to_version: 2, removed: 1,
      changed: [{ i: 0, text: "段落【待更正：所引依据 KB-900303 v3 已发布新版本】", labels: [] }] }] } }));
  const changed = vi.fn();
  const c = await render(<BasisPanel code="SOC-BASE" dcode="D4" tick="signed-3" onChanged={changed} />);
  expect(c.textContent).toContain("基线交付包");
  expect(c.textContent).toContain("签署版 v1");
  expect(c.textContent).toContain("KB-900303 v3 已发布新版本");
  await act(async () => btn(c, "生成增量版草稿").click());
  expect(stub.startCorrection).toHaveBeenCalledWith("SOC-BASE", "D4");
  expect(changed).toHaveBeenCalled();
  expect(c.textContent).toContain("增量版 v2 起草中");
  expect(c.textContent).toContain("待更正");
  expect(btn(c, "生成")).toBeUndefined();
});

test("依据废止显示更正版按钮；非项目经理不出按钮；没签过不显示面板", async () => {
  stub.basis = async () => ({ ...SIGNED, changes: [{ ...SIGNED.changes[0], change: "repealed", change_name: "已废止或被替代" }] });
  let c = await render(<BasisPanel code="BANK-A" dcode="D4" tick="a" />);
  expect(btn(c, "生成更正版草稿")).toBeDefined();
  act(() => root.unmount()); el.remove();
  stub.basis = async () => ({ ...SIGNED, is_manager: false });
  c = await render(<BasisPanel code="BANK-A" dcode="D4" tick="b" />);
  expect(btn(c, "生成")).toBeUndefined();
  act(() => root.unmount()); el.remove();
  stub.basis = async () => ({ ...SIGNED, signed_version: 0, basis: [], changes: [] });
  c = await render(<BasisPanel code="BANK-A" dcode="D4" tick="c" />);
  expect(c.textContent).toBe("");
});
