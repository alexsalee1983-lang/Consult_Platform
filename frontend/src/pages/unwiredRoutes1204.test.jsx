// 六期 #1204（#1196 拆单）：A104 / A108 / A109 / C11 已由 #1232 接上（测试在其各自文件）；本文件管 A107 交客户 Excel
// 两处下载入口，以及下线的五个路由不再有前端封装。接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};
const calls = [];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => { calls.push([k, ...a]); return (stub[k] || (async () => null))(...a); } }),
}));
const real = (await vi.importActual("../api.js")).api;
const { default: MaterialImport } = await import("../components/MaterialImport.jsx");
const { default: Survey } = await import("../components/Survey.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  await flush();
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = null; el = null; for (const k in stub) delete stub[k]; calls.length = 0; });
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.includes(t));
const click = async (b) => { await act(async () => { b.click(); }); await flush(); };
const called = (k) => calls.filter((x) => x[0] === k);

test("api：新接的封装都在，下线的五个路由没有封装", () => {
  for (const k of ["uploadSignature", "setSignPromise", "materials", "materialsIntake", "markMaterial", "setMaterialDue",
    "chaseMaterials", "clientMaterialsXlsx", "clientQuestionnaireXlsx", "onsiteView", "onsiteMask",
    "onsiteLock", "onsiteUnlock", "onsiteFinish"]) expect(typeof real[k]).toBe("function");
  const src = Object.values(real).map((f) => f.toString()).join("\n");
  for (const gone of ["plan/roadmap", "meeting-events", "control-refs", "/automation", "/stages`"]) expect(src).not.toContain(gone);
});

test("A107 回收 › 资料：导入栏可下载交给客户的资料清单 Excel", async () => {
  stub.materials = async () => ({ items: [], counts: {}, required_open: 0, unlinked: [], overdue: 0, chases: [], refusal: "" });
  const c = await render(<MaterialImport code="BANK-A" />);
  await click(btn(c, "下载给客户的资料清单"));
  expect(called("clientMaterialsXlsx")[0]).toEqual(["clientMaterialsXlsx", "BANK-A"]);
});

test("A107 调研助手：已发布的调研包可下载交给客户的问卷 Excel；严格档不给", async () => {
  stub.d2Pack = async () => ({ code: "P-02", pack_hash: "h", tier: "standard", questions: [] });
  stub.surveyPacks = async () => [];
  stub.surveyAgenda = async () => null;
  stub.selfevalPacks = async () => [];
  let c = await render(<Survey code="BANK-A" tier="standard" />);
  await click(btn(c, "下载给客户的问卷"));
  expect(called("clientQuestionnaireXlsx")[0]).toEqual(["clientQuestionnaireXlsx", "BANK-A", "P-02"]);
  act(() => root.unmount()); el.remove();
  c = await render(<Survey code="BANK-A" tier="strict" />);
  expect(btn(c, "下载给客户的问卷")).toBeUndefined();
});
