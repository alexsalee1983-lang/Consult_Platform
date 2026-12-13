// 五期 A58 D2 调研包页：只放人要做的事和生成依据；严格保护不出受访人；发布后显示收窄的现场访谈。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: D2Pack } = await import("./D2Pack.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const DRAFT = {
  status: "草稿 · 顾问审核", todo: ["补填受访人：值班长"], editable: true, strict: false,
  roles: ["值班长", "安全主管"], basis: { focus: "", exclude: "", interviewees: {} }, interview: [],
};

test("草稿：列待办、可填依据，保存后刷新", async () => {
  stub.d2State = async () => DRAFT;
  stub.putD2Basis = vi.fn(async () => ({ ...DRAFT, todo: [], basis: { focus: "夜间值守", exclude: "", interviewees: {} } }));
  const changed = vi.fn();
  const c = await render(<D2Pack code="BANK-A" tick="x" onChanged={changed} />);
  expect(c.textContent).toContain("补填受访人：值班长");
  expect(c.textContent).toContain("受访人 · 安全主管");
  const input = c.querySelector("input");
  await act(async () => {
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    set.call(input, "夜间值守");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "保存依据").click(); });
  expect(stub.putD2Basis).toHaveBeenCalledWith("BANK-A", expect.objectContaining({ focus: "夜间值守" }));
  expect(changed).toHaveBeenCalled();
  expect(c.textContent).toContain("暂时没有要你做的事");
});

test("严格保护不出受访人；已发布只读并显示收窄的现场访谈", async () => {
  stub.d2State = async () => ({ ...DRAFT, strict: true, todo: [] });
  let c = await render(<D2Pack code="GRID-B" tick="x" />);
  expect(c.textContent).not.toContain("受访人 · ");
  expect(c.textContent).toContain("严格保护不填受访人");
  act(() => root.unmount()); el.remove();
  stub.d2State = async () => ({ ...DRAFT, status: "已发布 · 等客户回传", editable: false, todo: [],
    interview: [{ role: "值班长", interviewed: false, quick: 3, ask: [{ text: "夜班交接怎么做？", reason: "" }] }] });
  c = await render(<D2Pack code="BANK-A" tick="y" />);
  expect(c.textContent).not.toContain("保存依据");
  expect(c.textContent).toContain("夜班交接怎么做？");
  expect(c.textContent).toContain("另有 3 题只需对方确认一句");
});
