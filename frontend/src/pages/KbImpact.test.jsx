// #697 负责人自测缺陷：发布影响区不再显示占位文字；无权限页的删除入口提示指向项目“设置”页。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["consultant"] } }),
}));

const { ImpactPanel } = await import("./KbReview.jsx");
const { AuthProvider, RequireLead } = await import("../auth.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

test("发布影响显示引用计数，不再是占位文字", async () => {
  stub.kbItemUsage = vi.fn(async () => ({ projects: 2, deliverables: 3, sections: 5 }));
  const c = await render(<ImpactPanel docId="L4-SOC-001" />);
  expect(stub.kbItemUsage).toHaveBeenCalledWith("L4-SOC-001");
  expect(c.textContent).toContain("2 个项目、3 份交付件的 5 个章节");
  expect(c.textContent).not.toContain("接入后显示");
});

test("发布影响：没有引用时给空状态说明", async () => {
  stub.kbItemUsage = async () => ({ projects: 0, deliverables: 0, sections: 0 });
  const c = await render(<ImpactPanel docId="L4-SOC-002" />);
  expect(c.textContent).toContain("目前没有交付件引用此条目");
});

test("无权限页的提前删除提示指向 结项汇报 › 收尾（#1092：保留期已从设置页挪走）", async () => {
  const c = await render(<AuthProvider><RequireLead><div>内页</div></RequireLead></AuthProvider>);
  expect(c.textContent).toContain("“结项汇报 › 收尾”");
  expect(c.textContent).not.toContain("“设置”页");
  expect(c.textContent).not.toContain("项目驾驶舱的“验收与保留期”里");
});
