// 五期 A59 调研助手只用已发布的 D2：没有“生成调研包”、现场议程块和事实确认单；D2 未发布不能开始填答。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (async () => []) }),
}));
const { default: Survey } = await import("./Survey.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(node); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const btns = (c) => [...c.querySelectorAll("button")].map((b) => b.textContent);

test("D2 未发布：提示原因，不能开始填答，也没有生成调研包", async () => {
  stub.d2Pack = async () => { throw new Error("D2 调研包还没发布：项目经理签署 D2 后才能现场填答"); };
  stub.surveyAgenda = async () => null;
  const c = await render(<Survey code="BANK-A" tier="strict" />);
  expect(c.textContent).toContain("D2 调研包还没发布");
  expect(btns(c)).not.toContain("开始现场填答");
  expect(c.textContent).not.toContain("生成调研包");
});

test("D2 已发布：用发布那一包开始填答；不再有现场议程块和事实确认单", async () => {
  stub.d2Pack = async () => ({ code: "P-02", pack_hash: "h", tier: "strict", questions: [
    { qid: "SOC-X-001", kind: "closed", text: "是否有告警分级", options: [{ key: "A", label: "有" }] }] });
  stub.surveyPacks = async () => [{ code: "P-02", questions: 1, returned: 2 }];
  stub.surveyAgenda = async () => ({ roles: [], requests: [], manual: [], counts: { questions: 1 } });
  const c = await render(<Survey code="BANK-A" tier="strict" />);
  expect(c.textContent).toContain("D2 调研包 P-02 · 1 题");
  expect(c.textContent).toContain("已回传 2 次");
  expect(c.textContent).not.toContain("现场议程（按受访角色");
  expect(c.textContent).not.toContain("事实确认单");
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "开始现场填答").click(); });
  expect(c.textContent).toContain("调研包 P-02");
});
